"""L7 job handlers, registered at engine start so an interrupted layout move resumes (CC-002)."""
from __future__ import annotations

import logging
from typing import Any

from core.storage import _find, _layout

_log = logging.getLogger(__name__)


def register(runner: Any) -> None:
    _layout.register(runner)
    try:                       # folders set up before the library's mark existed get it once (CC-083)
        _find.mark_unmarked()
    except Exception:          # noqa: BLE001 - start-up goes on; the next start tries again
        _log.exception("marking the library's folders failed")
