"""L7 job handlers, registered at engine start so an interrupted layout move resumes (CC-002)."""
from __future__ import annotations

from typing import Any

from core.storage import _layout


def register(runner: Any) -> None:
    _layout.register(runner)
