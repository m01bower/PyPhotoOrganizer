"""C6 at engine start: the tidy of ExifTool's leftovers (the write job registers itself when started).

What: a temporary file ExifTool left beside an archive file when the app was stopped in the middle of a
write ("<name>_exiftool_tmp") is removed, when the archive file itself is there and still the one
recorded (core/filewriter/_job.py tidy_leftovers). Nothing else is touched.
"""
from __future__ import annotations

import logging
from typing import Any

from core.filewriter import _job

_log = logging.getLogger(__name__)


def register(runner: Any) -> None:
    try:
        removed = _job.tidy_leftovers()
        if removed:
            _log.info("removed %d temporary files ExifTool left beside archive files", len(removed))
    except Exception:  # noqa: BLE001 - start-up goes on; the next start tries again
        _log.exception("tidying ExifTool's temporary files failed")
