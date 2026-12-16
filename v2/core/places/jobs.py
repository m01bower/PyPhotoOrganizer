"""L3's job handlers, registered by the engine at start (CC-002): working out location
suggestions (resumable from its checkpoint) and downloading a map area."""
from __future__ import annotations

from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    from core.places import _areas, _suggest
    runner.register(_suggest.JOB_TYPE, _suggest.run, resumable=True)
    runner.register(_areas.JOB_TYPE, _areas.download)
