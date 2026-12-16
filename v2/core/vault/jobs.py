"""The delete vault's job handler (purge_vault), registered at engine start (CC-002)."""
from __future__ import annotations

from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    from core.vault import _purge
    _purge.register(runner)
