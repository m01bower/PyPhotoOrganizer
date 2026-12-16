"""C9's job handlers, registered by the engine at start (CC-002)."""
from __future__ import annotations

from core.albums import _refresh
from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    """refresh_album resumes from the next album it had not done."""
    runner.register(_refresh.JOB_TYPE, _refresh.handler, resumable=True)
