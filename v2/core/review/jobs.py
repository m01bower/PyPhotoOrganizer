"""C11's job handlers, registered at engine start (CC-002): the time_shift job."""
from __future__ import annotations

from typing import Any


def register(runner: Any) -> None:
    from core.review import _decide
    _decide.register(runner)
