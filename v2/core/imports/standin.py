"""C1 stand-in: imports, sources, import settings and evidence served from sample data.

Three past imports cover the shared sample library: a Canon card (photos 1-18
and the video 48, with a second copy of photo 2, a filtered icon, an unpaired
sidecar and a skipped Thumbs.db), a phone imported with Move (photos 19-32,
a copy of archived photo 1 and one failed file), and an old laptop imported
with review on (photos 33-47 but 37, which was
archived before and looks like one of its similar shots). A new import adds four photos and a video to
the shared library. Nothing is read from disk except the folder check in
add_import_source.
"""
from __future__ import annotations

import os
from typing import Any, Literal

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, feature_off, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, JobId, Page, PersonId, PhotoId, RootId, SessionId, StepProgress
from core.db.connection import utc_now
from core.imports.service import (DEFAULT_SKIPPED_FOLDERS, ClueType, EventClue, EvidenceLine, EvidenceOrigin, FileId, FileStatus,
                                  ImportFile, ImportPreview, ImportRequest, ImportSession, ImportSettings,
                                  ImportSource, ImportSpeed, LeftOutFile, SessionState, SidecarInfo, SourceKind)
from core.shared import fakes, features, runtime
from core.shared.jobs import JobHandle

STATUSES = ("Unpaired", "Skipped", "Filtered", "Staged", "NotKept", "Queued", "Approved", "Archived", "Rejected")
SPEEDS = ("background", "normal", "full")
REQUEST_KEYS = {"sources", "originals", "skip_videos", "include_subfolders", "skip_folder_names", "min_file_size",
                "speed"}
RAW_ENDINGS = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf", ".pef", ".srw", ".raw"}
DEFAULT_ENDINGS = [".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff", ".webp", ".gif", ".mov", ".mp4", ".m4v",
                   ".3gp", ".avi", ".mkv", ".webm", ".mts", ".wmv", ".mpg"]
DEFAULT_SIDECARS = [".xmp", ".aae", ".dop", ".cos", ".on1", ".pp3", ".json", ".picasa.ini", ".myb"]

CARD, PHONE, LAPTOP = "2019-06-20T09:15:00-card", "2022-05-10T18:00:00-phone", "2024-03-02T12:00:00-laptop"

_state: dict[str, Any] = {}


def _file(fid: int, session_id: str, name: str, folder: str, status: str, *, photo_id: int | None = None,
          media_kind: str | None = "photo", size: int | None = 3_100_000, kept: bool = False,
          reason: str | None = None, score: int | None = None, in_archive: bool = False,
          filter_reason: str | None = None, problem: str | None = None, when: str = "") -> dict[str, Any]:
    return {"file_id": fid, "session_id": session_id, "file_name": name, "original_folder": folder,
            "media_kind": media_kind, "file_size": size, "status": status, "status_time": when,
            "photo_id": photo_id, "is_kept": kept, "keep_reason": reason, "own_date_score": score,
            "already_in_archive": in_archive, "filter_reason": filter_reason, "problem": problem,
            "can_try_again": problem is not None}


def _reset() -> None:
    lib = fakes.library()
    files: dict[int, dict[str, Any]] = {}

    def add(session_id: str, name: str, folder: str, status: str, **kw: Any) -> None:
        fid = len(files) + 1
        files[fid] = _file(fid, session_id, name, folder, status, **kw)

    when = "2019-06-20T09:40:00Z"
    for pid in [*range(1, 19), 48]:
        p = lib.photos[pid]
        name = f"MVI_{1000 + pid}.MOV" if p.media_kind == "video" else f"IMG_{1000 + pid}.JPG"
        add(CARD, name, "D:/Cards/2019 Tuscany/DCIM/100CANON", "Archived", photo_id=pid, media_kind=p.media_kind,
            kept=True, reason="best_own_date" if pid == 2 else "only_copy", score=p.date_score, when=when)
    add(CARD, "IMG_1002.JPG", "D:/Cards/2019 Tuscany/Backup", "NotKept", photo_id=2, score=50, size=2_900_000,
        when=when)
    add(CARD, "favicon.png", "D:/Cards/2019 Tuscany/web", "Filtered", size=4_200, filter_reason="filename_pattern",
        when=when)
    add(CARD, "IMG_0999.xmp", "D:/Cards/2019 Tuscany/DCIM/100CANON", "Unpaired", media_kind=None, size=2_048,
        when=when)
    add(CARD, "Thumbs.db", "D:/Cards/2019 Tuscany/DCIM/100CANON", "Skipped", media_kind=None, size=18_432, when=when)
    when = "2022-05-10T18:30:00Z"
    for pid in range(19, 33):
        add(PHONE, f"IMG_{5000 + pid}.HEIC", "Phone/DCIM/100APPLE", "Archived", photo_id=pid, kept=True,
            reason="only_copy", score=lib.photos[pid].date_score, when=when)
    add(PHONE, "2019-06-14-100000.jpg", "Phone/DCIM/Shared", "NotKept", photo_id=1, score=50, in_archive=True,
        when=when)
    add(PHONE, "IMG_5999.HEIC", "Phone/DCIM/100APPLE", "Staged", problem="the archive copy could not be read back",
        when=when)
    when = "2024-03-02T12:50:00Z"
    for pid in (*range(33, 37), *range(38, 48)):   # 37 was archived before: a similar shot "looks like" it (C2)
        p = lib.photos[pid]
        add(LAPTOP, p.file_name, p.folder, "Archived", photo_id=pid, kept=True, reason="only_copy",
            score=p.date_score, size=24_000_000 if p.file_name.endswith(".tif") else 2_400_000, when=when)

    def session(sid: str, root_id: int, name: str, started: str, finished: str, originals: str, review: bool,
                deleted: int = 0) -> dict[str, Any]:
        return {"session_id": sid, "job_id": None, "source_root_id": root_id, "source_name": name,
                "started": started, "finished": finished, "state": "finished", "originals": originals,
                "review_before_archive": review, "speed": "normal", "skip_videos": False,
                "originals_deleted": deleted, "album_id": None}

    _state.clear()
    _state.update({
        "files": files,
        "sessions": {
            CARD: session(CARD, 11, "Canon card", "2019-06-20T09:15:00Z", "2019-06-20T09:40:00Z", "copy", False),
            PHONE: session(PHONE, 12, "Phone", "2022-05-10T18:00:00Z", "2022-05-10T18:30:00Z", "move", False, 14),
            LAPTOP: session(LAPTOP, 13, "Old laptop", "2024-03-02T12:00:00Z", "2024-03-02T12:50:00Z", "copy",
                            True),
        },
        "sources": {
            11: {"root_id": 11, "name": "Canon card", "kind": "card", "path": None, "reachable": True,
                 "last_imported": "2019-06-20T09:15:00Z", "new": 4, "owner_id": 1},
            12: {"root_id": 12, "name": "Phone", "kind": "phone", "path": None, "reachable": True,
                 "last_imported": "2022-05-10T18:00:00Z", "new": 4, "owner_id": 2},     # Anna's phone (CC-004)
            13: {"root_id": 13, "name": "Old laptop", "kind": "folder", "path": None, "reachable": False,
                 "last_imported": "2024-03-02T12:00:00Z", "new": None, "owner_id": 1},
        },
        "settings": {"file_endings": list(DEFAULT_ENDINGS), "sidecar_extensions": list(DEFAULT_SIDECARS),
                     "import_speed": "normal", "skipped_folder_names": list(DEFAULT_SKIPPED_FOLDERS)},
        "next_root": 20,
        "next_session": 1,
        "watched": {},                 # CC-077: nothing is watched until chosen
        "next_watch": 1,
        "watched_words": [],
    })


fakes.on_reset(_reset)
_reset()


# -- helpers -----------------------------------------------------------------------

def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def _session_files(sid: str) -> list[dict[str, Any]]:
    return [f for f in _state["files"].values() if f["session_id"] == sid]


def _get_session(sid: str) -> dict[str, Any]:
    s = _state["sessions"].get(sid)
    if s is None:
        raise not_found("import session", sid)
    return s


def _review_on() -> bool:
    return features.is_on(runtime.db(), "review_before_archive")


def _import_running(ctx: RequestContext) -> bool:
    jobs = [*runtime.jobs().list_jobs(ctx, job_type="import", page_size=50)["items"],
            *runtime.jobs().list_jobs(ctx, job_type="auto_import", page_size=50)["items"]]
    return any(j["state"] in ("queued", "running", "paused", "cancelling") for j in jobs)


def _totals(files: list[dict[str, Any]], sid: str) -> dict[str, int]:
    def n(*statuses: str) -> int:
        return sum(1 for f in files if f["status"] in statuses)
    lib = fakes.library()
    fav = sum(1 for f in files if f["is_kept"] and f["photo_id"] in lib.photos and lib.photos[f["photo_id"]].favourite)
    return {"found": len(files), "added": n("Approved", "Archived"), "waiting": n("Queued"),
            "already_in_archive": sum(1 for f in files if f["already_in_archive"]),
            "copies_in_import": sum(1 for f in files if f["status"] == "NotKept" and not f["already_in_archive"]),
            "similar_shots": 5 if sid == LAPTOP else 0, "looks_like_archived": 1 if sid == LAPTOP else 0,
            "filtered": n("Filtered"), "skipped": n("Skipped"), "unpaired": n("Unpaired"),
            "failed": sum(1 for f in files if f["problem"]), "rejected": n("Rejected"), "favourites_found": fav,
            "dates_to_check": sum(1 for f in files if f["is_kept"] and f["status"] in ("Approved", "Archived")
                                  and f["photo_id"] in lib.photos
                                  and lib.photos[f["photo_id"]].review_status == "Pending"),
            "dates_to_check_waiting": sum(1 for f in files if f["is_kept"] and f["status"] in ("Staged", "Queued")
                                          and f["photo_id"] in lib.photos
                                          and lib.photos[f["photo_id"]].review_status == "Pending"),
            "live_clips": 0, "iphone_edited_copies": 0, "iphone_edits_updated": 0, "iphone_edits_to_check": 0}


def _left_out(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The files with no copy in the archive because they were left out (CC-091)."""
    return [f for f in sorted(files, key=lambda f: f["file_id"])
            if f["status"] in ("Filtered", "Skipped", "Unpaired") and not f["problem"]]


def _session_shape(s: dict[str, Any]) -> ImportSession:
    files = _session_files(s["session_id"])
    totals = _totals(files, s["session_id"])
    state = s["state"]
    if state == "finished" and totals["waiting"]:
        state = "waiting_for_approval"
    recent = [f["photo_id"] for f in reversed(files) if f["is_kept"] and f["photo_id"]][:12]
    # Only once every photo is in the archive (CC-088): not while one waits, nor when one was rejected.
    copied = state == "finished" and totals["failed"] == 0 and totals["rejected"] == 0
    out = _left_out(files)
    return {**{k: s[k] for k in ("session_id", "job_id", "source_root_id", "source_name", "started", "finished",
                                 "originals", "review_before_archive", "speed", "skip_videos",
                                 "originals_deleted", "album_id")},
            "state": state, "totals": totals, "photos_all_copied": copied,  # type: ignore[typeddict-item]
            "safe_to_delete_originals": copied and s["originals"] == "copy" and not out,
            "left_out": {"count": len(out), "names": [f["file_name"] for f in out[:5]]},
            "originals_deleted_damaged": 0,
            "originals_left": max(0, totals["found"] - s["originals_deleted"]) if s["originals"] == "move" else 0,
            "recent_photo_ids": recent}


def _source_shape(src: dict[str, Any]) -> ImportSource:
    reachable = src["reachable"] if src["path"] is None else os.path.isdir(src["path"])
    return {"root_id": src["root_id"], "name": src["name"], "kind": src["kind"], "is_reachable": reachable,
            "last_imported": src["last_imported"], "new_photo_count": src["new"] if reachable else None,
            "review_first": _review_on(), "owner_id": src["owner_id"],
            "make_album": bool(src.get("make_album", False))}


def _check_request(ctx: RequestContext, request: ImportRequest) -> list[dict[str, Any]]:
    """Validate a request; return the sources with review_first resolved."""
    if not isinstance(request, dict):
        raise invalid("request", "must be an object")
    extra = set(request) - REQUEST_KEYS
    if extra:
        raise invalid("request", f"unknown keys: {', '.join(sorted(extra))}")
    sources = request.get("sources") or []
    if not sources:
        raise invalid("sources", "choose at least one source")
    if request.get("originals", "copy") not in ("copy", "move"):
        raise invalid("originals", "must be copy or move")
    if request.get("speed", "normal") not in SPEEDS:
        raise invalid("speed", "must be background, normal or full")
    size = request.get("min_file_size")
    if size is not None and (not isinstance(size, int) or isinstance(size, bool) or size < 0):
        raise invalid("min_file_size", "must be a number of bytes, 0 or more")
    names = request.get("skip_folder_names", [])
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise invalid("skip_folder_names", "must be a list of folder names")
    review_default = _review_on()
    seen: set[int] = set()
    out = []
    for choice in sources:
        rid = choice.get("root_id")
        if rid in seen:
            raise invalid("sources", f"source {rid} is given twice")
        seen.add(rid)
        src = _state["sources"].get(rid)
        if src is None:
            raise not_found("import source", rid)
        if not isinstance(choice, dict) or set(choice) - {"root_id", "review_first", "make_album", "add_to_album"}:
            raise invalid("sources", "each source is {root_id, review_first, make_album, add_to_album}")
        make = choice.get("make_album", bool(src.get("make_album", False)))
        if not isinstance(make, bool):
            raise invalid("make_album", "must be true or false")
        review = choice.get("review_first", review_default)
        if review and not review_default:
            raise feature_off("review_before_archive")
        if not _source_shape(src)["is_reachable"]:
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, f"{src['name']} is not connected to this machine",
                               {"root_id": rid})
        add_to = choice.get("add_to_album")
        if add_to is not None and (not isinstance(add_to, int) or isinstance(add_to, bool)):
            raise invalid("add_to_album", "must be an album id")
        out.append({"root_id": rid, "review_first": bool(review), "make_album": make, "add_to_album": add_to})
    return out


def _album_clash(ctx: RequestContext, name: str) -> dict[str, Any] | None:
    """Another album with the name the source's album would get (CC-064, D-23)."""
    import core.albums.service as albums
    for a in albums.find_albums(ctx, name, page_size=200)["items"]:
        if a["name"].casefold() == name.strip().casefold() and not a.get("is_folder_tree"):
            return {"album_id": a["album_id"], "name": a["name"],
                    "kind": "filter" if a.get("membership") == "filter" else "hand_picked"}
    return None


def _check_album_names(ctx: RequestContext, sources: list[dict[str, Any]]) -> None:
    for c in sources:
        name = _state["sources"][c["root_id"]]["name"]
        clash = _album_clash(ctx, name) if c["make_album"] else None
        if clash and c.get("add_to_album") != clash["album_id"]:
            raise ServiceError(ErrorCode.CONFLICT, f"An album called {clash['name']} already exists. Add these "
                               f"photos to it, or choose another name for {name}",
                               {"root_id": c["root_id"], "album_id": clash["album_id"], "name": clash["name"]})


def _sample_counts(rid: int, skip_videos: bool, review: bool, make_album: bool = False,
                   clash: dict[str, Any] | None = None) -> dict[str, Any]:
    src = _state["sources"][rid]
    photos = src["new"] or 0
    videos = 0 if skip_videos or not photos else 1
    already = sum(1 for f in _state["files"].values()
                  if f["is_kept"] and _state["sessions"][f["session_id"]]["source_root_id"] == rid)
    to_import = photos + videos
    return {"root_id": rid, "name": src["name"], "photos": photos, "videos": videos, "sidecars": 1 if photos else 0,
            "unpaired_sidecars": 0, "skipped": (1 if photos else 0) + (1 if skip_videos and photos else 0),
            "already_imported": already, "straight_to_archive": 0 if review else to_import,
            "waiting_for_approval": to_import if review else 0,
            "new_album": src["name"] if to_import and make_album else None,
            "album_folders": 2 if to_import else 0, "make_album": make_album, "album_name": src["name"],
            "album_clash": clash,
            "bytes": to_import * 3_100_000}


def _new_photo(name: str, folder: str, kind: str, review: bool, owner_id: int) -> int:
    pid = fakes.next_id("photo")
    fakes.library().photos[pid] = fakes.FakePhoto(
        photo_id=pid, file_name=name, taken=None, precision=None, place=None, latlon=None, camera=None,
        folder=folder, media_kind=kind, date_level=5, date_score=12, review_status="Pending",
        stage="queued" if review else "archived", file_hash=f"{pid:064x}", owner_id=owner_id)
    return pid


def _bring_in(f: dict[str, Any], review: bool) -> None:
    if f["photo_id"] is None:
        session = _state["sessions"].get(f["session_id"], {})
        owner = _state["sources"].get(session.get("source_root_id"), {}).get("owner_id", 1)   # CC-004 item 2
        f["photo_id"] = _new_photo(f["file_name"], f["original_folder"], f["media_kind"] or "photo", review, owner)
    f.update(status="Queued" if review else "Archived", is_kept=True, keep_reason="only_copy", problem=None,
             filter_reason=None, own_date_score=12, status_time=utc_now())


def _handle(job: JobHandle) -> dict[str, Any]:
    params = job.params
    if params["kind"] == "retry":
        return _handle_retry(job)
    session_ids, changed = [], 0
    for i, choice in enumerate(params["sources"]):
        rid, review = choice["root_id"], choice["review_first"]
        counts = _sample_counts(rid, params["skip_videos"], review)
        with fakes.lock():
            src = _state["sources"][rid]
            sid = f"{utc_now()}-{rid}-{_state['next_session']}"
            _state["next_session"] += 1
            _state["sessions"][sid] = {
                "session_id": sid, "job_id": job.job_id, "source_root_id": rid, "source_name": src["name"],
                "started": utc_now(), "finished": None, "state": "running",
                "originals": choice.get("originals", params["originals"]),
                "review_before_archive": review, "speed": params["speed"], "skip_videos": params["skip_videos"],
                "originals_deleted": 0, "album_id": None}
            folder = src["name"]
            files = _state["files"]

            def add(name: str, status: str, **kw: Any) -> dict[str, Any]:
                fid = max(files, default=0) + 1
                files[fid] = _file(fid, sid, name, folder, status, when=utc_now(), **kw)
                return files[fid]
            for n in range(counts["photos"]):
                _bring_in(add(f"IMG_{9000 + n}.JPG", "Staged"), review)
                changed += 1
            if counts["photos"]:
                video = add("MVI_9100.MP4", "Skipped" if params["skip_videos"] else "Staged", media_kind="video")
                if not params["skip_videos"]:
                    _bring_in(video, review)
                    changed += 1
                add("Thumbs.db", "Skipped", media_kind=None, size=18_432)
            s = _state["sessions"][sid]
            s.update(state="finished", finished=utc_now())
            if choice.get("originals", params["originals"]) == "move" and not review:
                s["originals_deleted"] = counts["photos"] + counts["videos"]
            src.update(last_imported=s["started"], new=0)
            if choice.get("watch_id") is not None:
                n = counts["photos"] + counts["videos"]
                text = (f"{n} new photos from '{src['name']}' are waiting for approval (Waiting for approval)."
                        if review else f"{n} new photos from '{src['name']}' added to your library.")
                w = _state["watched"].get(choice["watch_id"])
                if w is not None:
                    w.update(last_run=utc_now(), last_run_words=text)
                _state["watched_words"].append(text)
        session_ids.append(sid)
        job.progress(i + 1, len(params["sources"]))
    out: dict[str, Any] = {"changed": changed, "failed": [], "session_ids": session_ids}
    if params.get("watched"):
        out["words"] = list(_state["watched_words"])
    return out


def _handle_retry(job: JobHandle) -> dict[str, Any]:
    p = job.params
    changed, failed = 0, []
    with fakes.lock():
        review = _state["sessions"][p["session_id"]]["review_before_archive"]
        for fid in dict.fromkeys(p["file_ids"]):
            f = _state["files"].get(fid)
            if f is None or f["session_id"] != p["session_id"]:
                failed.append(Failure(id=fid, code=str(ErrorCode.NOT_FOUND), reason="file not in this import"))
            elif p["which"] == "failed" and not f["problem"]:
                failed.append(Failure(id=fid, code=str(ErrorCode.CONFLICT), reason="the file did not fail"))
            elif p["which"] == "filtered" and f["status"] != "Filtered":
                failed.append(Failure(id=fid, code=str(ErrorCode.CONFLICT), reason="the file was not filtered"))
            else:
                _bring_in(f, review)
                changed += 1
    return {"changed": changed, "failed": failed}


def _submit(ctx: RequestContext, params: dict[str, Any], job_type: str = "import") -> JobId:
    runtime.jobs().register(job_type, _handle, resumable=True)
    return runtime.jobs().submit(ctx, job_type, params)


# -- the import --------------------------------------------------------------------

def start_import(ctx: RequestContext, request: ImportRequest) -> JobId:
    sources = _check_request(ctx, request)
    if _import_running(ctx):
        raise ServiceError(ErrorCode.CONFLICT, "an import is already running")
    _check_album_names(ctx, sources)
    with fakes.lock():
        for c in sources:                  # the choice is remembered for the source's next import (CC-064)
            _state["sources"][c["root_id"]]["make_album"] = c["make_album"]
    return _submit(ctx, {"kind": "import", "sources": sources, "originals": request.get("originals", "copy"),
                         "skip_videos": bool(request.get("skip_videos", False)),
                         "speed": request.get("speed", _state["settings"]["import_speed"])})


def preview_import(ctx: RequestContext, request: ImportRequest) -> ImportPreview:
    sources = _check_request(ctx, request)
    skip = bool(request.get("skip_videos", False))
    per = [_sample_counts(c["root_id"], skip, c["review_first"], c["make_album"],
                          _album_clash(ctx, _state["sources"][c["root_id"]]["name"])) for c in sources]
    return {"sources": per,  # type: ignore[typeddict-item]
            "straight_to_archive": sum(s["straight_to_archive"] for s in per),
            "waiting_for_approval": sum(s["waiting_for_approval"] for s in per),
            "already_imported": sum(s["already_imported"] for s in per),
            "skipped": sum(s["skipped"] for s in per),
            "to_import": sum(s["photos"] + s["videos"] for s in per),
            "bytes": sum(s["bytes"] for s in per)}


def start_retry_import_files(ctx: RequestContext, session_id: SessionId, file_ids: list[FileId],
                             which: Literal["failed", "filtered"] = "failed") -> JobId:
    s = _get_session(session_id)
    if not file_ids:
        raise invalid("file_ids", "at least one file is needed")
    if which not in ("failed", "filtered"):
        raise invalid("which", "must be failed or filtered")
    if s["state"] == "running":
        raise ServiceError(ErrorCode.CONFLICT, "this import is still running")
    return _submit(ctx, {"kind": "retry", "session_id": session_id, "file_ids": list(file_ids), "which": which})


def get_import_session(ctx: RequestContext, session_id: SessionId) -> ImportSession:
    return _session_shape(_get_session(session_id))


def list_import_sessions(ctx: RequestContext, state: SessionState | None = None,
                         source_root_id: RootId | None = None, cursor: str | None = None,
                         page_size: int | None = None) -> Page[ImportSession]:
    rows = [_session_shape(s) for s in sorted(_state["sessions"].values(), key=lambda s: s["started"], reverse=True)]
    rows = [r for r in rows if (state is None or r["state"] == state)
            and (source_root_id is None or r["source_root_id"] == source_root_id)]
    return _page(rows, cursor, page_size)


def list_import_files(ctx: RequestContext, session_id: SessionId, status: FileStatus | None = None,
                      text: str | None = None, failed_only: bool = False, cursor: str | None = None,
                      page_size: int | None = None) -> Page[ImportFile]:
    _get_session(session_id)
    if status is not None and status not in STATUSES:
        raise invalid("status", f"unknown status {status}")
    t = (text or "").strip().lower()
    files = sorted(_session_files(session_id), key=lambda f: f["file_id"])
    rows = [{**f, "went_to": _went_to(f), "exported": f.get("exported")} for f in files
            if (status is None or f["status"] == status) and (not failed_only or f["problem"])
            and (not t or t in f["file_name"].lower() or t in f["original_folder"].lower())]
    return _page(rows, cursor, page_size)


def list_left_out_files(ctx: RequestContext, session_id: SessionId, cursor: str | None = None,
                        page_size: int | None = None) -> Page[LeftOutFile]:
    _get_session(session_id)
    why = {"Filtered": "filtered", "Unpaired": "notes"}
    return _page([{"file_name": f["file_name"], "original_folder": f["original_folder"],
                   "why": why.get(f["status"], "video" if f["media_kind"] == "video" else "not_photo")}
                  for f in _left_out(_session_files(session_id))], cursor, page_size)


def _went_to(f: dict[str, Any]) -> str | None:
    """The date folder of a filed photo, the staging folder of a waiting one (CC-008)."""
    p = fakes.library().photos.get(f["photo_id"]) if f["is_kept"] else None
    if p is None:
        return None
    if f["status"] == "Queued":
        return f"_Import/{f['session_id']}"
    if f["status"] not in ("Approved", "Archived"):
        return None
    y, m, d = ((p.taken or "")[:10].split("-") + ["", "", ""])[:3]
    return f"{y or '0000'}/{m or '00'}/{d or '00'}"


# -- import sources ------------------------------------------------------------------

def list_import_sources(ctx: RequestContext, cursor: str | None = None,
                        page_size: int | None = None) -> Page[ImportSource]:
    rows = [_source_shape(s) for s in sorted(_state["sources"].values(), key=lambda s: s["name"].lower())]
    return _page(rows, cursor, page_size)


def add_import_source(ctx: RequestContext, folder: str, name: str | None = None,
                      kind: SourceKind = "folder") -> ImportSource:
    if not isinstance(folder, str) or not os.path.isabs(folder):
        raise invalid("folder", "must be a full path chosen in the folder picker")
    if not os.path.isdir(folder):
        raise invalid("folder", "is not a folder on this machine")
    if kind not in ("card", "folder", "phone"):
        raise invalid("kind", "must be card, folder or phone")
    if name is not None and not name.strip():
        raise invalid("name", "a source needs a name")
    norm = os.path.normcase(os.path.realpath(folder))
    with fakes.lock():
        for s in _state["sources"].values():
            if s["path"] and os.path.normcase(os.path.realpath(s["path"])) == norm:
                raise ServiceError(ErrorCode.CONFLICT, "this folder is already a source", {"root_id": s["root_id"]})
        rid = _state["next_root"]
        _state["next_root"] += 1
        _state["sources"][rid] = {"root_id": rid, "name": (name or os.path.basename(norm.rstrip(os.sep))).strip(),
                                  "kind": kind, "path": folder, "reachable": True, "last_imported": None, "new": 4,
                                  "owner_id": 1}
        return _source_shape(_state["sources"][rid])


def set_source_owner(ctx: RequestContext, root_id: RootId, person_id: PersonId) -> ImportSource:
    with fakes.lock():
        src = _state["sources"].get(root_id)
        if src is None:
            raise not_found("import source", root_id)
        fakes.get_person(person_id)
        src["owner_id"] = person_id
        return _source_shape(src)


def set_damaged_files_kept(ctx: RequestContext, photo_ids: list[PhotoId], kept: bool = True) -> BatchResult:
    if not isinstance(photo_ids, list) or not photo_ids or \
            any(not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise invalid("photo_ids", "a list of photo IDs is needed")
    if not isinstance(kept, bool):
        raise invalid("kept", "must be true or false")
    return {"changed": 0, "failed": [Failure(id=i, code="NOT_FOUND", reason="this photo's file is not damaged")
                                     for i in dict.fromkeys(photo_ids)]}


def start_watched_folders(ctx: RequestContext, scheduled: bool = False) -> JobId:
    if not isinstance(scheduled, bool):
        raise invalid("scheduled", "must be true or false")
    if _import_running(ctx):
        raise ServiceError(ErrorCode.CONFLICT, "an import is already running")
    review_on = _review_on()
    with fakes.lock():
        _state["watched_words"] = []
        sources = []
        for w in sorted(_state["watched"].values(), key=lambda w: w["watch_id"]):
            src = _state["sources"][w["root_id"]]
            if not w["enabled"] or (scheduled and w["run_when"] != "schedule"):
                continue
            if not _source_shape(src)["is_reachable"]:
                _state["watched_words"].append(f"'{src['name']}' can't be reached now (is the disk connected?).")
                continue
            if w["review_first"] and not review_on:
                _state["watched_words"].append(f"'{src['name']}' waits for approval, but Waiting for approval is off.")
                continue
            sources.append({"root_id": w["root_id"], "review_first": w["review_first"],
                            "make_album": w["album_mode"] == "folder_tree", "originals": w["originals"],
                            "watch_id": w["watch_id"]})
    return _submit(ctx, {"kind": "import", "watched": True, "sources": sources, "originals": "copy",
                         "skip_videos": False, "speed": _state["settings"]["import_speed"]}, "auto_import")


WATCH_KEYS = {"name", "album_mode", "album_id", "originals", "owner_id", "review_first", "run_when", "enabled"}


def _watched_shape(w: dict[str, Any]) -> dict[str, Any]:
    src = _state["sources"][w["root_id"]]
    shape = _source_shape(src)
    album_name = None
    if w["album_mode"] == "folder_tree":
        album_name = src["name"]
    elif w["album_mode"] == "album" and w["album_id"] is not None:
        album_name = fakes.library().albums[w["album_id"]]["name"] if w["album_id"] in fakes.library().albums else None
    return {"watch_id": w["watch_id"], "root_id": w["root_id"], "name": src["name"], "folder": src["path"],
            "is_reachable": shape["is_reachable"], "new_photo_count": shape["new_photo_count"],
            "album_mode": w["album_mode"], "album_id": w["album_id"], "album_name": album_name, "album_clash": None,
            "originals": w["originals"], "owner_id": src["owner_id"], "review_first": w["review_first"],
            "run_when": w["run_when"], "enabled": w["enabled"], "last_run": w.get("last_run"),
            "last_run_words": w.get("last_run_words")}


def _watch_changes(changes: Any) -> dict[str, Any]:
    if changes is None:
        return {}
    if not isinstance(changes, dict) or set(changes) - WATCH_KEYS:
        raise invalid("changes", "unknown keys")
    c = dict(changes)
    if "album_mode" in c and c["album_mode"] not in ("none", "album", "folder_tree"):
        raise invalid("album_mode", "must be none, album or folder_tree")
    if "originals" in c and c["originals"] not in ("copy", "move"):
        raise invalid("originals", "must be copy or move")
    if "run_when" in c and c["run_when"] not in ("schedule", "manual"):
        raise invalid("run_when", "must be schedule or manual")
    for key in ("review_first", "enabled"):
        if key in c and not isinstance(c[key], bool):
            raise invalid(key, "must be true or false")
    if c.get("review_first") and not _review_on():
        raise feature_off("review_before_archive")
    return c


def _watch_apply(w: dict[str, Any], c: dict[str, Any]) -> None:
    mode = c.get("album_mode", w["album_mode"])
    album_id = c.get("album_id", w["album_id"])
    if mode == "album":
        if album_id is None:
            raise invalid("album_id", "choose the album the new photos go to")
        if album_id not in fakes.library().albums:
            raise not_found("album", album_id)
    elif mode == "none":
        album_id = None
    if "owner_id" in c:
        fakes.get_person(c["owner_id"])
        _state["sources"][w["root_id"]]["owner_id"] = c["owner_id"]
    if "name" in c:
        _state["sources"][w["root_id"]]["name"] = str(c["name"]).strip()
    w.update({k: v for k, v in c.items() if k in ("originals", "review_first", "run_when", "enabled")},
             album_mode=mode, album_id=album_id)


def list_watched_folders(ctx: RequestContext) -> Any:
    with fakes.lock():
        folders = sorted((_watched_shape(w) for w in _state["watched"].values()), key=lambda f: f["name"].lower())
        return {"folders": folders, "review_available": _review_on(), "last_job_id": None, "last_run": None,
                "last_run_words": list(_state["watched_words"])}


def add_watched_folder(ctx: RequestContext, folder: str, changes: Any = None) -> Any:
    c = _watch_changes(changes)
    try:
        rid = add_import_source(ctx, folder, c.get("name"))["root_id"]
    except ServiceError as exc:
        if exc.code is not ErrorCode.CONFLICT or "root_id" not in exc.details:
            raise
        rid = exc.details["root_id"]
    with fakes.lock():
        if any(w["root_id"] == rid for w in _state["watched"].values()):
            raise ServiceError(ErrorCode.CONFLICT, "this folder is already watched", {"root_id": rid})
        wid = _state["next_watch"]
        w = {"watch_id": wid, "root_id": rid, "album_mode": "none", "album_id": None, "originals": "copy",
             "review_first": _review_on(), "run_when": "schedule", "enabled": True}
        _watch_apply(w, {k: v for k, v in c.items() if k != "name"})
        _state["next_watch"] += 1
        _state["watched"][wid] = w
        return _watched_shape(w)


def update_watched_folder(ctx: RequestContext, watch_id: int, changes: Any) -> Any:
    c = _watch_changes(changes)
    with fakes.lock():
        w = _state["watched"].get(watch_id)
        if w is None:
            raise not_found("watched folder", watch_id)
        _watch_apply(w, c)
        return _watched_shape(w)


def remove_watched_folder(ctx: RequestContext, watch_id: int) -> None:
    with fakes.lock():
        if _state["watched"].pop(watch_id, None) is None:
            raise not_found("watched folder", watch_id)


def remove_import_source(ctx: RequestContext, root_id: RootId) -> None:
    with fakes.lock():
        if root_id not in _state["sources"]:
            raise not_found("import source", root_id)
        if any(s["state"] == "running" and s["source_root_id"] == root_id for s in _state["sessions"].values()):
            raise ServiceError(ErrorCode.CONFLICT, "an import from this source is running")
        del _state["sources"][root_id]


# -- settings ------------------------------------------------------------------------

def get_import_settings(ctx: RequestContext) -> ImportSettings:
    s = _state["settings"]
    return {"file_endings": list(s["file_endings"]), "sidecar_extensions": list(s["sidecar_extensions"]),
            "import_speed": s["import_speed"], "skipped_folder_names": list(s["skipped_folder_names"])}


def _endings(field: str, endings: list[str]) -> list[str]:
    if not isinstance(endings, list):
        raise invalid(field, "must be a list of file endings")
    out: list[str] = []
    for e in endings:
        if not isinstance(e, str) or not e.strip().strip("."):
            raise invalid(field, "an ending cannot be empty")
        e = e.strip().lower()
        e = e if e.startswith(".") else "." + e
        if e not in out:
            out.append(e)
    return out


def set_file_endings(ctx: RequestContext, endings: list[str]) -> list[str]:
    new = _endings("endings", endings)
    if not new:
        raise invalid("endings", "at least one file ending is needed")
    raw = RAW_ENDINGS.intersection(new)
    if raw:
        raise invalid("endings", f"RAW files are for a later version: {', '.join(sorted(raw))}")
    both = set(new) & set(_state["settings"]["sidecar_extensions"])
    if both:
        raise invalid("endings", f"also a sidecar ending: {', '.join(sorted(both))}")
    _state["settings"]["file_endings"] = new
    return list(new)


def set_sidecar_extensions(ctx: RequestContext, endings: list[str]) -> list[str]:
    new = _endings("endings", endings)
    both = set(new) & set(_state["settings"]["file_endings"])
    if both:
        raise invalid("endings", f"also a media ending: {', '.join(sorted(both))}")
    _state["settings"]["sidecar_extensions"] = new
    return list(new)


def set_import_speed(ctx: RequestContext, speed: ImportSpeed) -> ImportSpeed:
    if speed not in SPEEDS:
        raise invalid("speed", "must be background, normal or full")
    _state["settings"]["import_speed"] = speed
    return speed


def set_skipped_folder_names(ctx: RequestContext, names: list[str]) -> list[str]:
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise invalid("names", "must be a list of folder names")
    out: list[str] = []
    for n in names:
        n = n.strip()
        if "/" in n or "\\" in n:
            raise invalid("names", "a folder name cannot contain a slash")
        if n and n not in out:
            out.append(n)
    _state["settings"]["skipped_folder_names"] = out
    return list(out)


# -- evidence ------------------------------------------------------------------------

def _kept_file(photo_id: int) -> dict[str, Any] | None:
    for f in _state["files"].values():
        if f["photo_id"] == photo_id and f["is_kept"]:
            return f
    return None


def _sidecars(photo_id: int) -> list[SidecarInfo]:
    p = fakes.get_photo(photo_id)
    f = _kept_file(photo_id)
    base = (f["file_name"] if f else p.file_name).rsplit(".", 1)[0]
    sid, read = (f["session_id"], f["status_time"]) if f else (None, "2019-06-20T09:40:00Z")
    out: list[SidecarInfo] = []

    def add(kind: str, name: str, strength: str, size: int) -> None:
        out.append({"sidecar_id": photo_id * 10 + len(out) + 1, "kind": kind, "file_name": name,  # type: ignore[typeddict-item]
                    "link_strength": strength, "is_stale": False, "version_kind": "original",  # type: ignore[typeddict-item]
                    "size": size, "sha256": f"{photo_id * 10 + len(out) + 1:064x}", "session_id": sid, "read": read,
                    "not_kept": None})
    if photo_id == 1:
        add("xmp", f"{base}.xmp", "locked", 6_144)
    elif 19 <= photo_id <= 32:
        add("aae", f"{base}.AAE", "locked", 1_210)
    elif 43 <= photo_id <= 47:
        add("takeout_json", f"{p.file_name}.json", "probable", 880)
    return out


def _evidence(photo_id: int) -> list[EvidenceLine]:
    p = fakes.get_photo(photo_id)
    f = _kept_file(photo_id)
    name = f["file_name"] if f else p.file_name
    folder = f["original_folder"] if f else p.folder
    sid = f["session_id"] if f else CARD
    read = (f["status_time"] if f else "") or "2019-06-20T09:40:00Z"
    rows: list[tuple[str, str | None, str, str | None, int | None]] = []
    if p.camera:
        make, _, model = p.camera.partition(" ")
        rows += [("file", "IFD0", "Make", make, None), ("file", "IFD0", "Model", p.camera, None)]
        if p.taken and p.precision == "time":
            rows.append(("file", "ExifIFD", "DateTimeOriginal", p.taken.replace("-", ":").replace("T", " "), None))
        rows += [("file", "ExifIFD", "ExifImageWidth", "6000", None), ("file", "ExifIFD", "ExifImageHeight", "4000", None),
                 ("file", "IFD1", "ThumbnailImage", None, None)]
    rows += [("filename", None, "FileName", name, None), ("folder", None, "Directory", folder, None),
             ("os", None, "FileModifyDate", read, None)]
    for sc in _sidecars(photo_id):
        if sc["kind"] == "takeout_json":
            rows.append(("sidecar", "JSON", "PhotoTakenTimeTimestamp", "1262304000", sc["sidecar_id"]))
        elif sc["kind"] == "aae":
            rows.append(("sidecar", "PLIST", "AdjustmentTimestamp", read, sc["sidecar_id"]))
        else:
            rows.append(("sidecar", "XMP-xmp", "Rating", str(p.rating), sc["sidecar_id"]))
    out: list[EvidenceLine] = []
    for i, (origin, group, tag, value, sc_id) in enumerate(rows):
        binary = value is None
        out.append({"evidence_id": photo_id * 100 + i, "origin": origin, "tag_group": group,  # type: ignore[typeddict-item]
                    "tag_name": tag, "value": value, "binary_length": 11_532 if binary else None,
                    "binary_sha256": f"{photo_id:064x}" if binary else None, "sidecar_id": sc_id,
                    "file_id": f["file_id"] if f else None, "file_name": name, "session_id": sid, "read": read})
    return out


def list_metadata_evidence(ctx: RequestContext, photo_id: PhotoId, origin: EvidenceOrigin | None = None,
                           sidecar_id: int | None = None, text: str | None = None,
                           cursor: str | None = None, page_size: int | None = None) -> Page[EvidenceLine]:
    rows = _evidence(photo_id)
    if sidecar_id is not None and sidecar_id not in {s["sidecar_id"] for s in _sidecars(photo_id)}:
        raise not_found("sidecar", sidecar_id)
    t = (text or "").strip().lower()
    rows = [r for r in rows if (origin is None or r["origin"] == origin)
            and (sidecar_id is None or r["sidecar_id"] == sidecar_id)
            and (not t or t in r["tag_name"].lower() or t in (r["value"] or "").lower())]
    rows.sort(key=lambda r: ((r["tag_group"] or ""), r["tag_name"]))
    return _page(rows, cursor, page_size)


def list_sidecars(ctx: RequestContext, photo_id: PhotoId) -> list[SidecarInfo]:
    return _sidecars(photo_id)


def _clues(photo_id: int) -> list[EventClue]:
    p = fakes.get_photo(photo_id)
    f = _kept_file(photo_id)
    out: list[EventClue] = []
    words = " ".join(w for w in p.folder.rsplit("/", 1)[-1].split() if not w.isdigit())
    if words:
        out.append({"clue_type": "folder_word", "value": words, "origin": "folder", "photo_id": photo_id,
                    "file_id": f["file_id"] if f else None})
    for tag in sorted(p.tags):
        out.append({"clue_type": "keyword", "value": tag.split("|")[-1], "origin": "file", "photo_id": photo_id,
                    "file_id": f["file_id"] if f else None})
    return out


def list_event_clues(ctx: RequestContext, photo_id: PhotoId | None = None,
                     session_id: SessionId | None = None, clue_type: ClueType | None = None,
                     cursor: str | None = None, page_size: int | None = None) -> Page[EventClue]:
    if (photo_id is None) == (session_id is None):
        raise invalid("photo_id", "give exactly one of photo_id and session_id")
    if photo_id is not None:
        rows = _clues(photo_id)
    else:
        _get_session(session_id)  # type: ignore[arg-type]
        lib = fakes.library()
        rows = [c for f in _session_files(session_id) if f["is_kept"] and f["photo_id"] in lib.photos  # type: ignore[arg-type]
                for c in _clues(f["photo_id"])]
    rows = [c for c in rows if clue_type is None or c["clue_type"] == clue_type]
    return _page(rows, cursor, page_size)


def run_read_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    """The sample sessions are read already: nothing waits for step 2."""
    _get_session(session_id)
    return {"done": 0, "remaining": 0, "failed": []}


def run_read_siblings(ctx: RequestContext, photo_ids: list[PhotoId]) -> list[PhotoId]:
    """The sample library has no display copies beside its photos."""
    if not isinstance(photo_ids, list) or len(photo_ids) > 10_000 or any(
            not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise invalid("photo_ids", "a list of at most 10,000 photo IDs")
    return []
