"""L2 Utilities window and scheduler: the contract.

What: the list of standalone utilities in their five groups, Run now for any
of them, the schedules that run them unattended, and whether the scheduler
service is running.
Why: utilities are scattered today; one window finds, runs and schedules
every one of them (Spec 3, Utilities window and Scheduled jobs; Spec 7,
Utilities window).
Outcome: one place to start and schedule long work. The work itself belongs
to the module that owns it: start_utility only hands over to that module's
start_ function, so a utility run from here and the same action started
anywhere else are one and the same job.

Utilities, their groups, and the function start_utility hands over to
(options are passed on by name):
- Import
  - import, Import (Run overnight in the Import window, CC-004):
    core.imports.service.start_import, the options being the import request
    (sources, originals, skip_videos, include_subfolders, skip_folder_names,
    min_file_size, speed) saved with the schedule.
  - watched_folders, Watched folders: core.imports.service.start_watched_folders
    (job auto_import); a scheduled run passes scheduled=True, so only the folders
    set to run on the schedule are looked at (CC-077).
  - import_logs, Import logs: a view only; there is nothing to run.
- Archive maintenance
  - check_archive, Check my library (CC-079; it was Check the archive):
    core.dates.service.start_check_archive (job check_archive; option checks).
  - find_similar, Find similar photos: core.similar.service.start_find_similar
    (options scope, date_from, date_to, photo_ids). Needs similar_photos.
  - rename_archive_files, Rename archive files: C3 (job rename_archive_files).
  - rebuild_thumbnails, Rebuild thumbnails:
    core.images.service.start_rebuild_thumbnails (option photo_ids).
  - purge_audit, Purge audit history: C13 (job purge_audit; option cutoff).
    Manual only.
  - refresh_filter_albums, Refresh filter albums:
    core.albums.service.start_refresh_filter_albums (job refresh_album), for
    time-based filters such as "last 30 days".
- Dates and places
  - write_to_files, Write changes to files: C6 (job write_to_files). Needs
    write_into_files.
  - location_suggestions, Location suggestions:
    core.places.service.start_location_suggestions (option photo_ids). Needs
    map_places.
- Export and backup
  - backup_database, Back up the database: core.shared.backup.start_backup
    (job backup_database).
  - refresh_all_exports, Refresh all exports:
    core.albumexport.service.start_refresh_all_exports. Manual only.
- Advanced (CC-079: what most people never need, last in the window)
  - apply_rotations, Apply rotations: core.edits.service.start_apply_rotations
    (options kinds, photo_ids).

Rules every function here follows:
- A utility whose feature is switched off is left out of list_utilities, and
  every call naming it raises NOT_AVAILABLE; its schedules are kept but do
  not run until the feature is back on.
- Album exports (refresh_all_exports) and the audit purge are never
  scheduled (CONFLICT): the export folder is loaded by hand, and the purge
  is manual only. Import logs has nothing to run (INVALID_INPUT).
- The scheduler service runs one job at a time, so two jobs never touch the
  same file at once; it is started by the system (systemd on Linux) and runs
  even when Photo Review is closed.
- Schedules use the computer's local time; days are 0 (Monday) to 6
  (Sunday), or one day of the month.
- Changes to schedules go through the audit route; saving a schedule
  unchanged records nothing.

Real code: _catalogue.py (the registry: add a utility there), _utilities.py, _schedules.py,
scheduler.py (the service and its heartbeat).

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Any, Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import Feature, JobId, JobState, Page
from core.shared.runtime import contract
from core.utilities import _schedules, _utilities

UtilityGroup = Literal["Import", "Archive maintenance", "Dates and places", "Export and backup", "Advanced"]
UtilityKey = Literal["import", "watched_folders", "import_logs", "check_archive", "find_edited_versions", "find_similar", "rename_archive_files",
                     "apply_rotations", "rebuild_thumbnails", "purge_audit", "refresh_filter_albums",
                     "write_to_files", "location_suggestions", "backup_database", "refresh_all_exports"]


class Utility(TypedDict):
    """One utility as the Utilities window lists it."""
    utility: UtilityKey
    name: str                       # "Find similar photos"
    group: UtilityGroup
    description: str
    owner: str                      # the module that does the work: "L4 Similar photos"
    can_run: bool                   # False only for Import logs (a view)
    can_schedule: bool
    has_preview: bool               # the owner offers a preview_ call before Run now
    feature: Feature | None         # the feature it belongs to, None for core utilities
    last_job_id: JobId | None
    last_run: str | None            # ISO 8601 UTC, when the last run started
    last_state: JobState | None
    found_problems: bool            # the last run reported failures: the warning mark in the list


class ScheduleSpec(TypedDict):
    utility: UtilityKey
    options: dict[str, Any]         # passed to the owner's start_ function, as in start_utility
    time_of_day: str                # "HH:MM", local time
    days: list[int]                 # 0 = Monday .. 6 = Sunday; ignored when day_of_month is set
    day_of_month: int | None        # 1 to 28: once a month on that day
    enabled: bool


class ScheduleChange(TypedDict, total=False):
    """Any subset of ScheduleSpec except the utility; keys left out are not changed."""
    options: dict[str, Any]
    time_of_day: str
    days: list[int]
    day_of_month: int | None
    enabled: bool


class Schedule(ScheduleSpec):
    schedule_id: int
    next_run: str | None            # ISO 8601 UTC; None while disabled or its feature is off
    last_run: str | None
    last_job_id: JobId | None
    last_state: JobState | None


class WaitingWork(TypedDict):
    utility: UtilityKey
    count: int                      # photos or items waiting, e.g. 1,240 photos to write


class SchedulerStatus(TypedDict):
    running: bool                   # the scheduler service answered
    last_seen: str | None           # ISO 8601 UTC, when it last reported in
    running_job_id: JobId | None    # the one job it is running now
    waiting: list[WaitingWork]      # shown at start-up when the service is not running, with Run now


@contract
def list_utilities(ctx: RequestContext, group: UtilityGroup | None = None, cursor: str | None = None,
                   page_size: int | None = None) -> Page[Utility]:
    """Every utility in the window's order (by group), or one group.

    Why: the list down the left of the Utilities window, with each one's last
    run and warning mark.
    Outcome: utilities whose feature is switched off are left out.
    Errors: INVALID_INPUT (unknown group, bad cursor or page size).
    """
    return _utilities.list_utilities(ctx, group, cursor, page_size)  # type: ignore[return-value]


@contract
def get_utility(ctx: RequestContext, utility: UtilityKey) -> Utility:
    """One utility, for the right-hand side of the window.

    Errors: NOT_FOUND (unknown utility), NOT_AVAILABLE (its feature is off).
    """
    return _utilities.shape(ctx, _utilities.entry(utility))  # type: ignore[return-value]


@contract
def start_utility(ctx: RequestContext, utility: UtilityKey, options: dict[str, Any] | None = None) -> JobId:
    """Run now: start a utility by handing over to its owner's start_ function.

    Why: every utility has Run now, always available.
    Outcome: the owner's job ID, returned at once; the job shows in the
    window and at the bottom of Photo Review while it runs, and can be
    paused or stopped through A2 Jobs.
    Errors: NOT_FOUND (unknown utility), INVALID_INPUT (Import logs, an
    option the owner does not take, or the owner's own input errors),
    NOT_AVAILABLE (its feature is off), and any error of the owner's start_
    function (for example PRECONDITION_FAILED).
    """
    return _utilities.start_utility(ctx, utility, options)


@contract
def list_schedules(ctx: RequestContext, utility: UtilityKey | None = None, cursor: str | None = None,
                   page_size: int | None = None) -> Page[Schedule]:
    """The one schedules list: every schedule, or one utility's, by next run.

    Outcome: each schedule with its next run, last run and result.
    Errors: INVALID_INPUT (bad cursor or page size).
    """
    return _schedules.list_schedules(ctx, utility, cursor, page_size)  # type: ignore[return-value]


@contract
def get_schedule(ctx: RequestContext, schedule_id: int) -> Schedule:
    """One schedule.

    Errors: NOT_FOUND.
    """
    return _schedules.get_schedule(ctx, schedule_id)  # type: ignore[return-value]


@contract
def create_schedule(ctx: RequestContext, spec: ScheduleSpec) -> Schedule:
    """Schedule a utility: every night, some days of the week, or once a month, at a time.

    Why: big jobs belong at quiet times, and one list beats scattered cron entries.
    Outcome: the schedule with its next run worked out.
    Errors: NOT_FOUND (unknown utility), INVALID_INPUT (time not HH:MM, a day
    outside 0..6, no days and no day of the month, day of month outside
    1..28, Import logs), CONFLICT (Refresh all exports and Purge audit
    history are never scheduled), NOT_AVAILABLE (its feature is off).
    """
    return _schedules.create_schedule(ctx, spec)  # type: ignore[return-value]


@contract
def update_schedule(ctx: RequestContext, schedule_id: int, changes: ScheduleChange) -> Schedule:
    """Change a schedule's time, days, options or whether it is on.

    Outcome: the schedule with its next run worked out again.
    Errors: NOT_FOUND, INVALID_INPUT (as create_schedule, or an unknown key).
    """
    return _schedules.update_schedule(ctx, schedule_id, changes)  # type: ignore[return-value]


@contract
def delete_schedule(ctx: RequestContext, schedule_id: int) -> None:
    """Remove a schedule. Jobs it already started are not touched.

    Errors: NOT_FOUND.
    """
    _schedules.delete_schedule(ctx, schedule_id)


@contract
def get_scheduler_status(ctx: RequestContext) -> SchedulerStatus:
    """Whether the scheduler service is running, and how much work is waiting.

    Why: if the service is not running, the app says so at its next start,
    with how much work is waiting and Run now.
    Outcome: the service's state and the waiting work by utility.
    """
    from core.utilities import scheduler
    return scheduler.status(ctx)  # type: ignore[return-value]
