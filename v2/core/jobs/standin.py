"""A2 Jobs stand-in: jobs are real in every mode (the runner is a shared part),
so the stand-in calls the same runner."""
from __future__ import annotations

from core.contracts.context import RequestContext
from core.contracts.shapes import JobId, JobState, JobStatus, Page
from core.shared import runtime


def get_job(ctx: RequestContext, job_id: JobId) -> JobStatus:
    return runtime.jobs().get_job(ctx, job_id)


def list_jobs(ctx: RequestContext, state: JobState | None = None, job_type: str | None = None,
              cursor: str | None = None, page_size: int | None = None) -> Page[JobStatus]:
    return runtime.jobs().list_jobs(ctx, state=state, job_type=job_type, cursor=cursor, page_size=page_size)


def cancel_job(ctx: RequestContext, job_id: JobId) -> JobStatus:
    return runtime.jobs().cancel_job(ctx, job_id)


def pause_job(ctx: RequestContext, job_id: JobId) -> JobStatus:
    return runtime.jobs().pause_job(ctx, job_id)


def resume_job(ctx: RequestContext, job_id: JobId) -> JobStatus:
    return runtime.jobs().resume_job(ctx, job_id)
