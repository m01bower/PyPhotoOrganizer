"""C16's job handlers, registered by the engine at start (CC-002), so an interrupted
depth-map job resumes before anyone calls the module again."""
from __future__ import annotations

from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    from core.underwater import _fix, _model
    runner.register(_model.JOB_TYPE, _model.download)
    runner.register(_fix.DEPTH_JOB, _fix.depth_job, resumable=True)
