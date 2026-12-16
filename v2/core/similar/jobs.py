"""L4's job handler, registered by the engine at start (CC-002): Find similar photos. It writes
only derived data and is safe to run again, so an interrupted run resumes by starting over."""
from __future__ import annotations

from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    from core.similar import _find
    runner.register(_find.JOB_TYPE, _find.run, resumable=True)
