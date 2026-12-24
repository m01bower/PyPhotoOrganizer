"""C5 stand-in: photos waiting for approval and file names, in memory.

Sample data: import 2024-07-01_090000 has six photos waiting (photo IDs
9101-9106: four dated, one month-only, one with no date), and import
2024-07-08_180000 has two. They are kept here until approved (then they join
the shared sample library's archive) or rejected (then they move to its vault
with the red X). Renames change the sample library's file names. Revisions
(CC-004) give a photo a made-up new hash; folder moves are kept here by photo.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from core.archive.service import (ArchiveMove, BackToWaiting, FilenameTemplate, NamePreview, PhotoFile, PhotoFiles, RenamePreview,
                                  RevisionReason, WaitingImport, WaitingPhoto)
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, JobId, Page, PersonId, PhotoId, RootId, SessionId
from core.shared import fakes, runtime
from core.contracts.shapes import StepProgress  # CC-001

PLACEHOLDERS = ["year", "month", "day", "hour", "minute", "second", "original_name"]
DEFAULT_TEMPLATE = "{year}-{month}-{day}-{hour}{minute}{second}"
MAX_IDS = 10_000
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

_waiting = fakes.waiting     # photo_id -> {"photo": FakePhoto, "session_id", "reason", "similar"}; shared (CC-088)
_sessions: dict[str, dict[str, Any]] = {}
_state: dict[str, Any] = {}


def _reset() -> None:
    _waiting.clear()
    fakes.rejected.clear()
    _sessions.clear()
    _state.clear()
    _state["template"] = DEFAULT_TEMPLATE
    _state["folders"] = {}                   # photo_id -> archive folder after run_move_archive_files
    _sessions["2024-07-01_090000"] = {"started": "2024-07-01T09:00:00Z", "source_name": "Canon SD card"}
    _sessions["2024-07-08_180000"] = {"started": "2024-07-08T18:00:00Z", "source_name": "iPhone"}
    samples = [
        (9101, "2024-07-01_090000", "IMG_5001.JPG", "2024-06-29T14:02:11", "time", None, True),
        (9102, "2024-07-01_090000", "IMG_5002.JPG", "2024-06-29T14:02:12", "time", None, True),
        (9103, "2024-07-01_090000", "IMG_5010.JPG", "2024-06-30T09:15:00", "time", None, False),
        (9104, "2024-07-01_090000", "IMG_5011.JPG", "2024-06-30T09:16:30", "time", "dates disagree", False),
        (9105, "2024-07-01_090000", "scan_old.jpg", "1998-05", "month", "partial date", False),
        (9106, "2024-07-01_090000", "unknown.jpg", None, None, "no date", False),
        (9201, "2024-07-08_180000", "IMG_0001.HEIC", "2024-07-07T19:00:00", "time", None, False),
        (9202, "2024-07-08_180000", "IMG_0002.HEIC", "2024-07-07T19:05:00", "time", None, False),
    ]
    for pid, session, name, taken, precision, reason, similar in samples:
        photo = fakes.FakePhoto(photo_id=pid, file_name=name, taken=taken, precision=precision, place=None,
                                latlon=None, camera="Canon EOS 80D", folder="G:/DCIM/100CANON", stage="queued",
                                file_hash=f"{pid:064x}", date_level=None if taken is None else (1 if not reason else 3),
                                review_status="Pending" if reason else None)
        _waiting[pid] = {"photo": photo, "session_id": session, "reason": reason, "similar": similar}


_reset()
fakes.on_reset(_reset)


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def _check_ids(photo_ids: list[PhotoId]) -> None:
    if not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")


def _check_template(template: str) -> str:
    if not isinstance(template, str) or not template.strip():
        raise invalid("template", "a template is needed")
    t = template.strip()
    depth = 0
    for ch in t:
        depth += {"{": 1, "}": -1}.get(ch, 0)
        if depth not in (0, 1):
            raise invalid("template", "braces do not match")
    if depth:
        raise invalid("template", "braces do not match")
    names = re.findall(r"\{([^{}]*)\}", t)
    if not names:
        raise invalid("template", "use at least one placeholder, such as {year}")
    for n in names:
        if n not in PLACEHOLDERS:
            raise invalid("template", f"unknown placeholder {{{n}}}")
    if _BAD.search(re.sub(r"\{[^{}]*\}", "", t)):
        raise invalid("template", 'a file name cannot hold < > : " / \\ | ? *')
    return t


def _parts(p: fakes.FakePhoto) -> dict[str, str]:
    taken = p.taken or ""
    date, _, time = taken.partition("T")
    ymd = (date.split("-") + ["00", "00", "00"])[:3] if date else ["0000", "00", "00"]
    hms = (time.split(":") + ["00", "00", "00"])[:3] if time else ["00", "00", "00"]
    stem = p.file_name.rsplit(".", 1)[0]
    return {"year": ymd[0], "month": ymd[1], "day": ymd[2], "hour": hms[0], "minute": hms[1], "second": hms[2][:2],
            "original_name": stem}


def _name(p: fakes.FakePhoto, template: str, used: set[str]) -> str:
    parts = _parts(p)
    stem = re.sub(r"\{([^{}]*)\}", lambda m: parts[m.group(1)], template)
    ext = p.file_name.rsplit(".", 1)[1].lower() if "." in p.file_name else ""
    name, n = f"{stem}.{ext}" if ext else stem, 0
    while name.lower() in used:
        n += 1
        name = f"{stem}-{n}.{ext}" if ext else f"{stem}-{n}"
    used.add(name.lower())
    return name


def _folder(p: fakes.FakePhoto) -> str:
    parts = _parts(p)
    return f"{parts['year']}/{parts['month']}/{parts['day']}"


def list_waiting_imports(ctx: RequestContext, cursor: str | None = None,
                         page_size: int | None = None) -> Page[WaitingImport]:
    rows = []
    for sid, s in sorted(_sessions.items(), key=lambda kv: kv[1]["started"]):
        n = sum(1 for w in _waiting.values() if w["session_id"] == sid)
        if n:
            rows.append({"session_id": sid, "started": s["started"], "source_name": s["source_name"], "waiting": n})
    return _page(rows, cursor, page_size)


def list_waiting_photos(ctx: RequestContext, session_id: SessionId, cursor: str | None = None,
                        page_size: int | None = None) -> Page[WaitingPhoto]:
    if session_id not in _sessions:
        raise not_found("import", session_id)
    used: set[str] = set()
    rows = []
    for pid, w in sorted(_waiting.items(), key=lambda kv: (_folder(kv[1]["photo"]), kv[0])):
        if w["session_id"] != session_id:
            continue
        p = w["photo"]
        rows.append({"photo": fakes.summary(p), "date_folder": _folder(p),
                     "new_file_name": _name(p, _state["template"], used), "reason": w["reason"],
                     "has_similar": w["similar"], "staged_in": f"_Import/{session_id}", "album": None})
    return _page(rows, cursor, page_size)


def _decide(handle):  # type: ignore[no-untyped-def]
    approve = handle.params["approve"]
    changed, failed = 0, []
    with fakes.lock():
        lib = fakes.library()
        used = {p.file_name.lower() for p in lib.photos.values()}
        for pid in handle.params["photo_ids"]:
            w = _waiting.pop(pid, None)
            if w is None:
                known = pid in lib.photos or pid in lib.vault
                failed.append({"id": pid, "code": str(ErrorCode.CONFLICT if known else ErrorCode.NOT_FOUND),
                               "reason": "the photo is no longer waiting" if known else "photo not found"})
                continue
            p = w["photo"]
            if approve:
                p.file_name = _name(p, _state["template"], used)
                p.stage = "archived"
                lib.photos[pid] = p
            else:
                fakes.rejected[pid] = {**w, "red_x": p.red_x}
                p.stage, p.red_x = "in_vault", True
                lib.vault[pid] = p
            changed += 1
    handle.progress(changed, len(handle.params["photo_ids"]))
    return {"changed": changed, "failed": failed}


def _submit(ctx: RequestContext, job_type: str, photo_ids: list[PhotoId], approve: bool) -> JobId:
    _check_ids(photo_ids)
    runtime.jobs().register(job_type, _decide)
    return runtime.jobs().submit(ctx, job_type, {"photo_ids": list(dict.fromkeys(photo_ids)), "approve": approve})


def approve_waiting_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> JobId:
    return _submit(ctx, "approve_staged", photo_ids, True)


def reject_waiting_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> JobId:
    return _submit(ctx, "reject_staged", photo_ids, False)


def get_filename_template(ctx: RequestContext) -> FilenameTemplate:
    return {"template": _state["template"], "placeholders": list(PLACEHOLDERS)}


def set_filename_template(ctx: RequestContext, template: str) -> FilenameTemplate:
    _state["template"] = _check_template(template)
    return get_filename_template(ctx)


def preview_filename_template(ctx: RequestContext, template: str,
                              photo_ids: list[PhotoId] | None = None) -> list[NamePreview]:
    t = _check_template(template)
    lib = fakes.library()
    if photo_ids is not None and len(photo_ids) > 20:
        raise invalid("photo_ids", "at most 20 photos")
    ids = [i for i in photo_ids if i in lib.photos] if photo_ids is not None else sorted(lib.photos)[::3][:20]
    used: set[str] = set()
    return [{"photo_id": i, "old_name": lib.photos[i].file_name, "new_name": _name(lib.photos[i], t, used)}
            for i in ids]


def _renames() -> list[tuple[int, str, str]]:
    used: set[str] = set()
    out = []
    for pid, p in sorted(fakes.library().photos.items()):
        new = _name(p, _state["template"], used)
        if new != p.file_name:
            out.append((pid, p.file_name, new))
    return out


def preview_rename_archive_files(ctx: RequestContext) -> RenamePreview:
    with fakes.lock():
        todo = _renames()
        total = len(fakes.library().photos)
    return {"files_to_rename": len(todo), "files_unchanged": total - len(todo),
            "sample": [{"photo_id": pid, "old_name": old, "new_name": new} for pid, old, new in todo[:20]]}


def _rename(handle):  # type: ignore[no-untyped-def]
    with fakes.lock():
        todo = _renames()
        lib = fakes.library()
        for i, (pid, _old, new) in enumerate(todo, 1):
            lib.photos[pid].file_name = new
            if i % 100 == 0:
                handle.progress(i, len(todo))
    handle.progress(len(todo), len(todo))
    return {"changed": len(todo), "failed": []}


def start_rename_archive_files(ctx: RequestContext) -> JobId:
    active = [j for j in runtime.jobs().list_jobs(ctx, job_type="rename_archive_files")["items"]
              if j["state"] in ("queued", "running", "paused", "cancelling")]
    if active:
        raise ServiceError(ErrorCode.CONFLICT, "Rename archive files is already running",
                           {"job_id": active[0]["job_id"]})
    runtime.jobs().register("rename_archive_files", _rename, resumable=True)
    return runtime.jobs().submit(ctx, "rename_archive_files", {})


# --- Engine-only functions (CC-001): stand-ins do nothing and report nothing left. ---


def run_file_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    return {"done": 0, "remaining": 0, "failed": []}  # type: ignore[return-value]


def run_finish_step(ctx: RequestContext, session_id: SessionId) -> StepProgress:
    return {"done": 0, "remaining": 0, "failed": []}  # type: ignore[return-value]


def run_reread_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    return {"done": 0, "remaining": 0, "failed": []}  # type: ignore[return-value]


def run_back_to_waiting(ctx: RequestContext, photo_id: PhotoId) -> BackToWaiting:
    return fakes.back_to_waiting(photo_id)  # type: ignore[return-value]


def run_refile_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    return {"changed": 0, "failed": []}  # type: ignore[return-value]


def _fail(pid: Any, code: ErrorCode, reason: str) -> Failure:
    return {"id": pid, "code": str(code), "reason": reason}


def set_photo_owner(ctx: RequestContext, photo_ids: list[PhotoId], person_id: PersonId) -> BatchResult:
    _check_ids(photo_ids)
    changed, failed = 0, []
    with fakes.lock():
        fakes.get_person(person_id)
        for pid in dict.fromkeys(photo_ids):
            p = fakes.library().photos.get(pid) or (_waiting[pid]["photo"] if pid in _waiting else None)
            if p is None:
                failed.append(_fail(pid, ErrorCode.NOT_FOUND, "photo not found"))
            elif p.owner_id != person_id:
                p.owner_id = person_id
                changed += 1
    return {"changed": changed, "failed": failed}


def _relative(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or value.startswith(("/", "\\")) \
            or re.match(r"^[A-Za-z]:", value) or ".." in re.split(r"[/\\]", value):
        raise invalid(field, "must be a relative path without '..'")
    return value


def run_replace_waiting_file(ctx: RequestContext, photo_id: PhotoId, copy_id: int) -> None:
    """Stand-in (CC-094): the sample library keeps no staged files; a photo that is not waiting is a CONFLICT."""
    with fakes.lock():
        fakes.get_photo(photo_id)
        if photo_id not in _waiting:
            raise ServiceError(ErrorCode.CONFLICT, "the photo is no longer waiting for approval", {"id": photo_id})


def run_add_revision(ctx: RequestContext, photo_id: PhotoId, root_id: RootId, relative_path: str,
                     reason: RevisionReason) -> str:
    _relative(relative_path, "relative_path")
    if reason not in ("check_in", "apply_rotations", "replace_copy", "metadata_upgrade", "edited_version"):
        raise invalid("reason", "must be check_in, apply_rotations, replace_copy, metadata_upgrade or edited_version")
    with fakes.lock():
        if photo_id in _waiting:
            raise ServiceError(ErrorCode.CONFLICT, "the photo is waiting for approval")
        if photo_id in fakes.library().vault:
            raise ServiceError(ErrorCode.CONFLICT, "the photo is in the delete vault")
        p = fakes.get_photo(photo_id)
        new = hashlib.sha256(f"{photo_id}:{root_id}:{relative_path}".encode()).hexdigest()
        if new != p.file_hash:
            p.file_hash = new
            p.thumbnail_version += 1
        return p.file_hash


def run_move_archive_files(ctx: RequestContext, moves: list[ArchiveMove]) -> BatchResult:
    if not moves:
        raise invalid("moves", "at least one move is needed")
    changed, failed = 0, []
    with fakes.lock():
        for m in moves:
            pid = m.get("photo_id")
            p = fakes.library().photos.get(pid)  # type: ignore[arg-type]
            if p is None:
                failed.append(_fail(pid, ErrorCode.NOT_FOUND, "photo not found"))
                continue
            try:
                folder = _relative(m.get("folder"), "folder").strip("/")
            except ServiceError as e:
                failed.append(_fail(pid, e.code, e.message))
                continue
            if _state["folders"].get(pid, _folder(p)) == folder:
                continue
            if any(f == folder and fakes.library().photos[o].file_name == p.file_name
                   for o, f in _state["folders"].items() if o != pid):
                failed.append(_fail(pid, ErrorCode.CONFLICT, "another file already has that name there"))
                continue
            _state["folders"][pid] = folder
            changed += 1
    return {"changed": changed, "failed": failed}


# -- a photo's files (CC-056): made-up places; the copies are there, the originals are not -----------------
_DISKS = {"archive": ("/media/Archive disk A", "Archive disk A"), "vault": ("/media/Archive disk A/Delete vault",
                                                                            "Delete vault"),
          "waiting": ("/media/Archive disk A", "Archive disk A")}


def get_photo_files(ctx: RequestContext, photo_id: PhotoId) -> PhotoFiles:
    import core.vault.service as vault               # here: the vault's records (deleted_id, purged)
    if not isinstance(photo_id, int) or isinstance(photo_id, bool):
        raise not_found("photo", photo_id)
    lib = fakes.library()
    if photo_id in _waiting:
        p, place, rel = _waiting[photo_id]["photo"], "waiting", f"_Import/{_waiting[photo_id]['session_id']}"
    elif photo_id in lib.photos:
        p, place = lib.photos[photo_id], "archive"
        rel = _state["folders"].get(photo_id, _folder(p))
    elif photo_id in lib.vault:
        rec = next((r for r in vault.list_deleted_photos(ctx, page_size=500)["items"]
                    if r["photo"]["photo_id"] == photo_id), {})
        if rec.get("purged"):
            raise ServiceError(ErrorCode.NOT_FOUND, f"photo {photo_id} was erased from the delete vault",
                               {"kind": "photo", "id": photo_id})
        p, place, rel = lib.vault[photo_id], "vault", ""
        p = fakes.FakePhoto(**{**p.__dict__, "file_name": f"{rec.get('deleted_id', 0):04d}_{p.file_name}"})
    else:
        raise not_found("photo", photo_id)
    root, disk = _DISKS[place]
    folder = f"{root}/{rel}" if rel else root
    copy: PhotoFile = {"path": f"{folder}/{p.file_name}", "folder": folder, "exists": True, "root": root,
                       "disk_name": disk}
    original: PhotoFile = {"path": f"{p.folder}/{p.file_name}", "folder": p.folder,
                           "exists": False, "root": None, "disk_name": None}
    return {"photo_id": photo_id, "original": original, "copy": copy, "copy_place": place}  # type: ignore[typeddict-item]
