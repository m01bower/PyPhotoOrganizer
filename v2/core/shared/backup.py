"""Back up the library (the Utilities window's "Back up the database", CC-004 item 25; since CC-030 the
whole library, D-45).

What: start_backup() starts the backup module's backup run (core.backup, job backup_database): the
database snapshot and every archive file, checked, into the backup folder chosen under Settings ›
Backup. A library that has not chosen one yet but has a backup disk located on this computer (Archive
and disks) backs up into that disk's folder, which becomes its backup folder.
Why: one backup, whichever window starts it; utilities (L2) hands Run now and schedules over to here.
Outcome: the job's result is the backup run's (outcome, snapshot_id, files_copied, ...). The run
records last_backup_timestamp and last_backup_status in DatabaseMetadata.
"""
from __future__ import annotations

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.contracts.shapes import JobId
from core.shared import runtime, storage

JOB_TYPE = "backup_database"


def _backup_disk() -> str | None:
    row = runtime.db().query_one(
        "SELECT l.path FROM StorageRoots r JOIN RootLocations l ON l.root_id = r.id AND l.machine_id = ? "
        "WHERE r.kind = 'backup' AND r.status = 'active' ORDER BY r.position IS NULL, r.position, r.id LIMIT 1",
        (storage.machine_id(),))
    return str(row[0]) if row else None


def start_backup(ctx: RequestContext) -> JobId:
    """Back up the library now, in the background.

    Errors: PRECONDITION_FAILED (no backup folder and no backup disk located here: reason no_backup_root; the
    screens then ask "Where should your backup go?" and start again, CC-077),
    CONFLICT (a backup, check or restore is already running), and set_backup_folder's errors when a backup
    disk becomes the backup folder.
    """
    import core.backup.service as backup
    if not backup.get_backup_settings(ctx)["folder"]:
        disk = _backup_disk()
        if disk is None:
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, "There is no backup folder yet. Choose where your "
                               "backup goes under Settings › Backup", {"reason": "no_backup_root"})
        backup.set_backup_folder(ctx, disk)
    return backup.start_backup_now(ctx)
