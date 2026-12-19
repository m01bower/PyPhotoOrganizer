"""L2 stand-in: the utilities list, Run now and schedules, kept in memory.

Run now hands over to the owner's service function where there is one
(imports, dates, albums, similar, edits, places, albumexport, images, and the
shared database backup); for the others it runs a fake job of the owner's job
type. Schedules live in module state; nothing is audited.
"""
from __future__ import annotations

import copy
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import JobId, Page
from core.shared import fakes, features, runtime
from core.utilities.service import (Schedule, ScheduleChange, SchedulerStatus, ScheduleSpec, Utility,
                                    UtilityGroup, UtilityKey)

GROUPS = ("Import", "Archive maintenance", "Dates and places", "Export and backup", "Advanced")

# key: (name, group, owner, description, feature, can_schedule, has_preview, option names, job type)
CATALOGUE: dict[str, tuple[str, str, str, str, str | None, bool, bool, tuple[str, ...], str | None]] = {
    "import": ("Import", "Import", "C1 Import",
               "Imports from the sources chosen in the Import window; Run overnight schedules it.",
               None, True, False, ("sources", "originals", "skip_videos", "include_subfolders", "skip_folder_names", "min_file_size", "speed"), None),
    "watched_folders": ("Watched folders", "Import", "C1 Import",
                        "Brings in new photos from the folders you choose to watch, each with its own album, owner "
                        "and approval choice.",
                        None, True, False, (), "auto_import"),
    "import_logs": ("Import logs", "Import", "C1 Import", "Every import's log and totals.",
                    None, False, False, (), None),
    "check_archive": ("Check my library", "Archive maintenance", "C3 Archive",
                      "Checks that your files are safe, that your changes are in the files, that nothing is "
                      "missing and that the counts agree.",
                      None, True, False, ("checks",), "check_archive"),
    "find_similar": ("Find similar photos", "Archive maintenance", "L4 Similar photos",
                     "Groups bursts and near-duplicates; works out missing perceptual hashes first.",
                     "similar_photos", True, False, ("scope", "date_from", "date_to", "photo_ids"), None),
    "rename_archive_files": ("Rename archive files", "Archive maintenance", "C3 Archive",
                             "Gives archive files their date-based names.", None, True, True, (),
                             "rename_archive_files"),
    "rebuild_thumbnails": ("Rebuild thumbnails", "Archive maintenance", "C7 Thumbnails and images",
                           "Makes every thumbnail again.", None, True, False, ("photo_ids",), None),
    "purge_audit": ("Purge audit history", "Archive maintenance", "C13 Change audit",
                    "Exports and removes audit entries older than a date. Manual only.",
                    None, False, True, ("cutoff",), "purge_audit"),
    "refresh_filter_albums": ("Refresh filter albums", "Archive maintenance", "C9 Albums",
                              "Works out filter albums again, for time-based filters such as last 30 days.",
                              None, True, False, (), "refresh_album"),
    "write_to_files": ("Write changes to files", "Dates and places", "C6 Write to files",
                       "Writes dates, tags, ratings, places and edits waiting in the database into the files.",
                       "write_into_files", True, True, ("photo_ids", "filter_id"), "write_to_files"),
    "location_suggestions": ("Location suggestions", "Dates and places", "L3 Map and locations",
                             "Suggests positions from time neighbours, tracks and place words.",
                             "map_places", True, False, ("photo_ids",), None),
    "backup_database": ("Back up the database", "Export and backup", "A1 Database",
                        "Copies the database safely while the app runs.", None, True, False, (), "backup_database"),
    "refresh_all_exports": ("Refresh all exports", "Export and backup", "L1 Album export",
                            "Refreshes every exported album. Manual only.", None, False, True, (), None),
    "apply_rotations": ("Apply rotations", "Advanced", "C12 Edits",
                        "WARNING: Makes a new copy of each photo with the turn drawn in. Most people never need this.",
                        None, True, True, ("kinds", "photo_ids"), None),
}

_last_job: dict[str, int] = {}
_schedules: dict[int, dict[str, Any]] = {}
_next_id = [1]


def _reset() -> None:
    _last_job.clear()
    _schedules.clear()
    _next_id[0] = 1


fakes.on_reset(_reset)


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": items[start:start + size], "next_cursor": nxt, "total": len(items)}


def _entry(utility: str) -> tuple:  # type: ignore[type-arg]
    if utility not in CATALOGUE:
        raise not_found("utility", utility)
    entry = CATALOGUE[utility]
    if entry[4] is not None:
        features.require_feature(runtime.db(), entry[4])  # type: ignore[arg-type]
    return entry


def _job_info(ctx: RequestContext, job_id: int | None) -> tuple[str | None, str | None, bool]:
    if job_id is None:
        return None, None, False
    job = runtime.jobs().get_job(ctx, job_id)
    return job["started"] or job["created"], job["state"], bool(job["errors"]) or job["state"] == "failed"


def _shape(ctx: RequestContext, key: str) -> Utility:
    name, group, owner, desc, feature, can_schedule, has_preview, _, _ = CATALOGUE[key]
    last = _last_job.get(key)
    last_run, state, problems = _job_info(ctx, last)
    return {"utility": key, "name": name, "group": group, "description": desc, "owner": owner,  # type: ignore[typeddict-item]
            "can_run": key != "import_logs", "can_schedule": can_schedule, "has_preview": has_preview,
            "feature": feature, "last_job_id": last, "last_run": last_run, "last_state": state,  # type: ignore[typeddict-item]
            "found_problems": problems}


def list_utilities(ctx: RequestContext, group: UtilityGroup | None = None, cursor: str | None = None,
                   page_size: int | None = None) -> Page[Utility]:
    if group is not None and group not in GROUPS:
        raise invalid("group", "unknown group")
    on = features.enabled_features(runtime.db())
    keys = [k for k, e in CATALOGUE.items() if (group is None or e[1] == group) and (e[4] is None or e[4] in on)]
    keys.sort(key=lambda k: GROUPS.index(CATALOGUE[k][1]))
    return _page([_shape(ctx, k) for k in keys], cursor, page_size)


def get_utility(ctx: RequestContext, utility: UtilityKey) -> Utility:
    _entry(utility)
    return _shape(ctx, utility)


def _check_options(utility: str, options: dict[str, Any] | None) -> dict[str, Any]:
    if options is None:
        return {}
    if not isinstance(options, dict):
        raise invalid("options", "must be a dictionary")
    allowed = CATALOGUE[utility][7]
    for k in options:
        if k not in allowed:
            raise invalid("options", f"{CATALOGUE[utility][0]} does not take the option {k}")
    return options


def _fake_job(ctx: RequestContext, job_type: str, params: dict[str, Any]) -> JobId:
    def handler(job):  # type: ignore[no-untyped-def]
        job.progress(1, 1)
        return {"changed": 0, "failed": []}
    runtime.jobs().register(job_type, handler)
    return runtime.jobs().submit(ctx, job_type, params)


def start_utility(ctx: RequestContext, utility: UtilityKey, options: dict[str, Any] | None = None) -> JobId:
    entry = _entry(utility)
    if utility == "import_logs":
        raise invalid("utility", "Import logs is a view; there is nothing to run")
    opts = _check_options(utility, options)
    if utility == "import":
        import core.imports.service as imports
        job_id = imports.start_import(ctx, opts)  # type: ignore[arg-type]
    elif utility == "watched_folders":
        import core.imports.service as imports
        job_id = imports.start_watched_folders(ctx)
    elif utility == "check_archive":
        import core.dates.service as dates
        job_id = dates.start_check_archive(ctx, opts.get("checks"))
    elif utility == "refresh_filter_albums":
        import core.albums.service as albums
        job_id = albums.start_refresh_filter_albums(ctx)
    elif utility == "backup_database":
        from core.shared import backup
        job_id = backup.start_backup(ctx)
    elif utility == "find_similar":
        import core.similar.service as similar
        job_id = similar.start_find_similar(ctx, **opts)
    elif utility == "apply_rotations":
        import core.edits.service as edits
        job_id = edits.start_apply_rotations(ctx, opts.get("kinds", ["quarter_turns", "straighten"]),
                                             opts.get("photo_ids"))
    elif utility == "location_suggestions":
        import core.places.service as places
        job_id = places.start_location_suggestions(ctx, **opts)
    elif utility == "refresh_all_exports":
        import core.albumexport.service as albumexport
        job_id = albumexport.start_refresh_all_exports(ctx)
    elif utility == "rebuild_thumbnails":
        import core.images.service as images
        job_id = images.start_rebuild_thumbnails(ctx, **opts)
    else:
        if utility == "purge_audit" and not isinstance(opts.get("cutoff"), str):
            raise invalid("options", "Purge audit history needs a cutoff date")
        job_id = _fake_job(ctx, entry[8], {"utility": utility, **opts})
    _last_job[utility] = job_id
    return job_id


def _check_time(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        raise invalid("time_of_day", "must be HH:MM")
    return value


def _check_when(s: dict[str, Any]) -> None:
    _check_time(s["time_of_day"])
    dom = s.get("day_of_month")
    if dom is not None and (not isinstance(dom, int) or isinstance(dom, bool) or not 1 <= dom <= 28):
        raise invalid("day_of_month", "must be 1 to 28")
    days = s.get("days")
    if not isinstance(days, list) or any(not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 6
                                         for d in days):
        raise invalid("days", "each day must be 0 (Monday) to 6 (Sunday)")
    if dom is None and not days:
        raise invalid("days", "choose at least one day or a day of the month")
    if not isinstance(s.get("enabled"), bool):
        raise invalid("enabled", "must be true or false")


def _next_run(s: dict[str, Any]) -> str | None:
    if not s["enabled"]:
        return None
    feature = CATALOGUE[s["utility"]][4]
    if feature is not None and not features.is_on(runtime.db(), feature):  # type: ignore[arg-type]
        return None
    hh, mm = map(int, s["time_of_day"].split(":"))
    now = datetime.now()
    for i in range(0, 62):
        day = (now + timedelta(days=i)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if day <= now:
            continue
        ok = day.day == s["day_of_month"] if s.get("day_of_month") else day.weekday() in s["days"]
        if ok:
            return day.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return None


def _schedule_shape(ctx: RequestContext, s: dict[str, Any]) -> Schedule:
    last_run, state, _ = _job_info(ctx, s["last_job_id"])
    out = copy.deepcopy(s)
    out.update(next_run=_next_run(s), last_run=last_run, last_state=state)
    return out  # type: ignore[return-value]


def list_schedules(ctx: RequestContext, utility: UtilityKey | None = None, cursor: str | None = None,
                   page_size: int | None = None) -> Page[Schedule]:
    rows = [_schedule_shape(ctx, s) for s in _schedules.values() if utility is None or s["utility"] == utility]
    rows.sort(key=lambda s: (s["next_run"] is None, s["next_run"] or "", s["schedule_id"]))
    return _page(rows, cursor, page_size)


def get_schedule(ctx: RequestContext, schedule_id: int) -> Schedule:
    if schedule_id not in _schedules:
        raise not_found("schedule", schedule_id)
    return _schedule_shape(ctx, _schedules[schedule_id])


def create_schedule(ctx: RequestContext, spec: ScheduleSpec) -> Schedule:
    if not isinstance(spec, dict):
        raise invalid("spec", "must be a dictionary")
    utility = spec.get("utility")
    _entry(utility)  # type: ignore[arg-type]
    if utility == "import_logs":
        raise invalid("utility", "Import logs has nothing to run")
    if not CATALOGUE[utility][5]:  # type: ignore[index]
        raise ServiceError(ErrorCode.CONFLICT, f"{CATALOGUE[utility][0]} is never scheduled; it is run by hand",  # type: ignore[index]
                           {"utility": utility})
    s = {"utility": utility, "options": _check_options(utility, spec.get("options")),  # type: ignore[arg-type]
         "time_of_day": spec.get("time_of_day"), "days": spec.get("days", []),
         "day_of_month": spec.get("day_of_month"), "enabled": spec.get("enabled", True)}
    _check_when(s)
    s["schedule_id"] = _next_id[0]
    s["last_job_id"] = None
    _next_id[0] += 1
    _schedules[s["schedule_id"]] = s
    return _schedule_shape(ctx, s)


def update_schedule(ctx: RequestContext, schedule_id: int, changes: ScheduleChange) -> Schedule:
    if schedule_id not in _schedules:
        raise not_found("schedule", schedule_id)
    if not isinstance(changes, dict):
        raise invalid("changes", "must be a dictionary")
    current = _schedules[schedule_id]
    for k in changes:
        if k not in ScheduleChange.__annotations__:
            raise invalid(k, "cannot be changed")
    new = {**current, **changes}
    if "options" in changes:
        new["options"] = _check_options(current["utility"], changes["options"])
    _check_when(new)
    _schedules[schedule_id] = new
    return _schedule_shape(ctx, new)


def delete_schedule(ctx: RequestContext, schedule_id: int) -> None:
    if _schedules.pop(schedule_id, None) is None:
        raise not_found("schedule", schedule_id)


def get_scheduler_status(ctx: RequestContext) -> SchedulerStatus:
    running = runtime.jobs().list_jobs(ctx, state="running", page_size=1)["items"]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"running": True, "last_seen": now, "running_job_id": running[0]["job_id"] if running else None,
            "waiting": [{"utility": "write_to_files", "count": 0}]}
