"""Job handlers of C3, registered at engine start so an interrupted check resumes."""
from __future__ import annotations

from core.dates import _check
from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    _check.register(runner)
