"""The choices each computer's screens keep: theme, text size, tool bar, sidebar, folds and the like (CC-087).

What: a small file, screen_choices.json, in this computer's settings folder (beside its machine ID, as
the map files and the depth model), holding the screens' own names and values as text.
Why: the choices belong to the computer, not to the library (D-22), and were kept only in the browser's
storage. That storage belongs to the engine's address, and the engine takes a free port at each start, so
every choice was lost at every restart.
Outcome: the web layer hands the file to the page before it draws (api/app.py, /screen-choices.js), and the
screens send each change here. Nothing is in the database, and nothing goes through the audit route.

Rules:
- A file that is missing or cannot be read is no choices: the screens use their standards.
- The file is replaced whole, through a temporary file, so a stop half way never leaves half a file.
- A server many people's devices reach keeps none of them: each device has its own browser storage there,
  whose address does not change.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.shared import storage

FILE = "screen_choices.json"
MAX_CHOICES = 5000
MAX_VALUE = 20_000
_NAME = re.compile(r"pyphoto\.[A-Za-z0-9._-]{1,100}")
_lock = threading.Lock()


def path() -> Path:
    machine = Path(os.environ.get(storage.MACHINE_ID_ENV) or storage.app_settings_dir() / "machine_id")
    return machine.parent / FILE


def saved() -> dict[str, str] | None:
    """The kept choices; None when none were ever kept here (or the file cannot be read)."""
    try:
        found = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict):
        return None
    return {k: v for k, v in found.items() if _NAME.fullmatch(k) and isinstance(v, str)}


def check(changes: Any) -> dict[str, str | None]:
    if not isinstance(changes, dict):
        raise invalid("changes", "must be a dictionary")
    for name, value in changes.items():
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise invalid("changes", "each name starts with pyphoto. and has only letters, digits, dots and dashes")
        if value is not None and (not isinstance(value, str) or len(value) > MAX_VALUE):
            raise invalid("changes", f"{name}: the value must be text of at most {MAX_VALUE} characters")
    return changes


def _this_computer(ctx: RequestContext) -> None:
    if ctx.source == "web":
        raise ServiceError(ErrorCode.NOT_AVAILABLE, "each device keeps its own choices when the app runs on a server", {})


def get(ctx: RequestContext) -> dict[str, str]:
    _this_computer(ctx)
    return saved() or {}


def update(ctx: RequestContext, changes: Any) -> dict[str, str]:
    _this_computer(ctx)
    check(changes)
    with _lock:
        now = saved() or {}
        for name, value in changes.items():
            if value is None:
                now.pop(name, None)
            else:
                now[name] = value
        if len(now) > MAX_CHOICES:
            raise invalid("changes", f"at most {MAX_CHOICES} choices are kept")
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(".part")
        part.write_text(json.dumps(now, indent=0, sort_keys=True), encoding="utf-8")
        os.replace(part, target)
        return now
