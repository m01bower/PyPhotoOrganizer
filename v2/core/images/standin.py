"""C7 stand-in: small real images made with Pillow from the shared sample library.

Each photo gets a plain picture (Pillow) in a colour of its own, at the size asked
for, as WebP (phone) or JPEG. The cache limit is kept in memory.
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Literal, get_args

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.shapes import ImageSize, JobId, PhotoId
from core.images.service import FileInfo, FileInfoGroup, FileInfoRow, ImageData, ThumbnailAddress, ThumbnailCacheInfo, VideoFile
from core.shared import fakes, runtime

THUMB_SIZES: dict[str, int] = {"phone": 160, "small": 200, "medium": 400, "large": 800}
IMAGE_SIZES: dict[str, int] = {"screen": 1600, "full": 3000}
MAX_IDS = 10_000

_state: dict[str, int] = {}

from PIL import Image  # Pillow is in the version 2 venv
from core.contracts.shapes import BatchResult  # CC-001


def _reset() -> None:
    _state.clear()
    _state["limit_mb"] = 2000


_reset()
fakes.on_reset(_reset)


def _photo(photo_id: PhotoId) -> fakes.FakePhoto:
    lib = fakes.library()
    p = lib.photos.get(photo_id) or lib.vault.get(photo_id)
    if p is None:
        raise ServiceError(ErrorCode.NOT_FOUND, f"photo {photo_id} was not found", {"kind": "photo", "id": photo_id})
    return p


def _render(p: fakes.FakePhoto, long_side: int, fmt: Literal["WEBP", "JPEG"], size: str) -> ImageData:
    width, height = long_side, long_side * 2 // 3
    media: Literal["image/webp", "image/jpeg"] = "image/webp" if fmt == "WEBP" else "image/jpeg"
    colour = ((p.photo_id * 53) % 256, (p.photo_id * 97) % 256, (p.photo_id * 31 + p.thumbnail_version * 40) % 256)
    buf = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buf, fmt, quality=80)
    data = buf.getvalue()
    return {"data": data, "media_type": media, "width": width, "height": height,
            "etag": f"{p.file_hash[:16]}-{p.thumbnail_version}-{size}"}


def get_thumbnail(ctx: RequestContext, photo_id: PhotoId, size: ImageSize) -> ImageData:
    if size in IMAGE_SIZES:
        raise invalid("size", "screen and full sizes come from get_image")
    if size not in THUMB_SIZES:
        raise invalid("size", f"must be one of {', '.join(THUMB_SIZES)}")
    p = _photo(photo_id)
    return _render(p, THUMB_SIZES[size], "WEBP" if size == "phone" else "JPEG", size)


def get_image(ctx: RequestContext, photo_id: PhotoId, size: Literal["screen", "full"] = "screen") -> ImageData:
    if size not in IMAGE_SIZES:
        raise invalid("size", "must be screen or full")
    return _render(_photo(photo_id), IMAGE_SIZES[size], "JPEG", size)


_VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime"}


def _container(brand: bytes, seed: bytes) -> bytes:
    """A tiny MP4/MOV container with a movie header and no frames: real bytes to stream, not playable."""
    import struct

    def box(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", 8 + len(payload)) + kind + payload
    mvhd = box(b"mvhd", bytes(4) + struct.pack(">IIII", 0, 0, 1000, 1000) + struct.pack(">IH", 0x00010000, 0x0100)
               + bytes(10) + struct.pack(">9I", 0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000) + bytes(24)
               + struct.pack(">I", 2))
    return box(b"ftyp", brand + struct.pack(">I", 512) + brand + b"mp42") + box(b"moov", mvhd) + box(b"mdat", seed * 64)


def get_video(ctx: RequestContext, photo_id: PhotoId) -> VideoFile:
    """Stand-in: the sample's video is a small frameless container written to the temp folder (CC-070)."""
    import tempfile
    p = _photo(photo_id)
    if p.media_kind != "video":
        raise invalid("photo_id", f"photo {photo_id} is not a video")
    ext = Path(p.file_name).suffix.lower()
    path = Path(tempfile.gettempdir()) / "pyphoto-standin-videos" / f"{p.file_hash[:16]}{ext}"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_container(b"qt  " if ext == ".mov" else b"isom", hashlib.sha256(p.file_hash.encode()).digest()))
    return {"path": str(path), "size": path.stat().st_size, "media_type": _VIDEO_TYPES.get(ext, "video/mp4")}


def get_thumbnail_address(ctx: RequestContext, photo_id: PhotoId) -> ThumbnailAddress:
    p = _photo(photo_id)
    return {"photo_id": p.photo_id, "file_hash": p.file_hash, "thumbnail_version": p.thumbnail_version,
            "sizes": list(THUMB_SIZES)}  # type: ignore[typeddict-item]


def _rebuild(handle):  # type: ignore[no-untyped-def]
    ids = handle.params["photo_ids"]
    lib = fakes.library()
    if ids is None:
        ids = sorted(lib.photos)
    changed, failed = 0, []
    for i, pid in enumerate(ids, 1):
        if pid in lib.photos or pid in lib.vault:
            changed += 1
        else:
            failed.append({"id": pid, "code": str(ErrorCode.NOT_FOUND), "reason": "photo not found"})
        if i % 100 == 0:
            handle.progress(i, len(ids))
    handle.progress(len(ids), len(ids))
    return {"changed": changed, "failed": failed, "thumbnails": changed * len(THUMB_SIZES)}


def start_rebuild_thumbnails(ctx: RequestContext, photo_ids: list[PhotoId] | None = None) -> JobId:
    if photo_ids is not None:
        if not photo_ids:
            raise invalid("photo_ids", "give at least one photo, or None for the whole archive")
        if len(photo_ids) > MAX_IDS:
            raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
        photo_ids = list(dict.fromkeys(photo_ids))
    runtime.jobs().register("rebuild_thumbnails", _rebuild)
    return runtime.jobs().submit(ctx, "rebuild_thumbnails", {"photo_ids": photo_ids})


def get_thumbnail_cache(ctx: RequestContext) -> ThumbnailCacheInfo:
    files = len(fakes.library().photos) * len(THUMB_SIZES)
    return {"used_bytes": files * 18_000, "files": files, "limit_mb": _state["limit_mb"]}


def set_thumbnail_cache_limit(ctx: RequestContext, limit_mb: int) -> ThumbnailCacheInfo:
    if not isinstance(limit_mb, int) or isinstance(limit_mb, bool) or not 100 <= limit_mb <= 1_000_000:
        raise invalid("limit_mb", "must be 100 to 1,000,000")
    _state["limit_mb"] = limit_mb
    return get_thumbnail_cache(ctx)


assert set(THUMB_SIZES) | set(IMAGE_SIZES) == set(get_args(ImageSize))


# --- Engine-only functions (CC-001): stand-ins do nothing and report nothing left. ---


def run_make_thumbnails(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    return {"changed": 0, "failed": []}  # type: ignore[return-value]


def _state_of(p: fakes.FakePhoto) -> str:
    """"" for a photo with no edits; otherwise a fingerprint of its edits (CC-029)."""
    if not p.edits or p.media_kind == "video":
        return ""
    return hashlib.sha1(json.dumps(p.edits, sort_keys=True, default=str).encode()).hexdigest()[:16]


def run_get_edit_state(ctx: RequestContext, photo_id: PhotoId, upright: bool = False) -> str:
    return _state_of(_photo(photo_id))


def run_forget_thumbnails(ctx: RequestContext, file_hashes: list[str]) -> int:
    """Stand-in: the made-up library keeps no thumbnail cache rows."""
    if not isinstance(file_hashes, list):
        raise invalid("file_hashes", "must be a list of file hashes")
    return 0


def run_write_edited_copy(ctx: RequestContext, photo_id: PhotoId, destination: str, upright: bool = False) -> str:
    if not isinstance(destination, str) or not Path(destination).is_absolute():
        raise invalid("destination", "must be an absolute file path")
    p = _photo(photo_id)
    img = _render(p, IMAGE_SIZES["screen"], "JPEG", "full")
    Path(destination).write_bytes(img["data"])
    return _state_of(p)


def get_file_info(ctx: RequestContext, photo_id: PhotoId) -> FileInfo:
    """Stand-in: made-up groups from the sample photo's own fields, as if read from its file (CC-072)."""
    p = _photo(photo_id)
    exif: list[FileInfoRow] = []
    if p.camera:
        make, _, model = p.camera.partition(" ")
        exif += [{"name": "Make", "value": make}, {"name": "Model", "value": model or p.camera}]
    if p.taken and p.media_kind != "video":
        exif.append({"name": "DateTimeOriginal", "value": p.taken.replace("-", ":", 2).replace("T", " ")})
    exif.append({"name": "ThumbnailImage", "value": "(binary data, 5,120 bytes)"})
    groups: list[FileInfoGroup] = []
    if p.media_kind == "video":
        groups.append({"heading": "Video (QuickTime)", "family": "QuickTime", "rows": [
            {"name": "CreateDate", "value": (p.taken or "0000:00:00 00:00:00").replace("-", ":", 2).replace("T", " ")},
            {"name": "Duration", "value": "0:00:12"}]})
    else:
        groups.append({"heading": "Camera (EXIF)", "family": "EXIF", "rows": exif})
    xmp: list[FileInfoRow] = []
    if p.title:
        xmp.append({"name": "Title", "value": p.title})
    if p.caption:
        xmp.append({"name": "Description", "value": p.caption})
    if p.tags:
        xmp.append({"name": "Subject", "value": ", ".join(sorted(t.split("|")[-1] for t in p.tags))})
    if xmp:
        groups.append({"heading": "XMP", "family": "XMP", "rows": xmp})
    if p.latlon:
        groups.append({"heading": "GPS", "family": "GPS", "rows": [
            {"name": "GPSLatitude", "value": f"{p.latlon[0]:.6f}"}, {"name": "GPSLongitude", "value": f"{p.latlon[1]:.6f}"}]})
    groups.append({"heading": "File", "family": "File", "rows": [
        {"name": "FileName", "value": p.file_name},
        {"name": "MIMEType", "value": "video/quicktime" if p.media_kind == "video" else "image/jpeg"}]})
    return {"photo_id": photo_id, "file_name": p.file_name, "from_file": True, "note": None, "groups": groups}


def get_video_playback(ctx: RequestContext, photo_id: PhotoId) -> dict:
    """Stand-in (CC-075): the sample's video is said to be H.264 that the app plays; no converter here."""
    found = get_video(ctx, photo_id)
    return {"photo_id": photo_id, "media_type": 'video/mp4; codecs="avc1.640028, mp4a.40.2"', "video_codec": "h264",
            "audio_codec": "aac", "width": 1920, "height": 1080, "duration_seconds": 3.0,
            "plays_in_app": found["size"] > 0, "can_convert": False,
            "converted_media_type": 'video/mp4; codecs="avc1.42E01F, mp4a.40.2"'}


def get_video_converter(ctx: RequestContext) -> dict:
    """Stand-in (CC-075): no converter, as on a computer without ffmpeg."""
    return {"state": "not_found", "platform": "linux"}


def get_converted_video(ctx: RequestContext, photo_id: PhotoId, size: str = "small") -> dict:
    """Stand-in (CC-075): nothing converts here, as on a computer without ffmpeg."""
    if size not in ("small", "full"):
        raise invalid("size", "small or full")
    get_video(ctx, photo_id)
    raise ServiceError(ErrorCode.NOT_AVAILABLE, "this video can't be converted here; open it in your video player",
                       {"kind": "video", "id": photo_id})


def run_check_live_photo_pairs(ctx: RequestContext) -> list:  # type: ignore[type-arg]
    """Stand-in (CC-084): the sample library has no Live Photos, so nothing is wrong with them."""
    return []


def run_pair_live_photos(ctx: RequestContext) -> dict:
    """Stand-in (CC-075): the sample library has no Live Photos."""
    return {"identifier": 0, "name_and_time": 0, "not_found": 0, "ambiguous": 0}
