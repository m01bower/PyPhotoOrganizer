"""C12 at engine start: job handlers registered so an interrupted Apply rotations job resumes (CC-002), and
the one-time HEIC orientation correction (_heif_fix)."""
from __future__ import annotations

from typing import Any


def register(runner: Any) -> None:
    from core.edits import _heif_fix, _rotations
    _rotations.register(runner)
    _heif_fix.correct_at_start()
