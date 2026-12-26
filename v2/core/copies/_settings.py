"""The photo filter's settings (Settings, Import page).

Stored in DatabaseMetadata.photo_filter as JSON holding only the values that
differ from the shipped defaults ({} = defaults, D-33); the camera override has
its own column, camera_overrides_size. Every change is audited as a setting.
A picture is measured by its long side (min_long_side: left out below it; ask_long_side: kept below it, but
asked about in Needs review, CC-101).
"""
from __future__ import annotations

import json
import sqlite3
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.db.connection import Database
from core.shared.audit_route import record_change

if TYPE_CHECKING:
    from core.copies.service import PhotoFilterChanges, PhotoFilterSettings

DEFAULTS: dict[str, Any] = {
    "enabled": True, "min_file_size": 20_480, "min_long_side": 400, "ask_long_side": 800, "max_width": 50_000,
    "max_height": 50_000, "smallest_square": 400, "require_exif": False,
    "excluded_name_patterns": ["favicon", "icon", "logo", "thumb", "button", "badge", "sprite"],
}
"""CC-101: the long side of a picture decides (a tall and a wide picture are measured alike); 20 KB smallest file.
A library that never changed a value has the default, so it gets these at once; values stored under the old
names (min_width, min_height) are no longer read."""
_INTS = ("min_file_size", "min_long_side", "ask_long_side", "max_width", "max_height", "smallest_square")
_BOOLS = ("enabled", "require_exif", "camera_overrides_size")


def _read(conn_or_db: Database | sqlite3.Connection) -> PhotoFilterSettings:
    sql = "SELECT photo_filter, camera_overrides_size FROM DatabaseMetadata WHERE id = 1"
    row = (conn_or_db.query_one(sql) if isinstance(conn_or_db, Database)
           else conn_or_db.execute(sql).fetchone())
    stored = json.loads(row["photo_filter"] or "{}")
    out = {k: stored.get(k, v) for k, v in DEFAULTS.items()}
    out["excluded_name_patterns"] = list(out["excluded_name_patterns"])
    out["camera_overrides_size"] = bool(row["camera_overrides_size"])
    return out  # type: ignore[return-value]


def get_settings(db: Database) -> PhotoFilterSettings:
    return _read(db)


def _checked(key: str, value: Any) -> Any:
    if key in _INTS:
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise invalid(key, "must be a whole number, 0 or more")
        return value
    if key in _BOOLS:
        if not isinstance(value, bool):
            raise invalid(key, "must be true or false")
        return value
    if key == "excluded_name_patterns":
        if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
            raise invalid(key, "must be a list of name parts, none empty")
        return list(dict.fromkeys(v.strip().lower() for v in value))
    raise invalid("changes", f"unknown setting {key}")


def update_settings(ctx: RequestContext, db: Database, changes: PhotoFilterChanges) -> PhotoFilterSettings:
    if not isinstance(changes, dict):
        raise invalid("changes", "must be an object")
    clean = {k: _checked(k, v) for k, v in changes.items()}

    def write(conn: sqlite3.Connection) -> PhotoFilterSettings:
        old = _read(conn)
        new = {**old, **clean}
        if new["min_long_side"] > max(new["max_width"], new["max_height"]):
            raise invalid("changes", "a minimum cannot be above its maximum")
        for key in clean:
            record_change(ctx, conn, "setting", "photo_filter", key, old[key], new[key])  # type: ignore[literal-required]
        stored = {k: new[k] for k in DEFAULTS if new[k] != DEFAULTS[k]}  # type: ignore[literal-required]
        conn.execute("UPDATE DatabaseMetadata SET photo_filter = ?, camera_overrides_size = ? WHERE id = 1",
                     (json.dumps(stored, sort_keys=True), int(new["camera_overrides_size"])))
        return new  # type: ignore[return-value]

    return db.write(write)
