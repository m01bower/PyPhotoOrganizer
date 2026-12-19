"""Backup to a home server or disk: the contract (CC-030, D-45).

What: a one-way, verified, self-checking backup of the whole library (the database and every
file of the archive, its prior revisions, its sidecars and the delete vault) into one folder
the operator chooses: a mounted share of a home server (SMB, NFS, sshfs), or a local or USB
disk. Snapshots of the database and a content-checked store of the files, kept with a history;
a full check of the backup on a schedule; restore into a new folder.
Why: the operator lost a whole database twice to another product's two-way sync. This laptop
is the only master; the backup is never a second master, never merged, never read back as truth.
Outcome: "Last backup: <time> · everything checked", or exactly what is wrong and what to do.

Rules every function here follows (D-45 has the reasons):
- One way only. Nothing in the backup folder is copied back by itself; the only copy back is
  the operator's own Restore (into a new folder) or "Restore this file from the backup" for a
  file of this computer that no longer matches its record, checked against that record.
- Nothing good is overwritten or removed in the backup folder until a newer checked copy exists.
  Every file is written to a temporary name, flushed, read back and checked by its SHA-256,
  then renamed. The "latest" pointer moves only to a snapshot whose every part was checked
  and whose database passed a test restore.
- The backup folder belongs to one library (its library ID). Another library, a database older
  than the backup's newest snapshot, or another computer backing up there now, is refused in
  plain words; an older or different database may start a separate line of snapshots.
- Absolute paths: the backup folder and a restore folder are taken as text from the folder
  picker (the D-30 exception CC-026 made for folders the operator chooses) and shown back.
"""
from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

from core.backup import _api
from core.contracts.context import RequestContext
from core.contracts.shapes import JobId, Page, RootId
from core.shared import runtime
from core.shared.runtime import contract

BackupState = Literal["not_set_up", "never_run", "running", "ok", "problem", "unreachable", "refused"]
"""not_set_up: no backup folder chosen. never_run: chosen, no checked snapshot yet. running: a backup,
check or restore is running. ok: the newest snapshot is checked and nothing is wrong. problem: see
problems. unreachable: the folder cannot be reached now (away from home). refused: see refusal."""
BackupSpeed = Literal["background", "full"]
ProblemKind = Literal["damaged_here", "damaged_in_backup", "missing_here", "changing", "unreadable",
                      "disk_not_found", "folder_unsafe", "folder_full", "folder_read_only", "write_failed",
                      "backup_old", "test_restore_failed", "check_overdue"]
"""damaged_here: a file of this computer no longer matches its record (the backup's copy is kept and can
be restored). damaged_in_backup: a backup file failed its check (it was copied again when this computer
still has it). missing_here: an archive file is missing on this computer and was never backed up.
changing: a file kept changing while it was copied (tried again next time). unreadable: a file of this
computer could not be read. disk_not_found: an archive disk is not connected (its files are kept from
the last backup). folder_unsafe: the backup folder does not keep files safely (see the words).
folder_full, folder_read_only, write_failed: the last backup stopped cleanly; nothing checked was lost.
backup_old: the last good backup is older than the reminder days. test_restore_failed: the snapshot's
test restore failed (the pointer stayed on the previous one). check_overdue: the whole-backup check is due."""
RefusalKind = Literal["other_library", "older_database", "different_database", "other_computer"]


class BackupProblem(TypedDict):
    """One thing that is wrong, in plain words, with what to do."""
    kind: ProblemKind
    words: str                      # "IMG_1234.jpg no longer matches its record on this computer"
    what_to_do: str                 # "Restore it from the backup, or check the disk"
    root_id: RootId | None          # the file's storage root, when the problem is about one file
    relative_path: str | None
    can_restore_file: bool          # restore_file_from_backup can bring the backup's good copy back
    since: str | None               # ISO 8601, first seen


class BackupRefusal(TypedDict):
    """Why backups into the chosen folder are refused, and what can be done."""
    kind: RefusalKind
    words: str
    what_to_do: str
    can_start_new_line: bool        # create_backup_line keeps the backup's snapshots and starts another line


class BackupStatus(TypedDict):
    state: BackupState
    folder: str | None              # the backup folder on this computer, as chosen
    reachable: bool
    words: str                      # "Last backup: 17 December 2026, 09:12 · everything checked"
    last_good: str | None           # ISO 8601: when the newest checked snapshot was made
    last_good_snapshot: str | None
    last_attempt: str | None        # ISO 8601: when the last backup run ended (any outcome)
    last_outcome: Literal["checked", "nothing_new", "stopped", "failed", "unreachable", "refused"] | None
    files: int                      # files in the newest checked snapshot
    bytes: int
    first_backup_done: bool
    running_job_id: JobId | None    # a backup, check or restore running now (progress through jobs.get_job)
    running_kind: Literal["backup", "check", "restore"] | None
    last_full_check: str | None     # ISO 8601: when the last whole-backup check finished
    full_check_due: bool
    line: str                       # the line of snapshots this library writes ("main")
    days_since_good: int | None
    remind: bool                    # the main window shows the reminder
    problems: list[BackupProblem]   # up to 50, most serious first
    problem_count: int
    refusal: BackupRefusal | None
    warnings: list[str]             # the folder's quirks, told once ("names differ only by case here")
    folder_asked: bool              # "Where should your backup go?" was answered (a folder, or Later): the
                                    # window is not shown again at start (CC-077)


class BackupPlace(TypedDict):
    """The suggestion of "Where should your backup go?" (CC-077)."""
    folder: str | None              # <a connected disk>/PyPhotoOrganizer-Backup; None: no other disk is connected
    name: str                       # "PyPhotoOrganizer-Backup", the one folder made on that disk (CC-078)
    disk: str | None                # the disk's top folder (pass it to set_backup_place with make_folder)
    other_disk: bool                # the suggestion is on a different disk than the library
    free_bytes: int | None
    words: str                      # "Suggested: a folder named PyPhotoOrganizer-Backup on the disk Passport, …"
    why: str                        # "Keep a second copy on a different disk, so one broken disk can't lose your photos."


class BackupPlaceCheck(TypedDict):
    """Whether a place can hold the backup, before it is chosen."""
    folder: str
    exists: bool                    # False: it is made when chosen
    same_disk: bool                 # on a disk the photos or the database are on
    warning: str | None             # the same-disk warning, in plain words (allowed after it)
    problem: str | None             # why it cannot be used at all
    free_bytes: int | None
    backup_here: bool               # the place already holds this kind of backup: used as it is (CC-078)
    whole_disk: bool                # a drive's top or the home folder: folder is <it>/PyPhotoOrganizer-Backup,
                                    # made only with make_folder (CC-078)


class BackupSettings(TypedDict):
    folder: str | None
    automatic: bool                 # back up whenever the folder can be reached
    every_hours: int                # at most every N hours (1 to 168)
    speed: BackupSpeed              # background: gentle on the computer; full: as fast as it goes
    keep_all_days: int              # keep every snapshot of the last N days (0 to 365)
    keep_daily_days: int            # then one a day for N days (0 to 3650)
    keep_monthly_months: int        # then one a month for N months (0 to 1200)
    deleted_grace_days: int         # files gone from the laptop (and its vault) stay this long (1 to 3650)
    full_check_days: int            # check the whole backup every N days (1 to 365)
    remind_after_days: int          # remind in the main window after N days without a good backup (1 to 365)


class BackupSettingsChanges(TypedDict, total=False):
    automatic: bool
    every_hours: int
    speed: BackupSpeed
    keep_all_days: int
    keep_daily_days: int
    keep_monthly_months: int
    deleted_grace_days: int
    full_check_days: int
    remind_after_days: int


class BackupEstimate(TypedDict):
    """What the next backup would copy, before it starts."""
    files_total: int
    bytes_total: int
    files_to_copy: int
    bytes_to_copy: int
    seconds: int | None             # at the folder's measured speed; None until it was measured
    free_bytes: int | None          # free space in the backup folder
    fits: bool
    words: str                      # "About 612 GB to copy, about 19 hours at background speed"


class BackupSnapshot(TypedDict):
    snapshot_id: str
    line: str
    generation: int
    made: str                       # ISO 8601, this computer's clock when it was made
    files: int
    bytes: int
    checked: bool                   # every part read back and checked, and its test restore passed
    full_check: bool                # the last whole-backup check found every file of it good
    latest: bool                    # the line's "latest" pointer names it
    not_stored: int                 # files the snapshot names but could not hold (missing, changing)


class RestoredFile(TypedDict):
    root_id: RootId
    relative_path: str
    damaged_copy: str | None        # the damaged file, kept beside it under this name


class RestoreCheck(TypedDict):
    """A restore's proof (also its job's result, with folder and the counts)."""
    folder: str
    database: str
    files_restored: int
    files_failed: int
    renamed: list[dict[str, str]]   # {"from": path, "to": path} where this disk could not hold a name as it was
    integrity: bool
    counts_match: bool
    hashes_match: bool
    photos: int
    albums: int
    words: str
    failed: NotRequired[list[dict[str, str]]]


@contract
def get_backup_status(ctx: RequestContext) -> BackupStatus:
    """How the backup stands, in plain words.

    Why: Settings › Backup and the main window's reminder.
    Outcome: reads this computer's journal and, when reachable, the backup folder's pointer; never
    writes. Unreachable is not an error (state unreachable).
    """
    return _api.get_status(ctx)


@contract
def get_backup_settings(ctx: RequestContext) -> BackupSettings:
    """This computer's backup settings (the folder, schedule, speed and history)."""
    return _api.get_settings(ctx)


@contract
def set_backup_settings(ctx: RequestContext, changes: BackupSettingsChanges) -> BackupSettings:
    """Change the schedule, speed, history kept, deleted-file grace, check interval or reminder.

    Errors: INVALID_INPUT (unknown key, wrong type, out of range).
    """
    return _api.set_settings(ctx, changes)


@contract
def set_backup_folder(ctx: RequestContext, location: str) -> BackupStatus:
    """Choose the backup folder (a mounted share of the home server, or a disk).

    Why: the one place backups go. The folder chosen IS the backup folder: BACKUP.json goes straight
    into it and no folder is made inside it (CC-078). A backup made before in the old layout,
    "<chosen>/PyPhotoOrganizer Backup", is still found and used there.
    Outcome: the folder is checked (it can be written, a renamed file really moves, read back
    equal) and bound to this library; the status. Choosing it again is no change.
    Errors: INVALID_INPUT (not an absolute folder; inside an archive disk; the database's own
    folder; a system or hidden folder; a whole disk or the home folder), EXTERNAL_FAILED (cannot be found, read or written now), CONFLICT (it holds another
    library's backup: details library_name), PRECONDITION_FAILED (it does not keep files safely:
    details reason).
    """
    return _api.set_folder(ctx, location)


@contract
def get_backup_suggestion(ctx: RequestContext) -> BackupPlace:
    """Where the backup could go: a folder PyPhotoOrganizer-Backup at the top of the connected disk with the
    most room that is not a disk the library is on (CC-077); made by set_backup_place(disk,
    make_folder=True) (CC-078). Never writes."""
    from core.backup import _place
    return _place.get_suggestion(ctx)  # type: ignore[return-value]


@contract
def check_backup_place(ctx: RequestContext, location: str) -> BackupPlaceCheck:
    """Whether a place can hold the backup, and whether it is on the library's own disk. Never writes.

    Outcome (CC-078): the folder picked IS the backup folder, used as it is (BACKUP.json goes straight
    into it; a backup made before in its "PyPhotoOrganizer Backup" folder is found and kept: backup_here).
    Only a whole disk (a drive's top or the home folder) is not: whole_disk, and folder is
    <it>/PyPhotoOrganizer-Backup, the one folder the app makes. Never two levels. System and hidden folders
    ($Windows.~WS, .Trash-1000, Windows, /usr…) and a folder whose parent is not there are refused in problem.

    Errors: none: a place that cannot be used says why in problem.
    """
    from core.backup import _place
    return _place.check(ctx, location)  # type: ignore[return-value]


@contract
def set_backup_place(ctx: RequestContext, location: str, same_disk_ok: bool = False,
                     make_folder: bool = False) -> BackupStatus:
    """Answer "Which folder should the backup be in?": the folder check_backup_place names becomes the
    backup folder, used exactly as it is (CC-078). The app makes a folder only for a whole disk with
    make_folder (exactly one: <disk>/PyPhotoOrganizer-Backup), or the one folder typed whose parent is
    there. Nothing is backed up by this call.

    Errors: INVALID_INPUT (check_backup_place's problem), PRECONDITION_FAILED (a whole disk without
    make_folder: details needs "make_folder", folder; on the library's own disk and same_disk_ok is false:
    needs "confirm_same_disk", folder), EXTERNAL_FAILED (the folder cannot be made), and
    set_backup_folder's errors (a folder this call made is taken away again).
    """
    from core.backup import _place
    return _place.choose(ctx, location, same_disk_ok, make_folder)  # type: ignore[return-value]


@contract
def set_backup_later(ctx: RequestContext) -> BackupStatus:
    """Later, in "Where should your backup go?": the window is not shown again at start, and the main
    window's reminder shows (status remind) until a folder is chosen."""
    from core.backup import _place
    return _place.later(ctx)  # type: ignore[return-value]


@contract
def preview_backup(ctx: RequestContext) -> BackupEstimate:
    """What the next backup would copy, and how long it may take (the first backup's estimate).

    Errors: PRECONDITION_FAILED (no folder chosen; details reason no_backup_folder).
    """
    return _api.preview(ctx)


@contract
def start_backup_now(ctx: RequestContext) -> JobId:
    """Back up now, in the background (job backup_database; resumable).

    Outcome: the job's result is {outcome, snapshot_id, files_copied, bytes_copied, files_checked,
    problems}; outcome is checked, nothing_new, stopped, unreachable or refused.
    Errors: PRECONDITION_FAILED (no folder chosen: reason no_backup_folder), CONFLICT (a backup,
    check or restore is already running).
    """
    return _api.start_backup(ctx)


@contract
def start_backup_check(ctx: RequestContext) -> JobId:
    """Check the whole backup now: read every file in the backup folder and compare its SHA-256
    (job backup_check; resumable). A damaged or missing file is copied again from this computer
    when it still has it, and reported.

    Errors: PRECONDITION_FAILED (no folder chosen), CONFLICT (a backup, check or restore is running).
    """
    return _api.start_check(ctx)


@contract
def list_backup_snapshots(ctx: RequestContext, cursor: str | None = None,
                          page_size: int | None = None) -> Page[BackupSnapshot]:
    """The snapshots in the backup folder, newest first (every line), for Restore….

    Errors: PRECONDITION_FAILED (no folder chosen), EXTERNAL_FAILED (the folder cannot be reached),
    INVALID_INPUT (bad cursor or page size).
    """
    return _api.list_snapshots(ctx, cursor, page_size)


@contract
def start_restore(ctx: RequestContext, snapshot_id: str, location: str) -> JobId:
    """Restore a snapshot into a new folder (never over the library in use) and prove it
    (job backup_restore): the database and every file, each checked by its SHA-256; then the
    copy is opened and its counts, albums, dates and file hashes compared. The result is a
    RestoreCheck. The restored database finds its files in the new folder.

    Errors: NOT_FOUND (no such checked snapshot), INVALID_INPUT (not an absolute path; the folder
    is not empty; inside an archive disk or the backup folder), PRECONDITION_FAILED (no folder
    chosen), CONFLICT (a backup, check or restore is running).
    """
    return _api.start_restore(ctx, snapshot_id, location)


@contract
def restore_file_from_backup(ctx: RequestContext, root_id: RootId, relative_path: str) -> RestoredFile:
    """Bring back the backup's good copy of one file of this computer that no longer matches its
    record ("Restore this file from the backup"). The damaged file is kept beside it, renamed.

    Errors: NOT_FOUND (the backup holds no copy matching the record), INVALID_INPUT (bad path),
    CONFLICT (the file matches its record: nothing to restore), EXTERNAL_FAILED (the disk failed).
    """
    return _api.restore_file(ctx, root_id, relative_path)


@contract
def create_backup_line(ctx: RequestContext) -> BackupStatus:
    """After a refusal (older or different database): keep everything in the backup folder and
    back this database up as a separate line of snapshots from now on.

    Errors: CONFLICT (no refusal that a new line answers), PRECONDITION_FAILED (no folder chosen).
    """
    return _api.create_line(ctx)


# --- Engine-only (CC-080) ------------------------------------------------------------------

@contract
def run_get_library_id(ctx: RequestContext) -> str:
    """This library's ID (DatabaseMetadata.library_id), given now if it has none yet; the same ID
    the backup folder belongs to, never changed.

    Why: every exported copy carries it in its birth certificate, so an import knows a copy that
    came from this library from one made by another (CC-080).
    Engine-only. Errors: none.
    """
    from core.backup import _identity
    return _identity.ensure_id(runtime.db())
