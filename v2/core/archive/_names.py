"""The archive file name template, Rename archive files, and refiling after a date fix
(Spec 3: Date-based file names, Rename archive files; D-20).

What: read, change and preview the template; preview and run the rename
utility as a pausable job; move archived photos whose date changed.
Why: with Date-based file names on, name, folder and approved date always
agree; the utility brings older files to the current template on demand.
Outcome: each rename updates the relative path, adds a FileRenameHistory row
and is recorded through the audit route; hashes and photo IDs never change.

Rules:
- Names in one folder are worked out together, oldest photo first, so the -1,
  -2 suffixes are stable: running the utility twice changes nothing the second time.
- A folder is renamed in two passes (to temporary names, then to the final
  ones), so files swapping names never overwrite each other.
- Only current revisions in the date folders are renamed: not files waiting in
  _Import, not photos in the delete vault, never album copies or source files.
"""
from __future__ import annotations

import os
import uuid
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from core.archive import _naming, _store
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.shapes import BatchResult, Failure, JobId, PhotoId
from core.db.connection import utc_now
from core.shared import audit_route, photo_files, runtime, storage
from core.shared.jobs import ACTIVE_STATES, JobHandle

if TYPE_CHECKING:
    from core.archive.service import FilenameTemplate, NamePreview, RenamePreview

RENAME_JOB = "rename_archive_files"
_PRECISION_LEN = {"year": 4, "month": 7, "day": 10}

# Current revisions in the archive folders, outside the staging area and the vault.
_CURRENT = ("SELECT u.file_hash, u.photo_id, u.file_name, u.root_id, u.relative_path, u.create_datetime, "
            "u.date_precision FROM UniquePhotos u WHERE u.relative_path IS NOT NULL AND u.root_id IS NOT NULL "
            "AND substr(u.relative_path, 1, 8) != '_Import/' "
            "AND NOT EXISTS (SELECT 1 FROM UniquePhotos v WHERE v.revised_photo = u.file_hash) "
            "AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.file_hash = u.file_hash "
            "AND COALESCE(d.is_restored, 0) = 0)")


def photo_date(row: Any) -> str | None:
    """The approved date of an archived photo as ISO text at its precision."""
    raw = (row["create_datetime"] or "").strip()
    if not raw:
        return None
    date, _, time = raw.replace(" ", "T").partition("T")
    value = date.replace(":", "-") + (f"T{time}" if time else "")
    n = _PRECISION_LEN.get(row["date_precision"] or "")
    return value[:n] if n else value


def _template_of() -> str:
    row = runtime.db().query_one("SELECT filename_template FROM DatabaseMetadata WHERE id = 1")
    return (row[0] if row else None) or _naming.DEFAULT_TEMPLATE


def get_template() -> FilenameTemplate:
    return {"template": _template_of(), "placeholders": list(_naming.PLACEHOLDERS)}


def set_template(ctx: RequestContext, template: str) -> FilenameTemplate:
    new = _naming.check_template(template)

    def change(conn: Any) -> None:
        old = conn.execute("SELECT filename_template FROM DatabaseMetadata WHERE id = 1").fetchone()[0]
        if old != new:
            conn.execute("UPDATE DatabaseMetadata SET filename_template = ? WHERE id = 1", (new,))
            audit_route.record_change(ctx, conn, "setting", "archive", "filename_template", old, new)
    runtime.db().write(change)
    return get_template()


def preview_template(template: str, photo_ids: list[PhotoId] | None) -> list[NamePreview]:
    t = _naming.check_template(template)
    if photo_ids is not None and len(photo_ids) > 20:
        raise invalid("photo_ids", "at most 20 photos")
    rows = {r["photo_id"]: r for r in runtime.db().query(_CURRENT + " ORDER BY u.photo_id")}
    ids = [i for i in dict.fromkeys(photo_ids) if i in rows] if photo_ids is not None else \
        sorted(rows)[::max(1, len(rows) // 20)][:20]
    used: set[str] = set()
    out: list[NamePreview] = []
    for pid in ids:
        r = rows[pid]
        stem, ext = _naming.archive_name(t, photo_date(r), r["file_name"])
        name = _naming.free_name(stem, ext, used)
        used.add(name.lower())
        out.append({"photo_id": pid, "old_name": r["relative_path"].rpartition("/")[2], "new_name": name})
    return out


# -- Rename archive files ------------------------------------------------------------


def _plan() -> dict[tuple[int, str], list[tuple[Any, str]]]:
    """Per (root, folder): every archived file with the name the current template gives it."""
    template = _template_of()
    folders: dict[tuple[int, str], list[Any]] = defaultdict(list)
    for r in runtime.db().query(_CURRENT):
        folders[(r["root_id"], r["relative_path"].rpartition("/")[0])].append(r)
    plan: dict[tuple[int, str], list[tuple[Any, str]]] = {}
    for key, rows in folders.items():
        rows.sort(key=lambda r: (photo_date(r) or "", r["photo_id"]))
        used: set[str] = set()
        out = []
        for r in rows:
            stem, ext = _naming.archive_name(template, photo_date(r), r["file_name"])
            name = _naming.free_name(stem, ext, used)
            used.add(name.lower())
            out.append((r, name))
        plan[key] = out
    return plan


def _changes(plan: dict[tuple[int, str], list[tuple[Any, str]]]) -> dict[tuple[int, str], list[tuple[Any, str]]]:
    return {k: c for k, v in plan.items() if (c := [(r, n) for r, n in v if r["relative_path"].rpartition("/")[2] != n])}


def preview_rename() -> RenamePreview:
    plan = _plan()
    todo = [x for v in _changes(plan).values() for x in v]
    total = sum(len(v) for v in plan.values())
    return {"files_to_rename": len(todo), "files_unchanged": total - len(todo),
            "sample": [{"photo_id": r["photo_id"], "old_name": r["relative_path"].rpartition("/")[2], "new_name": n}
                       for r, n in todo[:20]]}


def _record_rename(ctx: RequestContext, conn: Any, row: Any, new_rel: str) -> None:
    old_rel = row["relative_path"]
    conn.execute("UPDATE UniquePhotos SET relative_path = ? WHERE file_hash = ?", (new_rel, row["file_hash"]))
    conn.execute("UPDATE UnreliableDates SET relative_archive_path = ? WHERE file_hash = ?", (new_rel, row["file_hash"]))
    old_name, new_name = old_rel.rpartition("/")[2], new_rel.rpartition("/")[2]
    if old_name != new_name:
        conn.execute("INSERT INTO FileRenameHistory (file_hash, original_filename, renamed_filename, rename_timestamp) "
                     "VALUES (?,?,?,?)", (row["file_hash"], old_name, new_name, utc_now()))
    audit_route.record_change(ctx, conn, "photo", row["photo_id"], "relative_path", old_rel, new_rel)


def _rename_folder(ctx: RequestContext, root_id: int, folder: str,
                   changes: list[tuple[Any, str]]) -> tuple[int, list[Failure]]:
    """Rename the files of one folder in two passes. Returns (renamed, failed)."""
    db = runtime.db()
    # the rows as they are now (the caller holds these photos' file locks): a file written since the plan
    # is a new revision with the same place, and that revision is the one renamed; a file moved since
    # the plan is left for the next run
    fresh = []
    for row, name in changes:
        now = db.query_one(_CURRENT + " AND u.photo_id = ?", (row["photo_id"],))
        if now is not None and now["root_id"] == root_id and now["relative_path"] == row["relative_path"]:
            fresh.append((now, name))
    changes = fresh
    failed: list[Failure] = []
    moved: list[tuple[Any, str, Any]] = []                  # (row, final name, temporary path)
    on_disk = {n.lower() for n in os.listdir(storage.resolve(db, root_id, folder))} \
        if storage.resolve(db, root_id, folder).is_dir() else set()
    leaving = {r["relative_path"].rpartition("/")[2].lower() for r, _ in changes}
    for row, name in changes:
        src = storage.resolve(db, root_id, row["relative_path"])
        try:
            if name.lower() in on_disk - leaving:
                raise ServiceError(ErrorCode.CONFLICT, f"a file the archive does not know holds the name {name}")
            tmp = src.with_name(f".rename-{uuid.uuid4().hex}")
            os.rename(src, tmp)
            moved.append((row, name, tmp))
        except (ServiceError, OSError) as exc:
            failed.append(_failure(row["photo_id"], exc))
    renamed = 0
    for row, name, tmp in moved:
        new_rel = storage.join_relative(folder, name)
        target = storage.resolve(db, root_id, new_rel)
        try:
            if target.exists():
                raise ServiceError(ErrorCode.CONFLICT, f"{name} is already taken")
            os.rename(tmp, target)
        except (ServiceError, OSError) as exc:
            os.rename(tmp, storage.resolve(db, root_id, row["relative_path"]))
            failed.append(_failure(row["photo_id"], exc))
            continue
        try:
            db.write(lambda c, row=row, new_rel=new_rel: _record_rename(ctx, c, row, new_rel))
            renamed += 1
        except BaseException:
            os.rename(target, storage.resolve(db, root_id, row["relative_path"]))
            raise
    return renamed, failed


def _failure(pid: int, exc: Exception) -> Failure:
    code = exc.code if isinstance(exc, ServiceError) else ErrorCode.EXTERNAL_FAILED
    return {"id": pid, "code": str(code), "reason": getattr(exc, "message", None) or str(exc)}


def _rename_job(handle: JobHandle) -> dict[str, Any]:
    cp = handle.checkpoint or {}
    changed, failed = int(cp.get("changed", 0)), list(cp.get("failed", []))
    after = tuple(cp["after"]) if cp.get("after") else None
    todo = sorted(_changes(_plan()).items())
    total = changed + sum(len(v) for k, v in todo if after is None or k > after)
    for key, changes in todo:
        if after is not None and key <= after:
            continue
        if handle.should_stop():
            break
        try:
            with photo_files.held([r["photo_id"] for r, _ in changes]):   # no file of the folder written meanwhile
                n, bad = _rename_folder(handle.ctx, key[0], key[1], changes)
        except (ServiceError, OSError) as exc:
            n, bad = 0, [_failure(r["photo_id"], exc) for r, _ in changes]
        changed += n
        failed += bad
        handle.save_checkpoint({"after": list(key), "changed": changed, "failed": failed})
        handle.progress(changed + len(failed), total)
    return {"changed": changed, "failed": failed}


def start_rename(ctx: RequestContext) -> JobId:
    jobs = runtime.jobs()
    active = [j for state in ACTIVE_STATES
              for j in jobs.list_jobs(ctx, state=state, job_type=RENAME_JOB, page_size=1)["items"]]
    if active:
        raise ServiceError(ErrorCode.CONFLICT, "Rename archive files is already running",
                           {"job_id": active[0]["job_id"]})
    jobs.register(RENAME_JOB, _rename_job, resumable=True)
    return jobs.submit(ctx, RENAME_JOB, {})


# -- refiling after a date fix ------------------------------------------------------


def refile(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    if not isinstance(photo_ids, list):
        raise invalid("photo_ids", "a list of photos is needed")
    db = runtime.db()
    s = _store.settings(db)
    changed, failed = 0, []
    for pid in dict.fromkeys(photo_ids):
        with photo_files.held([pid] if isinstance(pid, int) else []):     # never while its file is written
            outcome = _refile_one(ctx, db, s, pid)
        if outcome is True:
            changed += 1
        elif outcome:
            failed.append(outcome)
    return {"changed": changed, "failed": failed}


def _refile_one(ctx: RequestContext, db: Any, s: Any, pid: Any) -> bool | Failure:
    """Move one photo to its date folder and name: True when moved, False when already there, or its failure."""
    row = db.query_one(_CURRENT + " AND u.photo_id = ?", (pid,))
    if row is None:
        return {"id": pid, "code": str(ErrorCode.NOT_FOUND), "reason": "no archived photo with that ID"}
    value = photo_date(row)
    folder = _naming.date_folder(value, s["layout"])
    if s["names_on"]:
        stem, ext = _naming.archive_name(s["template"], value, row["file_name"])
    else:
        stem, ext = _naming.split_name(row["relative_path"].rpartition("/")[2])
    try:
        new_rel = _store.move_within(db, row["root_id"], row["relative_path"], folder, stem, ext)
        if new_rel == row["relative_path"]:
            return False
        try:
            db.write(lambda c: _record_rename(ctx, c, row, new_rel))
        except BaseException:
            _store.undo_move(db, row["root_id"], new_rel, row["relative_path"])
            raise
        return True
    except (ServiceError, OSError) as exc:
        return _failure(pid, exc)
