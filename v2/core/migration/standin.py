"""L9 stand-in: a migration that reads nothing.

It accepts any existing file whose name ends in .db as a version 1 database
and gives it fixed sample counts. A file name containing "blocked" has an
unfinished crash recovery and two uploads waiting, so it shows blockers and
start_migration refuses it. Reports are kept in module state.
"""
from __future__ import annotations

import copy
import os
import re
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import JobId
from core.migration.service import MigrationCheck, MigrationReport
from core.shared import fakes, runtime
from core.shared.jobs import JobHandle

TABLES: list[tuple[str, int, str]] = [
    ("UniquePhotos", 38_412, "copy_with_photo_ids"), ("AlbumPhotos", 2_140, "convert_paths"),
    ("Albums", 14, "convert_paths"), ("SourceDirectories", 9, "convert_paths"),
    ("UnreliableDates", 1_877, "convert_paths"), ("DeletedFiles", 312, "convert_paths"),
    ("DatabaseMetadata", 1, "convert_paths"), ("ImportSession", 61, "copy"),
    ("FileProcessingLog", 52_008, "copy"), ("DuplicateMapping", 4_410, "copy"), ("SavedQueries", 6, "rebuilt"),
    ("TriageActions", 230, "copy"), ("FileRenameHistory", 812, "copy"), ("PendingOperations", 0, "must_be_empty"),
    ("CloudUploadQueue", 0, "must_be_empty"), ("ThumbnailCache", 38_000, "rebuilt"), ("HashCache", 51_220, "rebuilt"),
    ("FavoritesArchive", 1, "dropped"),
]
BLOCKER_TEXT = {"PendingOperations": "Finish the crash recovery in today's app first",
                "CloudUploadQueue": "Let today's app finish its cloud uploads first"}

_reports: dict[int, dict[str, Any]] = {}


def _reset() -> None:
    _reports.clear()


fakes.on_reset(_reset)


def _check(old_database: str) -> MigrationCheck:
    if not isinstance(old_database, str) or not (old_database.startswith("/")
                                                 or re.match(r"^[A-Za-z]:[\\/]", old_database)):
        raise invalid("old_database", "choose the database file (an absolute place on disk)")
    if not os.path.exists(old_database):
        raise not_found("database file", os.path.basename(old_database))
    name = os.path.basename(old_database)
    if not name.endswith(".db"):
        raise invalid("old_database", "this is not a PyPhotoOrganizer 2.x database")
    blocked = "blocked" in name
    tables = [{"table": t, "rows": (1 if blocked and t == "PendingOperations" else 2 if blocked and
                                    t == "CloudUploadQueue" else n), "action": a} for t, n, a in TABLES]
    blockers = [{"table": t["table"], "rows": t["rows"], "message": BLOCKER_TEXT[t["table"]]}
                for t in tables if t["action"] == "must_be_empty" and t["rows"]]
    return {"old_database_name": name, "old_schema_version": 11, "photos": 38_412, "revision_chains": 37_950,
            "tables": tables, "blockers": blockers, "can_start": not blockers}  # type: ignore[typeddict-item]


def preview_migration(ctx: RequestContext, old_database: str) -> MigrationCheck:
    return _check(old_database)


def _handler(h: JobHandle) -> dict[str, Any]:
    report = _reports.setdefault(h.job_id, {"old_database_name": h.params["name"], "tables": [], "sample_files": [],
                                              "archive_read": None})
    for t in h.params["tables"]:
        new = 0 if t["action"] in ("rebuilt", "dropped") else t["rows"]
        report["tables"].append({"table": t["table"], "old_rows": t["rows"], "new_rows": new,
                                 "action": t["action"], "matches": True})
    report["sample_files"] = [{"photo_id": pid, "root_id": 1, "relative_path": f"2019/06/{pid:04d}.jpg", "found": True}
                              for pid in range(1, 101)]
    report["archive_read"] = {"files": 38_412, "failed": 3, "with_camera": 35_102, "with_size": 37_890,
                              "levels": [30_120, 4_210, 1_904, 388, 1_330], "to_review": 3_416, "filed_elsewhere": 212,
                              "kept_dates": 457}
    return {"changed": len(report["tables"]), "failed": [], "ok": True}


def start_migration(ctx: RequestContext, old_database: str) -> JobId:
    check = _check(old_database)
    if check["blockers"]:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "the old database has unfinished work",
                           {"tables": [b["table"] for b in check["blockers"]]})
    for jid in _reports:
        if runtime.jobs().get_job(ctx, jid)["state"] in ("queued", "running", "paused", "cancelling"):
            raise ServiceError(ErrorCode.CONFLICT, "a migration is already running", {"job_id": jid})
    runtime.jobs().register("migration", _handler)
    job_id = runtime.jobs().submit(ctx, "migration", {"tables": check["tables"],
                                                       "name": check["old_database_name"]})
    _reports.setdefault(job_id, {"old_database_name": check["old_database_name"], "tables": [], "sample_files": [],
                                 "archive_read": None})
    return job_id


def get_migration_report(ctx: RequestContext, job_id: JobId | None = None) -> MigrationReport:
    if job_id is None:
        if not _reports:
            raise not_found("migration", "latest")
        job_id = max(_reports)
    if job_id not in _reports:
        raise not_found("migration", job_id)
    job = runtime.jobs().get_job(ctx, job_id)
    r = copy.deepcopy(_reports[job_id])
    done = job["state"] == "succeeded"
    return {"job_id": job_id, "state": job["state"], "finished": job["finished"], **r,  # type: ignore[typeddict-item]
            "ok": done and all(t["matches"] for t in r["tables"]) and all(s["found"] for s in r["sample_files"])}
