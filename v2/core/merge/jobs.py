"""C4 at engine start: the stars, labels, tags and favourites photos imported earlier had in their files
(core/merge/_imported.py catch_up), given to them once by one job, prepare_library (CC-089).

Why a job: it shows its progress, goes on after a stop or a kill from its checkpoint, and its result is what
the screens tell the person once ("Your library is ready. 13 photos have their stars back."). Looking at
photos never waits for it. While it runs no photo file is written; when it ends, the one list of files to
write is made (runtime.library_ready)."""
from __future__ import annotations

from typing import Any

JOB_TYPE = "prepare_library"


def register(runner: Any) -> None:
    runner.register(JOB_TYPE, _run, resumable=True)


def start_catch_up() -> int | None:
    """Go on with the job a stop interrupted, or start one when some photo may need it. None: nothing to do."""
    from core.contracts.context import RequestContext
    from core.merge import _imported
    from core.shared import runtime
    db, ctx = runtime.db(), RequestContext.new("job")
    left = db.query_one("SELECT id FROM Jobs WHERE type = ? AND state IN ('interrupted', 'queued', 'paused') "
                        "ORDER BY id DESC LIMIT 1", (JOB_TYPE,))
    if left is not None:
        db.write(lambda c: c.execute("UPDATE Jobs SET state = 'interrupted' WHERE id = ?", (left[0],)))
        runtime.jobs().resume_job(ctx, left[0])
        return int(left[0])
    if not _imported.candidates(db.connection()):
        return None
    return runtime.jobs().submit(ctx, JOB_TYPE, {})


def _run(handle: Any) -> dict[str, Any]:
    from core.merge import _imported
    from core.shared import runtime
    ended = False
    try:
        so_far = handle.checkpoint

        def step(done: int, total: int, out: dict[str, Any]) -> bool:
            handle.save_checkpoint(out)
            handle.progress(done, total)
            if runtime.stopping():
                handle.interrupt()
            return not handle.should_stop()
        out = _imported.catch_up(step=step, so_far=so_far)
        lost = len(_imported.lost_marks())
        ended = True
        runtime.library_ready(handle.job_id)              # the one list of files to write
        return {**{k: v for k, v in out.items() if k != "looked"}, "lost_marks": lost, "waits_for_run_now": _left()}
    finally:
        if not ended and not runtime.stopping():
            runtime.library_ready(handle.job_id)


def _left() -> int:
    """Photos whose changes wait for Run now or the schedule, because together they are a large batch (Spec 3)."""
    import core.filewriter.service as filewriter
    from core.contracts.context import RequestContext
    from core.shared import runtime
    ctx = RequestContext.new("job")
    writing = runtime.jobs().list_jobs(ctx, job_type="write_to_files", page_size=1)["items"]
    if writing and writing[0]["state"] in ("queued", "running"):
        return 0
    return int(filewriter.get_pending_writes_summary(ctx)["photos"])
