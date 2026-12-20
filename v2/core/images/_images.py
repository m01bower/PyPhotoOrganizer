"""The real C7 functions behind service.py.

What: find a photo's current file (archive, delete vault or review staging),
keep its thumbnail version in step with its edits, serve images from the
cache or draw them, and the Rebuild thumbnails job.
Why/Outcome: see service.py; every screen gets the same browser-ready image.

A photo's edit state is its orientation flag plus its active edit
instructions. When the cache holds images of the current version drawn with
another state, the photo changed: its thumbnail version is raised (D-12,
audited) so browsers fetch the new address.
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from PIL import Image

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import BatchResult, Failure, JobId, PhotoId
from core.db.connection import Database
from core.images import _cache, _render
from core.shared import audit_route, heif, runtime, storage, workers
from core.shared.jobs import JobHandle

if TYPE_CHECKING:  # service.py imports this module
    from core.images.service import ImageData, ThumbnailAddress, ThumbnailCacheInfo, VideoFile

MAX_IDS = 10_000
BATCH = 100
JOB_TYPE = "rebuild_thumbnails"


HEIF_RULE = "irot"
"""Part of a HEIC's edit state: its images are drawn by the container's turn (core.shared.heif). A HEIC drawn
before (by its EXIF flag) has another state, so its cached images are drawn again (stale_heif_photos)."""


def state_of(relative_path: str, orientation: int | None, edits: list[tuple[str, dict[str, Any]]]) -> str:
    """The edit state key cached images are drawn with: the orientation flag and the instructions."""
    key: dict[str, Any] = {"o": orientation, "e": edits}
    if heif.is_heif(relative_path):
        key["r"] = HEIF_RULE
    raw = json.dumps(key, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def stale_heif_photos(db: Database) -> list[int]:
    """HEIC photos whose cached images on this machine were drawn with another edit state (before the
    drawing rule of HEIF_RULE, or before a correction of their orientation)."""
    heic = " OR ".join("lower(u.relative_path) LIKE ?" for _ in heif.HEIF_SUFFIXES)
    suffixes = tuple(f"%{s}" for s in heif.HEIF_SUFFIXES)
    rows = db.query(
        "SELECT DISTINCT u.photo_id, u.relative_path, f.orientation, t.file_modified_timestamp AS drawn "
        "FROM ThumbnailCache t JOIN UniquePhotos u ON u.file_hash = t.file_hash "
        "JOIN PhotoIds i ON i.photo_id = u.photo_id AND i.thumbnail_version = t.thumbnail_version "
        f"JOIN PhotoFields f ON f.photo_id = u.photo_id WHERE t.machine_id = ? AND f.media_kind = 'photo' AND ({heic})",
        (storage.machine_id(), *suffixes))
    if not rows:
        return []
    edits: dict[int, list[tuple[str, dict[str, Any]]]] = {}
    for r in db.query("SELECT e.photo_id, e.kind, e.params FROM PhotoEdits e WHERE e.state = 'active' AND e.photo_id "
                      f"IN (SELECT u.photo_id FROM UniquePhotos u WHERE {heic}) ORDER BY e.photo_id, e.position",
                      suffixes):
        edits.setdefault(r["photo_id"], []).append((r["kind"], json.loads(r["params"] or "{}")))
    return sorted({r["photo_id"] for r in rows
                   if r["drawn"] != state_of(r["relative_path"], r["orientation"], edits.get(r["photo_id"], []))})


@dataclass(frozen=True)
class Photo:
    photo_id: int
    file_hash: str
    version: int
    root_id: int
    relative_path: str
    video: bool
    orientation: int | None
    edits: list[tuple[str, dict[str, Any]]]

    @property
    def state(self) -> str:
        return state_of(self.relative_path, self.orientation, self.edits)

    def etag(self, size: str) -> str:
        return f"{self.file_hash[:16]}-{self.version}-{size}"


# -- finding the photo -----------------------------------------------------

def _file_of(db: Database, photo_id: int) -> tuple[str, int | None, str | None]:
    """(file hash, root, relative path) of the photo's current file. NOT_FOUND when none, or purged."""
    row = db.query_one(
        "SELECT u.file_hash, u.root_id, u.relative_path FROM UniquePhotos u WHERE u.photo_id = ? "
        "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
        "ORDER BY u.revision_timestamp DESC LIMIT 1", (photo_id,))
    if row is None:  # waiting for review: the copy in staging
        row = db.query_one("SELECT file_hash, staging_root_id, staging_relative_path FROM ImportStaging "
                           "WHERE photo_id = ? AND status = 'Queued' AND file_hash IS NOT NULL "
                           "ORDER BY is_kept DESC, id DESC LIMIT 1", (photo_id,))
        if row is None:
            raise not_found("photo", photo_id)
        return row[0], row[1], row[2]
    vault = db.query_one("SELECT vault_root_id, relative_vault_path, purged_timestamp FROM DeletedFiles "
                         "WHERE file_hash = ? AND COALESCE(is_restored, 0) = 0 ORDER BY id DESC LIMIT 1",
                         (row[0],))
    if vault is not None:
        if vault["purged_timestamp"]:
            raise ServiceError(ErrorCode.NOT_FOUND, f"photo {photo_id} was erased from the delete vault",
                               {"kind": "photo", "id": photo_id})
        if vault["vault_root_id"] is not None and vault["relative_vault_path"]:
            return row[0], vault["vault_root_id"], vault["relative_vault_path"]
    return row[0], row[1], row[2]


def find_photo(db: Database, photo_id: int) -> Photo:
    if not isinstance(photo_id, int) or isinstance(photo_id, bool):
        raise invalid("photo_id", "must be a photo ID")
    ids = db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (photo_id,))
    if ids is None:
        raise not_found("photo", photo_id)
    file_hash, root_id, rel = _file_of(db, photo_id)
    if root_id is None or not rel:
        raise ServiceError(ErrorCode.NOT_FOUND, f"photo {photo_id} has no file", {"kind": "photo", "id": photo_id})
    fields = db.query_one("SELECT media_kind, orientation FROM PhotoFields WHERE photo_id = ?", (photo_id,))
    video = (fields is not None and fields["media_kind"] == "video") or \
        Path(rel).suffix.lower() in _render.VIDEO_EXTENSIONS
    edits = [] if video else [
        (r["kind"], json.loads(r["params"] or "{}")) for r in db.query(
            "SELECT kind, params FROM PhotoEdits WHERE photo_id = ? AND state = 'active' ORDER BY position",
            (photo_id,))]
    return Photo(photo_id, file_hash, int(ids[0]), root_id, rel, video,
                 None if fields is None else int(fields["orientation"]), edits)


def _bring_up_to_date(ctx: RequestContext, db: Database, photo: Photo,
                      cached: dict[int, Any]) -> tuple[Photo, dict[int, Any]]:
    """Raise the thumbnail version when the cache shows the photo was drawn with another edit state."""
    if all(r["file_modified_timestamp"] == photo.state for r in cached.values()):
        return photo, cached

    def raise_version(c: Any) -> int:
        now = c.execute("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (photo.photo_id,)).fetchone()[0]
        if now != photo.version:  # someone else raised it already
            return int(now)
        c.execute("UPDATE PhotoIds SET thumbnail_version = ? WHERE photo_id = ?", (now + 1, photo.photo_id))
        audit_route.record_change(ctx, c, "photo", photo.photo_id, "thumbnail_version", now, now + 1)
        return int(now) + 1

    photo = replace(photo, version=db.write(raise_version))
    return photo, _cache.lookup(db, photo.file_hash, photo.version)


def _pixels(size: str) -> int:
    return _render.SIZES[size] or _render.FULL_PIXELS


def _draw(db: Database, photo: Photo, sizes: list[str]) -> dict[str, _render.Rendered]:
    path = storage.resolve(db, photo.root_id, photo.relative_path)
    return _render.render(path, sizes, video=photo.video, orientation=photo.orientation, edits=photo.edits)


def _image(photo: Photo, size: str, data: bytes, width: int, height: int) -> ImageData:
    return cast("ImageData", {"data": data, "media_type": _render.media_type(size), "width": width,
                            "height": height, "etag": photo.etag(size)})


def _serve(ctx: RequestContext, photo_id: int, size: str) -> ImageData:
    db = runtime.db()
    photo = find_photo(db, photo_id)
    if size == "full":  # made on demand, never cached (SD-16)
        r = _draw(db, photo, ["full"])["full"]
        return _image(photo, size, r.data, r.width, r.height)
    photo, cached = _bring_up_to_date(ctx, db, photo, _cache.lookup(db, photo.file_hash, photo.version))
    row = cached.get(_pixels(size))
    data = _cache.read(db, row) if row is not None else None
    if data is not None:
        with Image.open(io.BytesIO(data)) as img:
            return _image(photo, size, data, img.width, img.height)
    r = _draw(db, photo, [size])[size]
    _cache.store(db, photo.file_hash, photo.version, _pixels(size), _render.extension(size), r.data, photo.state)
    _cache.evict(db)
    return _image(photo, size, r.data, r.width, r.height)


# -- contract functions ----------------------------------------------------

def get_thumbnail(ctx: RequestContext, photo_id: PhotoId, size: str) -> ImageData:
    if size in ("screen", "full"):
        raise invalid("size", "screen and full sizes come from get_image")
    if size not in _render.THUMB_SIZES:
        raise invalid("size", f"must be one of {', '.join(_render.THUMB_SIZES)}")
    return _serve(ctx, photo_id, size)


def get_image(ctx: RequestContext, photo_id: PhotoId, size: str) -> ImageData:
    if size not in ("screen", "full"):
        raise invalid("size", "must be screen or full")
    return _serve(ctx, photo_id, size)


def get_thumbnail_address(ctx: RequestContext, photo_id: PhotoId) -> ThumbnailAddress:
    photo = find_photo(runtime.db(), photo_id)
    return cast("ThumbnailAddress", {"photo_id": photo.photo_id, "file_hash": photo.file_hash,
                                   "thumbnail_version": photo.version, "sizes": list(_render.THUMB_SIZES)})


def get_video(ctx: RequestContext, photo_id: PhotoId) -> VideoFile:
    """The video's current file as it is (CC-070): read only, never converted."""
    db = runtime.db()
    photo = find_photo(db, photo_id)
    if not photo.video:
        raise invalid("photo_id", f"photo {photo_id} is not a video")
    path = storage.resolve(db, photo.root_id, photo.relative_path)
    try:
        if not path.is_file():
            raise OSError("not a file")
        size = path.stat().st_size
    except OSError:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED,
                           "the video file is not there now; is its disk connected?",
                           {"kind": "video", "id": photo_id}) from None
    return cast("VideoFile", {"path": str(path), "size": size,
                              "media_type": _render.video_media_type(photo.relative_path)})


def get_video_playback(ctx: RequestContext, photo_id: PhotoId) -> Any:
    """What the video holds and how it can play (CC-075)."""
    from core.images import _playback
    found = get_video(ctx, photo_id)
    probe = _playback.probe(found["path"])
    if probe.duration is None:
        row = runtime.db().query_one("SELECT duration_seconds FROM PhotoFields WHERE photo_id = ?", (photo_id,))
        probe.duration = row[0] if row else None
    return {"photo_id": photo_id, "media_type": probe.media_type(found["path"]), "video_codec": probe.video_codec,
            "audio_codec": probe.audio_codec, "width": probe.width, "height": probe.height,
            "duration_seconds": probe.duration, "plays_in_app": probe.plays_in_chromium(found["path"]),
            "can_convert": _playback.abilities().usable,
            "converted_media_type": _playback.CONVERTED_TYPE}


def get_converted_video(ctx: RequestContext, photo_id: PhotoId, size: Any) -> Any:
    """The video converted for playing, from memory or as it is made (CC-075)."""
    from core.images import _playback
    if size not in ("small", "full"):
        raise invalid("size", "small or full")
    found = get_video(ctx, photo_id)
    whole = _playback.cached(found["path"], size)
    if whole is not None:
        return {"media_type": "video/mp4", "whole": whole, "chunks": None}
    row = runtime.db().query_one("SELECT duration_seconds FROM PhotoFields WHERE photo_id = ?", (photo_id,))
    try:
        chunks = _playback.stream(found["path"], size, row[0] if row else None)
    except _playback.CannotConvert as exc:
        if "cannot convert videos" in str(exc):
            raise ServiceError(ErrorCode.NOT_AVAILABLE, "this video can't be converted here; open it in your video "
                               "player", {"kind": "video", "id": photo_id}) from None
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the video file could not be read for playing",
                           {"kind": "video", "id": photo_id}) from None
    return {"media_type": "video/mp4", "whole": None, "chunks": chunks}


def get_video_converter(ctx: RequestContext) -> Any:
    """Whether the computer's ffmpeg can convert videos (CC-075)."""
    import sys
    from core.images import _playback
    can = _playback.abilities()
    platform = {"linux": "linux", "win32": "windows", "darwin": "mac"}.get(sys.platform, "other")
    return {"state": can.problem or "ready", "platform": platform}


def run_check_live_photo_pairs(ctx: RequestContext) -> Any:
    from core.images import _live
    return _live.check_pairs(runtime.db())


def run_pair_live_photos(ctx: RequestContext) -> Any:
    """Pair the Live Photos not paired yet (CC-075)."""
    from core.images import _live
    got = _live.pair_library().as_dict()
    got.pop("seconds", None)
    return got


def _plan(ctx: RequestContext, db: Database, photo_id: int, *, rebuild: bool) -> tuple[Photo, list[str]]:
    """The photo at its current thumbnail version and the sizes to draw: the missing ones, or all of them
    when rebuilding (its cached images are dropped first)."""
    photo = find_photo(db, photo_id)
    if rebuild:
        cached = _cache.lookup(db, photo.file_hash, photo.version)
        photo, _ = _bring_up_to_date(ctx, db, photo, cached)
        _cache.drop(db, photo.file_hash)
        missing = list(_render.THUMB_SIZES)
    else:
        photo, cached = _bring_up_to_date(ctx, db, photo, _cache.lookup(db, photo.file_hash, photo.version))
        missing = [s for s in _render.THUMB_SIZES
                   if _pixels(s) not in cached or not (_cache.folder() / cached[_pixels(s)]["thumbnail_path"]).exists()]
    return photo, missing


def _keep(db: Database, photo: Photo, drawn: dict[str, _render.Rendered]) -> int:
    for size, r in drawn.items():
        _cache.store(db, photo.file_hash, photo.version, _pixels(size), _render.extension(size), r.data, photo.state)
    return len(drawn)


def _make(ctx: RequestContext, db: Database, photo_id: int, *, rebuild: bool) -> int:
    """Make the photo's missing thumbnail sizes (all of them when rebuilding). Returns how many were made."""
    photo, missing = _plan(ctx, db, photo_id, rebuild=rebuild)
    return _keep(db, photo, _draw(db, photo, missing)) if missing else 0


def _failure(photo_id: Any, exc: ServiceError) -> Failure:
    return {"id": photo_id, "code": str(exc.code), "reason": exc.message}


def run_make_thumbnails(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    if not isinstance(photo_ids, list):
        raise invalid("photo_ids", "must be a list of photo IDs")
    db = runtime.db()
    plans: list[tuple[int, Photo | None, list[str], ServiceError | None]] = []
    for pid in dict.fromkeys(photo_ids):
        try:
            plans.append((pid, *_plan(ctx, db, pid, rebuild=False), None))
        except ServiceError as exc:
            plans.append((pid, None, [], exc))

    def draw(plan: tuple[int, Photo | None, list[str], ServiceError | None]) -> Any:
        _, photo, missing, _ = plan
        if photo is None or not missing:
            return {}
        try:
            return _draw(db, photo, missing)
        except ServiceError as exc:
            return exc
    # decoding and shrinking run side by side on the import's workers; the cache rows are written in turn
    changed, failed = 0, []
    for (pid, photo, _, problem), drawn in zip(plans, workers.map(draw, plans)):
        problem = problem or (drawn if isinstance(drawn, ServiceError) else None)
        if problem is not None:
            failed.append(_failure(pid, problem))
        elif photo is not None and drawn:
            changed += 1 if _keep(db, photo, drawn) else 0
    _cache.evict(db)
    return {"changed": changed, "failed": failed}


def _rebuild(handle: JobHandle) -> dict[str, Any]:
    db = runtime.db()
    ids = handle.params["photo_ids"]
    if ids is None:
        ids = [r[0] for r in db.query("SELECT DISTINCT photo_id FROM UniquePhotos ORDER BY photo_id")]
    done = handle.checkpoint or {"next": 0, "changed": 0, "failed": [], "thumbnails": 0}
    while done["next"] < len(ids):
        for pid in ids[done["next"]:done["next"] + BATCH]:
            try:
                done["thumbnails"] += _make(handle.ctx, db, pid, rebuild=True)
                done["changed"] += 1
            except ServiceError as exc:
                done["failed"].append(_failure(pid, exc))
        done["next"] = min(done["next"] + BATCH, len(ids))
        _cache.evict(db)
        handle.progress(done["next"], len(ids))
        handle.save_checkpoint(done)
        handle.stop_if_asked()
    return {"changed": done["changed"], "failed": done["failed"], "thumbnails": done["thumbnails"]}


def start_rebuild_thumbnails(ctx: RequestContext, photo_ids: list[PhotoId] | None) -> JobId:
    if photo_ids is not None:
        if not isinstance(photo_ids, list) or not photo_ids:
            raise invalid("photo_ids", "give at least one photo, or None for the whole archive")
        if len(photo_ids) > MAX_IDS:
            raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
        photo_ids = list(dict.fromkeys(photo_ids))
    runtime.jobs().register(JOB_TYPE, _rebuild, resumable=True)
    return runtime.jobs().submit(ctx, JOB_TYPE, {"photo_ids": photo_ids})


def _edit_state(db: Database, photo: Photo, upright: bool = False) -> str:
    """"" when the photo shows exactly as its file (no edits, no turn of its own); otherwise its edit state.
    upright (CC-080): such a photo whose file has a camera flag other than 1 gives "upright:<flag>"."""
    if photo.video or Path(photo.relative_path).suffix.lower() not in _render.WRITE_FORMATS:
        return ""
    if not photo.edits:
        if photo.orientation is None and not upright:
            return ""
        try:
            flag = _render.file_flag(storage.resolve(db, photo.root_id, photo.relative_path))
        except (OSError, ValueError, SyntaxError) as exc:
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"{Path(photo.relative_path).name} could not be read",
                               {"reason": str(exc)}) from exc
        if photo.orientation is None or flag == photo.orientation:
            return f"upright:{flag}" if upright and flag != 1 else ""
    return photo.state


def run_get_edit_state(ctx: RequestContext, photo_id: PhotoId, upright: bool = False) -> str:
    db = runtime.db()
    return _edit_state(db, find_photo(db, photo_id), bool(upright))


def run_forget_thumbnails(ctx: RequestContext, file_hashes: list[str]) -> int:
    if not isinstance(file_hashes, list) or not all(isinstance(h, str) and h for h in file_hashes):
        raise invalid("file_hashes", "must be a list of file hashes")
    return _cache.forget(runtime.db(), list(dict.fromkeys(file_hashes)))


def run_write_edited_copy(ctx: RequestContext, photo_id: PhotoId, destination: str, upright: bool = False) -> str:
    if not isinstance(destination, str) or not Path(destination).is_absolute():
        raise invalid("destination", "must be an absolute file path")
    db = runtime.db()
    photo = find_photo(db, photo_id)
    source = storage.resolve(db, photo.root_id, photo.relative_path)
    dest = Path(destination)
    state = _edit_state(db, photo, bool(upright))
    if not state:
        try:
            shutil.copyfile(source, dest)
        except OSError as exc:
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"{source.name} could not be copied",
                               {"reason": exc.strerror or str(exc)}) from exc
        return ""
    _render.write_full(source, dest, orientation=photo.orientation, edits=photo.edits)
    return state


def get_thumbnail_cache(ctx: RequestContext) -> ThumbnailCacheInfo:
    used, files = _cache.usage(runtime.db())
    return {"used_bytes": used, "files": files, "limit_mb": _cache.limit_mb()}


def set_thumbnail_cache_limit(ctx: RequestContext, limit_mb: int) -> ThumbnailCacheInfo:
    if not isinstance(limit_mb, int) or isinstance(limit_mb, bool) or not 100 <= limit_mb <= 1_000_000:
        raise invalid("limit_mb", "must be 100 to 1,000,000")
    db = runtime.db()
    old = _cache.limit_mb()
    if old != limit_mb:
        def record(c: Any) -> None:
            audit_route.record_change(ctx, c, "setting", "thumbnail_cache_limit_mb", "limit_mb", old, limit_mb)
            _cache.save_limit_mb(limit_mb)  # last, so a failed record leaves the old limit
        db.write(record)
        _cache.evict(db)
    return get_thumbnail_cache(ctx)


from core.images._fileinfo import get_file_info  # noqa: E402,F401  All file information (CC-072)
