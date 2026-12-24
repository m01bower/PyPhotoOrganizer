"""Voice typing's job handler (CC-092), registered by the engine at start (CC-002)."""
from __future__ import annotations

from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    from core.voice import _model
    runner.register(_model.JOB_TYPE, _model.download)
