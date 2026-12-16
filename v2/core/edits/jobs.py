"""C12 job handlers, registered at engine start so an interrupted Apply rotations job resumes (CC-002)."""
from __future__ import annotations

from typing import Any


def register(runner: Any) -> None:
    from core.edits import _rotations
    _rotations.register(runner)
