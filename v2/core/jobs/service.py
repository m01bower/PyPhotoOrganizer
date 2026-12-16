"""A2 Jobs: the contract for following and controlling long work.

What: every start_ function in every module returns a job ID; these
functions report on that job and pause, resume or cancel it.
Why: import, writes to files, rebuilds and purges run in the background; a
window, a server page or a phone shows their progress the same way
(Spec 5, Changes; Spec 3, Jobs).
Outcome: one place to follow every job, whichever module started it.
"""
from __future__ import annotations

from core.contracts.context import RequestContext
from core.contracts.shapes import JobId, JobState, JobStatus, Page
from core.shared import runtime
from core.shared.runtime import contract


@contract
def get_job(ctx: RequestContext, job_id: JobId) -> JobStatus:
    """One job's state, progress and result.

    Errors: NOT_FOUND (no such job, or another user's).
    """
    return runtime.jobs().get_job(ctx, job_id)


@contract
def list_jobs(ctx: RequestContext, state: JobState | None = None, job_type: str | None = None,
              cursor: str | None = None, page_size: int | None = None) -> Page[JobStatus]:
    """Jobs, newest first, optionally only one state or type.

    Errors: INVALID_INPUT (bad cursor or page size).
    """
    return runtime.jobs().list_jobs(ctx, state=state, job_type=job_type, cursor=cursor, page_size=page_size)


@contract
def cancel_job(ctx: RequestContext, job_id: JobId) -> JobStatus:
    """Stop a job. A queued or paused job stops at once; a running one after its current batch,
    keeping everything already saved.

    Errors: NOT_FOUND, CONFLICT (already finished).
    """
    return runtime.jobs().cancel_job(ctx, job_id)


@contract
def pause_job(ctx: RequestContext, job_id: JobId) -> JobStatus:
    """Pause a running job that can resume (import, write to files, rename archive files, ...).

    Errors: NOT_FOUND, CONFLICT (not running, or this kind of job cannot pause).
    """
    return runtime.jobs().pause_job(ctx, job_id)


@contract
def resume_job(ctx: RequestContext, job_id: JobId) -> JobStatus:
    """Continue a paused job, or one interrupted by a restart, from where it stopped.

    Errors: NOT_FOUND, CONFLICT (not paused or interrupted).
    """
    return runtime.jobs().resume_job(ctx, job_id)
