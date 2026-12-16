"""C13's job handlers (export_audit, purge_audit), registered at engine start (CC-002)."""
from __future__ import annotations

from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    from core.audit import _purge
    _purge.register(runner)
