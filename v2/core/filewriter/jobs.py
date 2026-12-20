"""C6 at engine start: the tidy of ExifTool's leftovers, and the write of a few changes still waiting.

What: a temporary file ExifTool left beside an archive file when the app was stopped in the middle of a
write ("<name>_exiftool_tmp") is removed, when the archive file itself is there and still the one
recorded (core/filewriter/_job.py tidy_leftovers). Nothing else is touched. The write job is registered
here, so one interrupted by a stop goes on. catch_up_small_writes: when the app was stopped before a small
change was written, it is written now; a big batch waits for Run now or the schedule, as always.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from core.filewriter import _job

_log = logging.getLogger(__name__)


def hold_writes() -> None:
    """No file is written while the library is being made ready (CC-089); catch_up_small_writes ends it."""
    _job.hold()


def catch_up_small_writes(job_id: int | None = None) -> int | None:
    """Write the changes waiting in at most immediate_write_limit photos (videos wait for the batch job), in one
    list made when every catch-up has ended. More wait for Run now or the schedule; what a person changed
    meanwhile is written all the same. A write job the stop cut off (Run now) first goes on where it was.
    Returns the job, or None when nothing waits, many do, writing is off or a write job is active."""
    from core.contracts.context import RequestContext
    from core.filewriter import _pending
    from core.shared import runtime
    from core.shared.features import is_on
    db = runtime.db()
    ids = [r["photo_id"] for r in _pending.pending_rows(db, None) if r["media_kind"] != "video"]
    if len(ids) > _pending.immediate_limit(db) or not is_on(db, "write_into_files"):
        ids = []
    ctx = RequestContext.new("job")
    go_on = _job.interrupted(db) if is_on(db, "write_into_files") else None
    if go_on is not None:                 # a Run now the stop cut off goes on by itself (CC-084); the rest follows it
        runtime.jobs().resume_job(ctx, go_on)
    return _job.release(replace(ctx, job_id=job_id), db, ids) or go_on


def register(runner: Any) -> None:
    _job.forget_late()
    _job.forget_queued()
    runner.register(_job.JOB_TYPE, _job._run, resumable=True)
    runner.on_ended(_job.job_ended)
    try:
        removed = _job.tidy_leftovers()
        if removed:
            _log.info("removed %d temporary files ExifTool left beside archive files", len(removed))
    except Exception:  # noqa: BLE001 - start-up goes on; the next start tries again
        _log.exception("tidying ExifTool's temporary files failed")
