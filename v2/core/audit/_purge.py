"""Purge audit history and the reminder (Spec 3, Change audit; Spec 7, Utilities > Purge audit history).

What: preview what a cutoff day would remove, export it to a JSON Lines file in
the backup storage root (Q-45), or else the backup folder chosen under Settings ›
Backup (CC-077), purge it only after that export, and remind
when old entries have built up.
Why: the operator, not a rolling rule, decides when history goes, and nothing
goes before it was exported.
Outcome: export_audit and purge_audit jobs; the reminder threshold lives in
DatabaseMetadata.audit_reminder_years (this module's own setting column).

Purge removes ChangeLog rows (written only by the audit route, removed only here)
and every FileProcessingLog row before the cutoff. Photos and their records are
never touched. A newer change that undid a purged one loses only that link.
"""
from __future__ import annotations

import contextlib
import json
import os
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.audit import _read
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.db.connection import utc_now
from core.shared import audit_route, runtime, storage
from core.shared.jobs import JobHandle, JobRunner

if TYPE_CHECKING:
    from core.audit.service import AuditPurgePreview, AuditReminder

BATCH = 1000
EXPORT_FOLDER = "audit"


def cutoff_day(cutoff: Any) -> str:
    day = _read.parse_day(cutoff, "cutoff")
    if day > date.today():
        raise invalid("cutoff", "the cutoff cannot be after today")
    return day.isoformat()


def _counts(user_id: int, day: str) -> tuple[int, int, str | None]:
    db = runtime.db()
    changes, oldest = db.query_one("SELECT COUNT(*), MIN(changed_timestamp) FROM ChangeLog "
                                   "WHERE user_id = ? AND changed_timestamp < ?", (user_id, day))
    log = db.query_one("SELECT COUNT(*) FROM FileProcessingLog WHERE process_timestamp < ?", (day,))[0]
    return changes, log, oldest


def preview(ctx: RequestContext, cutoff: str) -> AuditPurgePreview:
    day = cutoff_day(cutoff)
    changes, log, oldest = _counts(ctx.user_id, day)
    return {"cutoff": day, "changes": changes, "import_log_rows": log, "oldest": oldest}


# -- export -------------------------------------------------------------------------------
NO_BACKUP = "There is no backup folder yet. Choose where your backup goes under Settings › Backup"
FOLDER_EXPORTS = "PyPhotoOrganizer Audit exports"
"""The folder made beside the backup's own folder when the export goes to the backup folder (CC-077)."""


def _backup_target(ctx: RequestContext) -> dict[str, Any]:
    """Where the export goes: the backup storage root located here, else the backup folder chosen under
    Settings › Backup (CC-077)."""
    db = runtime.db()
    row = db.query_one("SELECT id FROM StorageRoots WHERE kind = 'backup' AND status = 'active' "
                       "ORDER BY position, id LIMIT 1")
    if row is not None:
        try:
            storage.root_location(db, row[0])
            return {"root_id": int(row[0]), "folder": None}
        except ServiceError:
            pass
    import core.backup.service as backup
    folder = backup.get_backup_settings(ctx)["folder"]
    if folder and os.path.isdir(folder):
        return {"root_id": None, "folder": folder}
    if folder:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "The backup folder can't be reached now. Connect its disk "
                           "or server, then try again", {"reason": "backup_unreachable"})
    raise ServiceError(ErrorCode.PRECONDITION_FAILED, NO_BACKUP, {"reason": "no_backup_folder"})


def start_export(ctx: RequestContext, cutoff: str) -> int:
    day = cutoff_day(cutoff)
    return runtime.jobs().submit(ctx, "export_audit", {"cutoff": day, **_backup_target(ctx)})


def _export(handle: JobHandle) -> dict[str, Any]:
    day, root_id = handle.params["cutoff"], handle.params.get("root_id")
    db = runtime.db()
    stamp = utc_now().replace(":", "").replace("-", "")
    rel = storage.join_relative(EXPORT_FOLDER, f"audit-before-{day}-{stamp}.jsonl")
    if root_id is None:                       # the backup folder of Settings › Backup (CC-077)
        rel = f"{FOLDER_EXPORTS}/audit-before-{day}-{stamp}.jsonl"
        path = Path(handle.params["folder"]) / FOLDER_EXPORTS / f"audit-before-{day}-{stamp}.jsonl"
    else:
        path = storage.resolve(db, root_id, rel)
    tmp = path.with_name(path.name + ".part")
    changes = log = 0
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8", newline="\n") as out:
            last = 0
            while rows := db.query("SELECT * FROM ChangeLog WHERE user_id = ? AND changed_timestamp < ? AND id > ? "
                                   "ORDER BY id LIMIT ?", (handle.ctx.user_id, day, last, BATCH)):
                for r in rows:
                    out.write(json.dumps({"kind": "change", **_read._change(r)}, ensure_ascii=False) + "\n")
                changes, last = changes + len(rows), rows[-1]["id"]
                handle.progress(changes)
            last = 0
            while rows := db.query("SELECT * FROM FileProcessingLog WHERE process_timestamp < ? AND id > ? "
                                   "ORDER BY id LIMIT ?", (day, last, BATCH)):
                for r in rows:
                    out.write(json.dumps({"kind": "import_log", **dict(r)}, ensure_ascii=False) + "\n")
                log, last = log + len(rows), rows[-1]["id"]
                handle.progress(changes + log)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the export file could not be written: {exc}") from exc
    return {"cutoff": day, "changes": changes, "import_log_rows": log, "file_name": path.name,
            "root_id": root_id, "relative_path": rel}


# -- purge --------------------------------------------------------------------------------
def start_purge(ctx: RequestContext, cutoff: str, export_job_id: int) -> int:
    day = cutoff_day(cutoff)
    try:
        job = runtime.jobs().get_job(ctx, export_job_id)
    except (ServiceError, TypeError):
        job = None
    if job is None or job["type"] != "export_audit" or job["state"] != "succeeded" \
            or (job["result"] or {}).get("cutoff") != day:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "export the entries before this cutoff first",
                           {"cutoff": day, "export_job_id": export_job_id})
    return runtime.jobs().submit(ctx, "purge_audit", {"cutoff": day, "export_job_id": export_job_id})


def _purge(handle: JobHandle) -> dict[str, Any] | None:
    day, user_id = handle.params["cutoff"], handle.ctx.user_id
    done = dict(handle.checkpoint or {"changes": 0, "import_log_rows": 0})
    db = runtime.db()

    def changes_batch(conn: Any) -> int:
        ids = [r[0] for r in conn.execute("SELECT id FROM ChangeLog WHERE user_id = ? AND changed_timestamp < ? "
                                          "ORDER BY id LIMIT ?", (user_id, day, BATCH))]
        if ids:
            marks = ",".join("?" * len(ids))
            conn.execute(f"UPDATE ChangeLog SET undoes_change_id = NULL WHERE undoes_change_id IN ({marks})", ids)
            conn.execute(f"DELETE FROM ChangeLog WHERE id IN ({marks})", ids)
        return len(ids)

    def log_batch(conn: Any) -> int:
        return conn.execute("DELETE FROM FileProcessingLog WHERE id IN (SELECT id FROM FileProcessingLog "
                            "WHERE process_timestamp < ? ORDER BY id LIMIT ?)", (day, BATCH)).rowcount

    for key, batch in (("changes", changes_batch), ("import_log_rows", log_batch)):
        while n := db.write(batch):
            done[key] += n
            handle.save_checkpoint(done)
            handle.progress(done["changes"] + done["import_log_rows"])
            if handle.should_stop():
                return None
    return {"cutoff": day, **done}


def register(runner: JobRunner) -> None:
    runner.register("export_audit", _export)
    runner.register("purge_audit", _purge, resumable=True)


# -- the reminder -------------------------------------------------------------------------
def get_reminder(ctx: RequestContext) -> AuditReminder:
    years = runtime.db().query_one("SELECT audit_reminder_years FROM DatabaseMetadata WHERE id = 1")[0]
    today = date.today()
    try:
        older = today.replace(year=today.year - years)
    except ValueError:                         # 29 February
        older = today.replace(year=today.year - years, day=28)
    changes = _counts(ctx.user_id, older.isoformat())[0]
    return {"years": years, "older_than": older.isoformat(), "changes": changes, "due": changes > 0}


def set_reminder_years(ctx: RequestContext, years: Any) -> AuditReminder:
    if not isinstance(years, int) or isinstance(years, bool) or not 1 <= years <= 50:
        raise invalid("years", "must be 1 to 50")

    def write(conn: Any) -> None:
        old = conn.execute("SELECT audit_reminder_years FROM DatabaseMetadata WHERE id = 1").fetchone()[0]
        if audit_route.record_change(ctx, conn, "setting", "audit_reminder_years", "audit_reminder_years",
                                     old, years) is not None:
            conn.execute("UPDATE DatabaseMetadata SET audit_reminder_years = ? WHERE id = 1", (years,))
    runtime.db().write(write)
    return get_reminder(ctx)
