"""L1's job handlers, registered by the engine at start (CC-002)."""
from __future__ import annotations

from core.albumexport import _run
from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    """export_album and rebuild_album resume from the album they had reached (Refresh is safe to repeat)."""
    runner.register(_run.JOB_REFRESH, _run.handler, resumable=True)
    runner.register(_run.JOB_REBUILD, _run.handler, resumable=True)
