"""L5's job handlers, registered by the engine at start (CC-002): export (with check-out) and check-in,
both resumable from their checkpoints."""
from __future__ import annotations

from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    from core.checkout import _checkin, _edited, _export
    runner.register(_edited.JOB_TYPE, _edited.run)
    runner.register(_export.JOB_TYPE, _export.run, resumable=True)
    runner.register(_checkin.JOB_TYPE, _checkin.run, resumable=True)
