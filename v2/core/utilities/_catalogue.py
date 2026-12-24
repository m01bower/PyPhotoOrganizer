"""The utilities registry: every utility the window lists, and how Run now hands it to its owner.

What: one UtilityDef per utility, in the window's order. `start` calls the owner's public
start_ function (core.<owner>.service) and returns its job ID; `job_types` are the owner's
job types, so the last run of a utility is the owner's latest job of that type, wherever it
was started; `waiting` counts work waiting, for the start-up notice.
Why: utilities only hand over; the work and its rules stay with the module that owns them.
Outcome: adding a utility is one UtilityDef appended to CATALOGUE (plus its key in
service.UtilityKey, a contract change), nothing else in this module changes.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError

GROUPS = ("Import", "Archive maintenance", "Dates and places", "Export and backup", "Advanced")

Start = Callable[[RequestContext, dict[str, Any]], int]


@dataclass(frozen=True)
class UtilityDef:
    key: str
    name: str
    group: str
    owner: str
    description: str
    start: Start | None                       # None: a view with nothing to run (Import logs)
    options: tuple[str, ...] = ()             # option names the owner's start_ function takes
    job_types: tuple[str, ...] = ()           # the owner's job types: the utility's runs
    feature: str | None = None                # the optional feature it belongs to
    can_schedule: bool = True
    has_preview: bool = False
    waiting: Callable[[RequestContext], int] | None = None


# --- hand-overs to the owners ----------------------------------------------------------------

def _import(ctx: RequestContext, o: dict[str, Any]) -> int:
    """Run overnight (CC-004): the import request saved with the schedule."""
    import core.imports.service as imports
    return imports.start_import(ctx, o)  # type: ignore[arg-type]


def _watched_folders(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.imports.service as imports
    return imports.start_watched_folders(ctx, scheduled=ctx.source == "job")


def _check_archive(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.dates.service as dates
    return dates.start_check_archive(ctx, o.get("checks"))


def _edited_versions(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.checkout.service as checkout
    return checkout.start_find_edited_versions(ctx)


def _refresh_filter_albums(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.albums.service as albums
    return albums.start_refresh_filter_albums(ctx)


def _backup(ctx: RequestContext, o: dict[str, Any]) -> int:
    from core.shared import backup
    return backup.start_backup(ctx)


def _find_similar(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.similar.service as similar
    return similar.start_find_similar(ctx, **o)


def _rename(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.archive.service as archive
    return archive.start_rename_archive_files(ctx)


def _rotations(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.edits.service as edits
    return edits.start_apply_rotations(ctx, o.get("kinds", ["quarter_turns", "straighten"]), o.get("photo_ids"))


def _thumbnails(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.images.service as images
    return images.start_rebuild_thumbnails(ctx, **o)


def _purge_audit(ctx: RequestContext, o: dict[str, Any]) -> int:
    """Entries are exported before they are purged: the first Run now exports; once that export of
    the same cutoff has finished, Run now removes them (C13 start_purge_audit needs the export)."""
    import core.audit.service as audit
    from core.shared import runtime
    cutoff = o.get("cutoff")
    if not isinstance(cutoff, str):
        raise ServiceError(ErrorCode.INVALID_INPUT, "Purge audit history needs a cutoff date", {"field": "options"})
    rows = runtime.db().query(
        "SELECT e.id, e.result FROM Jobs e WHERE e.type = 'export_audit' AND e.state = 'succeeded' AND e.user_id = ? "
        "AND NOT EXISTS (SELECT 1 FROM Jobs p WHERE p.type = 'purge_audit' AND p.state = 'succeeded' "
        "AND json_extract(p.params, '$.export_job_id') = e.id) ORDER BY e.id DESC", (ctx.user_id,))
    for row in rows:
        if json.loads(row["result"] or "{}").get("cutoff") == cutoff:
            return audit.start_purge_audit(ctx, cutoff, row["id"])
    return audit.start_export_audit(ctx, cutoff)


def _write_scope(o: dict[str, Any]) -> dict[str, Any]:
    if "photo_ids" in o:
        return {"kind": "photo_ids", "photo_ids": o["photo_ids"]}
    if "filter_id" in o:
        return {"kind": "filter_id", "filter_id": o["filter_id"]}
    return {"kind": "pending"}


def _write(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.filewriter.service as filewriter
    return filewriter.start_write_to_files(ctx, _write_scope(o))  # type: ignore[arg-type]


def _writes_waiting(ctx: RequestContext) -> int:
    import core.filewriter.service as filewriter
    return int(filewriter.get_pending_writes_summary(ctx)["photos"])


def _locations(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.places.service as places
    return places.start_location_suggestions(ctx, **o)


def _exports(ctx: RequestContext, o: dict[str, Any]) -> int:
    import core.albumexport.service as albumexport
    return albumexport.start_refresh_all_exports(ctx)


# --- the registry, in the window's order -------------------------------------------------------

CATALOGUE: tuple[UtilityDef, ...] = (
    UtilityDef("import", "Import", "Import", "C1 Import",
               "Imports from the sources chosen in the Import window; Run overnight schedules it.",
               _import, ("sources", "originals", "skip_videos", "include_subfolders", "skip_folder_names", "min_file_size", "speed"), ("import",)),
    UtilityDef("watched_folders", "Watched folders", "Import", "C1 Import",
               "Brings in new photos from the folders you choose to watch, each with its own album, owner "
               "and approval choice.",
               _watched_folders, job_types=("auto_import",)),
    UtilityDef("import_logs", "Import logs", "Import", "C1 Import",
               "Every import's log and totals.", None, can_schedule=False),
    UtilityDef("check_archive", "Check my library", "Archive maintenance", "C3 Archive",
               "Checks that your files are safe, that your changes are in the files, that nothing is missing "
               "and that the counts agree. It only looks; where it finds something, Fix it mends what the app can.",
               _check_archive, ("checks",), ("check_archive",)),
    UtilityDef("find_edited_versions", "Find edited versions", "Archive maintenance", "L5 Export and check-out",
               "Photos edited on the iPhone or in Mylio that were imported before: where the edited picture is "
               "still where it came from, it becomes the photo's newest version. The original is kept too.",
               _edited_versions, (), ("find_edited_versions",)),
    UtilityDef("find_similar", "Find similar photos", "Archive maintenance", "L4 Similar photos",
               "Groups bursts and near-copies across the archive, a date range or a selection. Missing "
               "fingerprints are worked out first.",
               _find_similar, ("scope", "date_from", "date_to", "photo_ids"), ("find_similar",),
               feature="similar_photos"),
    UtilityDef("rename_archive_files", "Rename archive files", "Archive maintenance", "C3 Archive",
               "Gives every archived file a name from the current naming template. Runs in the background; "
               "it can be paused and carries on after a restart.",
               _rename, (), ("rename_archive_files",), has_preview=True),
    UtilityDef("rebuild_thumbnails", "Rebuild thumbnails", "Archive maintenance", "C7 Thumbnails and images",
               "Makes every thumbnail again.", _thumbnails, ("photo_ids",), ("rebuild_thumbnails",)),
    UtilityDef("purge_audit", "Purge audit history", "Archive maintenance", "C13 Change audit",
               "Exports audit entries older than a date to a file, then removes them. Manual only.",
               _purge_audit, ("cutoff",), ("export_audit", "purge_audit"), can_schedule=False, has_preview=True),
    UtilityDef("refresh_filter_albums", "Refresh filter albums", "Archive maintenance", "C9 Albums",
               "Works out filter albums again, for time-based filters such as last 30 days.",
               _refresh_filter_albums, job_types=("refresh_album",)),
    UtilityDef("write_to_files", "Write changes to files", "Dates and places", "C6 Write to files",
               "Writes dates, tags, ratings, places and edits waiting in the database into the files.",
               _write, ("photo_ids", "filter_id"), ("write_to_files",), feature="write_into_files",
               has_preview=True, waiting=_writes_waiting),
    UtilityDef("location_suggestions", "Location suggestions", "Dates and places", "L3 Map and locations",
               "Suggests positions from time neighbours, tracks and place words.",
               _locations, ("photo_ids",), ("place_photos",), feature="map_places"),
    UtilityDef("backup_database", "Back up the database", "Export and backup", "A1 Database",
               "Copies the database safely while the app runs.",
               _backup, job_types=("backup_database",)),
    UtilityDef("refresh_all_exports", "Refresh all exports", "Export and backup", "L1 Album export",
               "Refreshes every exported album. Manual only: the export folder is loaded by hand.",
               _exports, (), ("export_album", "rebuild_album"), can_schedule=False, has_preview=True),
    UtilityDef("apply_rotations", "Apply rotations", "Advanced", "C12 Edits",
               "WARNING: Makes a new copy of each photo with the turn drawn in. Most people never need this.",
               _rotations, ("kinds", "photo_ids"), ("apply_rotations",), has_preview=True),
)

BY_KEY: dict[str, UtilityDef] = {u.key: u for u in CATALOGUE}
