"""The similar-photo settings: DatabaseMetadata similar_on_import, similar_time_window and
similar_threshold (L4 owns these columns; C4's duplicate rules show the same time window, D-35).
Every change is audited as a setting."""
from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.shared import runtime
from core.shared.audit_route import record_change
from core.similar._common import settings_row

if TYPE_CHECKING:
    from core.similar.service import SimilarSettings, SimilarSettingsChange

WINDOWS = (2, 10, 60, 120, 600)   # seconds; 2 and 10 minutes added for 4.0 testing (CC-093)
_COLUMNS = {"on_import": "similar_on_import", "time_window_seconds": "similar_time_window",
            "threshold_bits": "similar_threshold"}


def _shape(row: sqlite3.Row) -> SimilarSettings:
    return {"on_import": bool(row[0]), "time_window_seconds": row[1], "threshold_bits": row[2]}  # type: ignore[typeddict-item]


def get() -> SimilarSettings:
    return _shape(settings_row())


def _check(key: str, v: Any) -> int:
    if key == "on_import":
        if not isinstance(v, bool):
            raise invalid(key, "must be true or false")
    elif key == "time_window_seconds":
        if isinstance(v, bool) or v not in WINDOWS:
            raise invalid(key, "must be 2, 10 or 60 seconds, or 2 or 10 minutes")
    elif key == "threshold_bits":
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 64:
            raise invalid(key, "must be 0 to 64")
    else:
        raise invalid(key, "unknown setting")
    return int(v)


def update(ctx: RequestContext, changes: SimilarSettingsChange) -> SimilarSettings:
    if not isinstance(changes, dict):
        raise invalid("changes", "must be an object")
    clean = {k: _check(k, v) for k, v in changes.items()}

    def write(conn: sqlite3.Connection) -> SimilarSettings:
        old = _shape(settings_row(conn))
        for key, value in clean.items():
            new = bool(value) if key == "on_import" else value
            if record_change(ctx, conn, "setting", "similar_photos", key, old[key], new) is not None:  # type: ignore[literal-required]
                conn.execute(f"UPDATE DatabaseMetadata SET {_COLUMNS[key]} = ? WHERE id = 1", (value,))
        return _shape(settings_row(conn))

    return runtime.db().write(write)
