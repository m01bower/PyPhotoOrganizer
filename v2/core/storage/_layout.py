"""Move into standard layout (Spec 3: Migrated archives and Move into standard layout).

What: find the archive files that are not in the folder the archive folder
pattern gives them (organization_template: year/month/day by default, or the
chosen layout or own pattern, as filing uses), preview them, and move
them as a pausable job.
Why: a migrated archive keeps its old folder tree (month names and so on) until
the operator chooses to move it.
Outcome: the move is done by the archive's own refile call
(archive.run_refile_photos), which moves each file within its disk under a free
name (never overwriting), updates its relative path and records the change
through the audit route with this job's ID, so the run's moves can be found
again in ChangeLog.

Rules:
- Only current revisions in the archive folders are considered: not files
  waiting in _Import, not photos in the delete vault (as the archive's refile).
- UniquePhotos belongs to the archive: this module only reads it.
- Undoing a run reads that run's moves back from ChangeLog and hands each
  photo's first folder to archive.run_move_archive_files (a pure folder move:
  a file the run renamed keeps its new name). The undo is a job of the same
  type with params {"undo_of": job_id}; a run is undone once.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import core.archive.service as archive
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.contracts.shapes import JobId
from core.shared import folder_pattern, runtime, storage
from core.shared.jobs import ACTIVE_STATES, JobHandle

if TYPE_CHECKING:
    from core.storage.service import LayoutPreview

JOB_TYPE = "move_into_standard_layout"
BATCH = 100
SAMPLE = 20
_PRECISION_LEN = {"year": 4, "month": 7, "day": 10}

# The same rows archive.run_refile_photos works on.
_CURRENT = ("SELECT u.photo_id, u.file_name, u.root_id, u.relative_path, u.create_datetime, u.date_precision "
            "FROM UniquePhotos u WHERE u.relative_path IS NOT NULL AND u.root_id IS NOT NULL "
            "AND substr(u.relative_path, 1, 8) != '_Import/' "
            "AND NOT EXISTS (SELECT 1 FROM UniquePhotos v WHERE v.revised_photo = u.file_hash) "
            "AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.file_hash = u.file_hash "
            "AND COALESCE(d.is_restored, 0) = 0) ORDER BY u.root_id, u.relative_path")


def _layout() -> str | None:
    """The archive folder pattern (Settings › General › Archive folders)."""
    row = runtime.db().query_one("SELECT organization_template FROM DatabaseMetadata WHERE id = 1")
    return (row[0] if row else None) or None


def number_folder(create_datetime: str | None, precision: str | None, layout: str | None) -> str:
    """The folder of a date at its precision under the folder pattern: 2019/06/14, 1987/08/00, 0000/00/00,
    2019/06-Jun/14, 2019 ... (the same folder filing gives)."""
    raw = (create_datetime or "").strip()
    date, _, time = raw.replace(" ", "T").partition("T")
    date = date.replace(":", "-")
    n = _PRECISION_LEN.get(precision or "")
    value = date[:n] if n else (f"{date}T{time}" if time else date)
    return folder_pattern.date_folder(value or None, layout)


def _to_move() -> Iterator[tuple[Any, str]]:
    """Each archive file outside its number folder, with the folder it belongs in."""
    layout = _layout()
    for r in runtime.db().query(_CURRENT):
        folder = number_folder(r["create_datetime"], r["date_precision"], layout)
        if r["relative_path"].rpartition("/")[0] != folder:
            yield r, folder


def preview(ctx: RequestContext) -> LayoutPreview:
    todo = list(_to_move())
    total = runtime.db().query_one(f"SELECT COUNT(*) FROM ({_CURRENT})")[0]
    sample = [{"photo_id": r["photo_id"], "file_name": r["relative_path"].rpartition("/")[2],
               "old_folder": r["relative_path"].rpartition("/")[0], "new_folder": folder}
              for r, folder in todo[:SAMPLE]]
    return {"files_to_move": len(todo), "files_in_place": total - len(todo),
            "roots": sorted({r["root_id"] for r, _ in todo}), "sample": sample}  # type: ignore[typeddict-item]


def _check_located(root_ids: set[int]) -> None:
    db = runtime.db()
    for rid in sorted(root_ids):
        storage.root_location(db, rid)        # PRECONDITION_FAILED when this machine has no location


def _check_not_running(ctx: RequestContext) -> None:
    jobs = runtime.jobs()
    for state in ACTIVE_STATES:
        active = jobs.list_jobs(ctx, state=state, job_type=JOB_TYPE, page_size=1)["items"]
        if active:
            raise ServiceError(ErrorCode.CONFLICT, "a layout move is already running",
                               {"job_id": active[0]["job_id"]})


def _move_job(handle: JobHandle) -> dict[str, Any]:
    cp = handle.checkpoint or {}
    changed, failed = int(cp.get("changed", 0)), list(cp.get("failed", []))
    done_ids = {f["id"] for f in failed}
    photo_ids = [r["photo_id"] for r, _ in _to_move() if r["photo_id"] not in done_ids]
    total = changed + len(failed) + len(photo_ids)
    for start in range(0, len(photo_ids), BATCH):
        if handle.should_stop():
            break
        result = archive.run_refile_photos(handle.ctx, photo_ids[start:start + BATCH])
        changed += result["changed"]
        failed += result["failed"]
        handle.save_checkpoint({"changed": changed, "failed": failed})
        handle.progress(changed + len(failed), total)
    return {"changed": changed, "failed": failed}


def register(runner: Any) -> None:
    runner.register(JOB_TYPE, lambda h: _undo_job(h) if h.params.get("undo_of") else _move_job(h), resumable=True)


def start(ctx: RequestContext) -> JobId:
    _check_located({r["root_id"] for r, _ in _to_move()})
    _check_not_running(ctx)
    register(runtime.jobs())
    return runtime.jobs().submit(ctx, JOB_TYPE, {})


def _moves_of(job_id: int) -> list[dict[str, Any]]:
    """Each photo the run moved, with the folder it was in before the run (its first move's old path)."""
    first: dict[int, str] = {}
    for r in runtime.db().query("SELECT target_id, old_value FROM ChangeLog WHERE job_id = ? AND target_type = 'photo' "
                                "AND field = 'relative_path' AND undoes_change_id IS NULL ORDER BY id", (job_id,)):
        first.setdefault(int(r["target_id"]), json.loads(r["old_value"]))
    return [{"photo_id": pid, "folder": rel.rpartition("/")[0]} for pid, rel in first.items()]


def _undo_job(handle: JobHandle) -> dict[str, Any]:
    moves = _moves_of(handle.params["undo_of"])
    cp = handle.checkpoint or {"next": 0, "changed": 0, "failed": []}
    while cp["next"] < len(moves):
        if handle.should_stop():
            break
        result = archive.run_move_archive_files(handle.ctx, moves[cp["next"]:cp["next"] + BATCH])
        cp["changed"] += result["changed"]
        cp["failed"] += result["failed"]
        cp["next"] += BATCH
        handle.save_checkpoint(cp)
        handle.progress(min(cp["next"], len(moves)), len(moves))
    return {"changed": cp["changed"], "failed": cp["failed"]}


def undo(ctx: RequestContext, job_id: JobId) -> JobId:
    job = runtime.jobs().get_job(ctx, job_id)              # NOT_FOUND
    if job["type"] != JOB_TYPE or job["state"] != "succeeded":
        raise ServiceError(ErrorCode.CONFLICT, "only a finished layout move can be undone", {"job_id": job_id})
    if runtime.db().query_one("SELECT 1 FROM Jobs WHERE type = ? AND json_extract(params, '$.undo_of') = ? "
                              "AND state NOT IN ('failed', 'cancelled')", (JOB_TYPE, job_id)) is not None:
        raise ServiceError(ErrorCode.CONFLICT, "that layout move has already been undone", {"job_id": job_id})
    ids = [m["photo_id"] for m in _moves_of(job_id)]
    if ids:
        marks = ",".join("?" * len(ids))
        _check_located({r[0] for r in runtime.db().query(
            f"SELECT DISTINCT root_id FROM UniquePhotos WHERE photo_id IN ({marks}) AND root_id IS NOT NULL", ids)})
    _check_not_running(ctx)
    register(runtime.jobs())
    return runtime.jobs().submit(ctx, JOB_TYPE, {"undo_of": job_id})   # the same job type, run backwards
