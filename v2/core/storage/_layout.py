"""Move into standard layout (Spec 3: Migrated archives and Move into standard layout).

What: find the archive files that are not in their number folder (year/month/day,
or year/month when organization_template has no day), preview them, and move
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
- Undoing a run needs an archive call that moves a photo back to a given
  folder; it does not exist yet (requested from the architect).
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import core.archive.service as archive
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.contracts.shapes import JobId
from core.shared import runtime, storage
from core.shared.jobs import ACTIVE_STATES, JobHandle
from core.shared.runtime import NotBuilt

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


def _month_layout() -> bool:
    row = runtime.db().query_one("SELECT organization_template FROM DatabaseMetadata WHERE id = 1")
    t = (row[0] if row else "") or ""
    t = t.lower()
    return not ("{dd}" in t or "{day}" in t) and ("{mm}" in t or "{month}" in t)


def number_folder(create_datetime: str | None, precision: str | None, month_layout: bool) -> str:
    """The number folder of a date at its precision: 2019/06/14, 1987/08/00, 0000/00/00 (or year/month)."""
    raw = (create_datetime or "").strip()
    date = raw.replace(" ", "T").partition("T")[0].replace(":", "-")
    n = _PRECISION_LEN.get(precision or "")
    if n:
        date = date[:n]
    ymd = [p for p in date.split("-") if p]
    y, m, d = (ymd + ["00", "00"])[:3] if ymd else ["0000", "00", "00"]
    parts = [y.zfill(4), m.zfill(2)] + ([] if month_layout else [d.zfill(2)])
    return "/".join(parts)


def _to_move() -> Iterator[tuple[Any, str]]:
    """Each archive file outside its number folder, with the folder it belongs in."""
    month = _month_layout()
    for r in runtime.db().query(_CURRENT):
        folder = number_folder(r["create_datetime"], r["date_precision"], month)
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
    runner.register(JOB_TYPE, _move_job, resumable=True)


def start(ctx: RequestContext) -> JobId:
    _check_located({r["root_id"] for r, _ in _to_move()})
    _check_not_running(ctx)
    register(runtime.jobs())
    return runtime.jobs().submit(ctx, JOB_TYPE, {})


def undo(ctx: RequestContext, job_id: JobId) -> JobId:
    job = runtime.jobs().get_job(ctx, job_id)              # NOT_FOUND
    if job["type"] != JOB_TYPE or job["state"] != "succeeded":
        raise ServiceError(ErrorCode.CONFLICT, "only a finished layout move can be undone", {"job_id": job_id})
    raise NotBuilt("undo_move_into_standard_layout (needs an archive call that moves a photo to a given folder)")
