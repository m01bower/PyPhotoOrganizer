"""L9's job handler, registered at engine start so an interrupted migration resumes from its checkpoint (CC-002)."""
from __future__ import annotations

from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    from core.migration import _run
    runner.register(_run.JOB_TYPE, _run.run, resumable=True)
