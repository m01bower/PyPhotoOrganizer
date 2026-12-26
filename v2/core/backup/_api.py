"""The backup contract's real code: settings, status, choosing the folder, starting jobs (D-45).

What: builds the run's Env from the engine (the library database, this computer's journal beside
it, the real file operations) and answers the service functions. The jobs: backup_database (a
backup run), backup_check (the whole-backup check) and backup_restore.
Why: service.py stays the contract only.
"""
from __future__ import annotations

import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.backup import _check, _identity, _journal, _layout, _restore, _run, _scan
from core.backup._fs import FS, WINDOWS_READ_ONLY, WINDOWS_READ_ONLY_FIX, windows_read_only
from core.backup._safe import TargetError, Unsafe
from core.backup._target import Refused, Target
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.db.connection import utc_now
from core.shared import automount, runtime, storage
from core.shared.jobs import JobHandle
from core.shared.places import is_whole_disk, system_folder_reason

JOB_BACKUP, JOB_CHECK, JOB_RESTORE = "backup_database", "backup_check", "backup_restore"
JOB_TYPES = (JOB_BACKUP, JOB_CHECK, JOB_RESTORE)
FS_FACTORY: Any = FS
"""The file operations jobs use (tests put a faulty one here)."""
LOCK_TIMING: dict[str, float] = {}

_journals: dict[str, _journal.Journal] = {}
_journals_lock = threading.Lock()


def journal() -> _journal.Journal:
    path = str(Path(runtime.db().path).resolve())
    with _journals_lock:
        j = _journals.get(path)
        if j is None:
            for old in list(_journals.values()):           # one library open per engine: close others
                old.close()
            _journals.clear()
            j = _journals[path] = _journal.Journal(_journal.journal_dir(path))
        return j


def env(handle: JobHandle | None = None) -> _run.Env:
    j = journal()
    e = _run.Env(db=runtime.db(), journal=j, fs=FS_FACTORY(), machine_id=storage.machine_id(),
                 settings=j.settings(), lock_timing=dict(LOCK_TIMING))
    if handle is not None:
        e.should_stop = handle.should_stop
        e.progress = handle.progress
    return e


# -- settings -------------------------------------------------------------------------------

def get_settings(ctx: RequestContext) -> dict[str, Any]:
    return journal().settings()


def set_settings(ctx: RequestContext, changes: Any) -> dict[str, Any]:
    if not isinstance(changes, dict):
        raise invalid("changes", "must be an object")
    allowed = set(_journal.DEFAULTS) - {"folder"}
    out = dict(journal().get("settings", {}))
    for key, value in changes.items():
        if key not in allowed:
            raise invalid(key, "is not a backup setting")
        if key == "automatic":
            if not isinstance(value, bool):
                raise invalid(key, "must be true or false")
        elif key == "speed":
            if value not in ("background", "full"):
                raise invalid(key, "must be background or full")
        else:
            lo, hi = _journal.LIMITS[key]
            if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
                raise invalid(key, f"must be a whole number from {lo} to {hi}")
        out[key] = value
    journal().put("settings", out)
    return journal().settings()


# -- choosing the folder ---------------------------------------------------------------------

def _check_place(text: Any, field: str) -> Path:
    if not isinstance(text, str) or not text.strip() or not os.path.isabs(text.strip()):
        raise invalid(field, "choose a folder: the full path of a folder is needed")
    path = Path(os.path.normpath(text.strip()))
    if (why := system_folder_reason(str(path))) is not None:
        raise invalid(field, why)
    db_folder = Path(runtime.db().path).resolve().parent
    for row in runtime.db().query("SELECT r.kind, l.path FROM RootLocations l JOIN StorageRoots r ON r.id = l.root_id "
                                  "WHERE l.machine_id = ? AND r.kind IN ('archive', 'video', 'prior_revision', "
                                  "'delete_vault')", (storage.machine_id(),)):
        root = Path(row[1])
        if _inside(path, root):
            raise invalid(field, "that folder is inside the archive; choose a folder on the server or another disk")
    if _inside(path, _journal.journal_dir(runtime.db().path)) or path == db_folder:
        raise invalid(field, "that is the database's own folder; choose a folder on the server or another disk")
    return path


def _inside(path: Path, root: Path) -> bool:
    try:
        a, b = path.resolve(), root.resolve()
    except OSError:
        return False
    return a == b or b in a.parents


def set_folder(ctx: RequestContext, location: str) -> dict[str, Any]:
    path = _check_place(location, "location")
    fs = FS_FACTORY()
    if not path.is_dir():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "that folder cannot be found on this computer now; if it is a "
                           "server share, connect to it first", {"field": "location"})
    db = runtime.db()
    library_id = _identity.ensure_id(db)
    root = Target.find_root(fs, path)              # CC-078: the folder itself; an old backup inside it is kept
    if root == path and not fs.exists(path / "BACKUP.json") and is_whole_disk(path):
        raise invalid("location", "that is the whole disk; choose a folder on it, or make one in the folder "
                                  "picker, for the backup")
    tgt = Target(fs, root, journal())
    try:
        tgt.open(library_id, _identity.identity(db).name, storage.machine_id(), create=True)
        tgt.probe()
        tgt.check_cache()
    except Refused as r:
        raise ServiceError(ErrorCode.CONFLICT, r.words, {"reason": r.kind, **r.details}) from r
    except Unsafe as u:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, u.words, {"reason": "folder_unsafe"}) from u
    except TargetError as e:
        if e.kind == "read_only" and windows_read_only(path):
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"{WINDOWS_READ_ONLY} {WINDOWS_READ_ONLY_FIX}",
                               {"reason": e.kind, "field": "location"}) from e
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, e.words, {"reason": e.kind}) from e
    j = journal()
    settings = dict(j.get("settings", {}))
    if settings.get("folder") != str(path):
        settings["folder"] = str(path)
        j.put("settings", settings)
        j.put("folder_set_at", utc_now())
        j.put("refusal", None)
    j.put("target_id", tgt.target_id)
    j.put("warnings", tgt.warnings)
    j.put("write_back_cache", tgt.write_back)
    return get_status(ctx)


NO_FOLDER = "There is no backup folder yet. Choose where your backup goes under Settings › Backup"
"""The words when a backup has no folder yet (CC-077): the screens open "Where should your backup go?"."""


def _need_folder() -> str:
    folder = journal().settings().get("folder")
    if not folder:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, NO_FOLDER, {"reason": "no_backup_folder"})
    return str(folder)


# -- status ------------------------------------------------------------------------------------

SEVERITY = ["damaged_here", "damaged_in_backup", "test_restore_failed", "folder_unsafe", "folder_full",
            "folder_read_only", "write_failed", "missing_here", "disk_not_found", "unreadable", "changing",
            "check_overdue", "backup_old"]


def _when(iso: str | None) -> str:
    if not iso:
        return "never"
    try:
        t = datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).astimezone()
    except ValueError:
        return iso
    return f"{t.day} {t.strftime('%B %Y, %H:%M')}"


def _days(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        t = datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return max(0, (datetime.now(timezone.utc) - t).days)


def _running() -> tuple[int | None, str | None]:
    row = runtime.db().query_one(f"SELECT id, type FROM Jobs WHERE type IN ({','.join('?' * len(JOB_TYPES))}) "
                                 "AND state IN ('queued', 'running', 'cancelling') ORDER BY id DESC LIMIT 1", JOB_TYPES)
    if row is None:
        return None, None
    return int(row[0]), {JOB_BACKUP: "backup", JOB_CHECK: "check", JOB_RESTORE: "restore"}[row[1]]


def get_status(ctx: RequestContext) -> dict[str, Any]:
    j = journal()
    st = j.settings()
    folder = st.get("folder")
    job_id, job_kind = _running()
    target_id = j.get("target_id")
    pub = (j.get("published") or {}).get(target_id) if target_id else None
    last = j.last_run("backup")
    refusal = j.get("refusal")
    reachable = bool(folder) and automount.ensure(str(folder))     # opens a labelled drive first (CC-102)
    full = j.get(f"full_check:{target_id}") if target_id else None
    days = _days(pub["made"]) if pub else None
    since_chosen = _days(j.get("folder_set_at"))
    asked = bool(j.get("folder_asked")) or bool(folder)
    limit = int(st["remind_after_days"])
    remind = (not folder and asked) or (bool(folder) and ((days is not None and days >= limit)
                                                          or (pub is None and since_chosen is not None
                                                              and since_chosen >= limit)))
    full_due = bool(pub) and (full is None or (_days(full) or 0) >= int(st["full_check_days"]))
    rows = sorted(j.problems(), key=lambda r: (SEVERITY.index(r["kind"]) if r["kind"] in SEVERITY else 99, r["since"]))
    problems = [{"kind": r["kind"], "words": r["words"], "what_to_do": r["what_to_do"], "root_id": r["root_id"],
                 "relative_path": r["rel"], "can_restore_file": bool(r["can_restore"]), "since": r["since"]}
                for r in rows]
    if remind and pub:
        problems.append({"kind": "backup_old", "words": f"The last good backup is {days} days old.",
                         "what_to_do": "Connect to the home network (or the VPN) so the backup can run, or click "
                                       "Back up now.", "root_id": None, "relative_path": None,
                         "can_restore_file": False, "since": pub["made"]})
    line = (j.get("lines") or {}).get(target_id, _layout.MAIN_LINE) if target_id else _layout.MAIN_LINE
    last_line = f"Last backup: {_when(pub['made'])}" if pub else "No backup yet"
    serious = [p for p in problems if p["kind"] not in ("changing",)]
    if not folder:
        state, words = "not_set_up", ("Your photos are not backed up yet. Choose where the backup goes under "
                                      "Settings › Backup.")
    elif job_id is not None:
        state = "running"
        words = {"backup": "Backing up now…" if pub else "The first backup is running…",
                 "check": "Checking the whole backup…", "restore": "Restoring…"}[job_kind or "backup"]
    elif refusal:
        state, words = "refused", refusal["words"]
    elif not reachable:
        drive = automount.drive_words(folder)
        state, words = "unreachable", (f"{drive} {last_line}." if drive else f"The backup folder cannot be reached now. {last_line}.")
    elif pub is None:
        state, words = "never_run", "No backup yet: the first backup runs in the background and can be interrupted."
    elif serious:
        state, words = "problem", f"{last_line} · {len(serious)} {'problem' if len(serious) == 1 else 'problems'}"
    else:
        cached = j.get("write_back_cache")
        # On a share that keeps writes in a cache here, a read-back proves this computer's copy only:
        # never "everything checked" there.
        state, words = "ok", (f"{last_line} · checked on this computer; the share sends it to the server "
                              "later" if cached else f"{last_line} · everything checked")
    return {"state": state, "folder": folder, "reachable": reachable, "words": words,
            "last_good": pub["made"] if pub else None, "last_good_snapshot": pub["snapshot_id"] if pub else None,
            "last_attempt": last["finished"] if last else None,
            "last_outcome": last["outcome"] if last else None,
            "files": int(pub["files"]) if pub else 0, "bytes": int(pub["bytes"]) if pub else 0,
            "first_backup_done": pub is not None, "running_job_id": job_id, "running_kind": job_kind,
            "last_full_check": full, "full_check_due": full_due, "line": line, "days_since_good": days,
            "remind": remind, "problems": problems[:50], "problem_count": len(problems),
            "refusal": refusal if refusal else None, "warnings": list(j.get("warnings") or []),
            "folder_asked": asked}


# -- preview -----------------------------------------------------------------------------------

def preview(ctx: RequestContext) -> dict[str, Any]:
    folder = _need_folder()
    j = journal()
    db = runtime.db()
    import sqlite3
    live = sqlite3.connect(db.path, timeout=60)
    try:
        s = _scan.scan(FS_FACTORY(), live, storage.machine_id(), _scan.excluded_paths(Path(db.path), j.folder))
    finally:
        live.close()
    checked = j.checked_objects(j.get("target_id") or "")
    cache = j.local_hashes()
    total = copy = files_copy = 0
    seen: set[str] = set()
    for key, loc in s.files.items():
        total += loc.size
        rec = s.records.get(key)
        sha = rec[0] if rec else (cache[key][3] if key in cache and (*cache[key][:3], cache[key][4]) == (
            loc.size, loc.mtime_ns, loc.ino, loc.ctime_ns)
                                  else None)
        if sha is not None and (sha in checked or sha in seen):
            continue
        if sha:
            seen.add(sha)
        copy += loc.size
        files_copy += 1
    free = None
    try:
        free = FS_FACTORY().disk_free(Path(folder)) if os.path.isdir(folder) else None
    except OSError:
        free = None
    st = j.settings()
    speed = float(j.get("probe_speed") or 0) or None
    if speed and st["speed"] == "background":
        speed = min(speed, _run.BACKGROUND_RATE)
    seconds = int(copy / speed) if speed else None
    fits = free is None or free - copy > 64 * 1024 * 1024
    if not files_copy:
        words = "Nothing new to copy."
    else:
        words = f"About {_run._size(copy)} to copy ({files_copy:,} files)"
        if seconds is not None:
            words += f", about {_duration(seconds)} at {'background' if st['speed'] == 'background' else 'full'} speed"
        words += "."
        if not fits and free is not None:
            words += f" The backup folder has only {_run._size(free)} free."
    return {"files_total": len(s.files), "bytes_total": total, "files_to_copy": files_copy, "bytes_to_copy": copy,
            "seconds": seconds, "free_bytes": free, "fits": fits, "words": words}


def _duration(seconds: int) -> str:
    if seconds < 90:
        return "a minute"
    if seconds < 5400:
        return f"{round(seconds / 60)} minutes"
    if seconds < 2 * 86400:
        return f"{round(seconds / 3600)} hours"
    return f"{round(seconds / 86400)} days"


# -- jobs -----------------------------------------------------------------------------------------

def _no_other_job() -> None:
    job_id, kind = _running()
    if job_id is not None:
        raise ServiceError(ErrorCode.CONFLICT, f"a backup {kind} is already running", {"job_id": job_id})


def start_backup(ctx: RequestContext) -> int:
    _need_folder()
    _no_other_job()
    return runtime.jobs().submit(ctx, JOB_BACKUP, {})


def start_check(ctx: RequestContext) -> int:
    _need_folder()
    _no_other_job()
    return runtime.jobs().submit(ctx, JOB_CHECK, {})


def job_backup(handle: JobHandle) -> dict[str, Any]:
    return _run.run(env(handle))


def job_check(handle: JobHandle) -> dict[str, Any]:
    return _check.run(env(handle))


def _target_root() -> Path:
    folder = Path(_need_folder())
    fs = FS_FACTORY()
    if not automount.ensure(str(folder)):
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the backup folder cannot be reached now", {"reason": "unreachable"})
    return Target.find_root(fs, folder)


def list_snapshots(ctx: RequestContext, cursor: str | None, page_size: int | None) -> dict[str, Any]:
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    root = _target_root()
    fs = FS_FACTORY()
    items = []
    for line in _layout.list_lines(fs, root):
        pointer = _layout.read_pointer(fs, root, line) or {}
        for s in _layout.list_snapshots(fs, root, line):
            c = s.checked
            items.append({"snapshot_id": s.snapshot_id, "line": line, "generation": s.generation,
                          "made": str(c.get("made", "")), "files": int(c.get("files", 0)),
                          "bytes": int(c.get("bytes", 0)), "checked": True, "full_check": s.full_check,
                          "latest": pointer.get("snapshot_id") == s.snapshot_id,
                          "not_stored": int(c.get("not_stored", 0))})
    items.sort(key=lambda x: (x["made"], x["generation"]), reverse=True)
    chunk = items[start:start + size]
    return {"items": chunk, "next_cursor": encode_cursor({"i": start + size}) if start + size < len(items) else "",
            "total": len(items)}


def start_restore(ctx: RequestContext, snapshot_id: Any, location: str) -> int:
    if not isinstance(snapshot_id, str) or not _layout.parse_id(snapshot_id):
        raise invalid("snapshot_id", "not a snapshot")
    dest = _check_place(location, "location")
    root = _target_root()
    if _inside(dest, root) or _inside(root, dest):
        raise invalid("location", "restore into a folder outside the backup folder")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise invalid("location", "choose an empty folder: a restore never writes over anything")
    _restore.find_snapshot(FS_FACTORY(), root, snapshot_id)
    _no_other_job()
    return runtime.jobs().submit(ctx, JOB_RESTORE, {"snapshot_id": snapshot_id, "location": str(dest)})


def job_restore(handle: JobHandle) -> dict[str, Any]:
    dest = Path(handle.params["location"])
    if dest.exists() and any(dest.iterdir()):
        raise ServiceError(ErrorCode.CONFLICT, "the restore folder is no longer empty; restore again into a new folder")
    dest.mkdir(parents=True, exist_ok=True)
    out = _restore.restore(FS_FACTORY(), _target_root(), handle.params["snapshot_id"], dest, storage.machine_id(),
                           lambda d, t, m: handle.progress(d, t, m), handle.should_stop)
    return {**out, "changed": out["files_restored"], "failed": [
        {"id": 0, "code": "EXTERNAL_FAILED", "reason": f"{f['path']}: {f['reason']}"} for f in out.get("failed", [])]}


def restore_file(ctx: RequestContext, root_id: Any, relative_path: Any) -> dict[str, Any]:
    if isinstance(root_id, bool) or not isinstance(root_id, int):
        raise invalid("root_id", "must be a storage root ID")
    rel = storage.check_relative_path(relative_path)
    db = runtime.db()
    row = db.query_one("SELECT file_hash FROM UniquePhotos WHERE root_id = ? AND relative_path = ?", (root_id, rel)) \
        or db.query_one("SELECT file_hash FROM DeletedFiles WHERE vault_root_id = ? AND relative_vault_path = ? "
                        "AND purged_timestamp IS NULL", (root_id, rel))
    if row is None:
        raise ServiceError(ErrorCode.NOT_FOUND, "the library has no record of that file", {"kind": "file"})
    local = storage.resolve(db, root_id, rel)
    try:
        damaged = _restore.restore_file(FS_FACTORY(), _target_root(), local, str(row[0]))
    except OSError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the disk failed: {exc.strerror or exc}") from exc
    e = env()
    _run.cleared(e, (root_id, rel))
    journal().clear_problem(f"missing_here:{root_id}:{rel}")
    folder = rel.rpartition("/")[0]
    return {"root_id": root_id, "relative_path": rel,
            "damaged_copy": (f"{folder}/{damaged}" if folder else damaged) if damaged else None}


def create_line(ctx: RequestContext) -> dict[str, Any]:
    _need_folder()
    j = journal()
    refusal = j.get("refusal")
    if not refusal or not refusal.get("can_start_new_line"):
        raise ServiceError(ErrorCode.CONFLICT, "there is no refusal that a separate line answers")
    target_id = j.get("target_id")
    lines = j.get("lines") or {}
    lines[target_id] = f"line-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6]}"
    j.put("lines", lines)
    j.put("refusal", None)
    return get_status(ctx)
