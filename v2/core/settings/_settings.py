"""The Features page switches and the general archive settings (Spec 3, Features page; D-16, D-20, D-22).

What: read and change enabled_features and the DatabaseMetadata columns no
other module owns.
Why: every module asks core.shared.features whether its feature is on, so the
switches live in the one settings row; each setting is saved as it is changed.
Outcome: every change is recorded through the audit route (target setting,
target_id "archive", field = the setting, or "feature:<name>" for a switch) in
the same transaction; a value a setting already has is not a change.

Rules:
- Switching review_before_archive also sets auto_approve_level (0 on, 5 off, D-16).
- Switching date_names also sets enable_file_rename, which mirrors it (D-20).
- Core parts have no switch; naming one is INVALID_INPUT, like an unknown name.
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.shared import audit_route, runtime
from core.shared.features import ALL_FEATURES

if TYPE_CHECKING:
    from core.settings.service import ArchiveSettings, ArchiveSettingsChange, FeatureInfo

TARGET = "archive"
NAMES: dict[str, tuple[str, str | None]] = {
    "review_before_archive": ("Review before archive", None),
    "date_names": ("Date-based file names", None),
    "similar_photos": ("Similar photos", None),
    "map_places": ("Map and places", None),
    "holidays": ("Holidays", None),
    "ratings_labels": ("Ratings and colour labels", None),
    "tags": ("Tags", None),
    "underwater_fix": ("Underwater fix", "Downloads a 100 MB depth model the first time it is used"),
    "write_into_files": ("Write changes into files", None),
    "google_photos_export": ("Google Photos export", "Needs a Google account under Accounts"),
}
CORE_PARTS = {"import", "duplicate_detection", "date_review", "archive", "albums", "delete_vault",
              "sidecar_conflict_check", "metadata_merge"}
# Columns other than enabled_features that follow a switch: (column, value when on, value when off).
MIRRORS = {"review_before_archive": ("auto_approve_level", 0, 5), "date_names": ("enable_file_rename", 1, 0)}

BOOLS = ("map_download_detail", "map_online_detail", "rotate_pixels", "new_album_export_default")
INTS = {"neighbour_window_minutes": (60, 1440), "neighbour_distance_m": (20, 1000)}
COLUMNS = ("organization_template", *BOOLS, *INTS, "album_copies_mode")
COPIES_MODES = ("live", "snapshot")
PLACEHOLDERS = {"YYYY", "MM", "DD", "year", "month", "day", "month_name", "month_sname", "day_name", "day_sname"}


# -- features ----------------------------------------------------------------------


def _enabled(conn: Any) -> list[str]:
    return list(json.loads(conn.execute("SELECT enabled_features FROM DatabaseMetadata WHERE id = 1").fetchone()[0]))


def get_features() -> list[FeatureInfo]:
    on = set(_enabled(runtime.db().connection()))
    return [{"feature": f, "on": f in on, "name": NAMES[f][0], "note": NAMES[f][1]}  # type: ignore[misc]
            for f in ALL_FEATURES]


def set_feature(ctx: RequestContext, feature: Any, on: Any) -> list[FeatureInfo]:
    if not isinstance(feature, str) or feature in CORE_PARTS:
        raise invalid("feature", f"{feature} is a core part and is always on")
    if feature not in ALL_FEATURES:
        raise invalid("feature", f"unknown feature {feature}")
    if not isinstance(on, bool):
        raise invalid("on", "must be true or false")

    def change(conn: sqlite3.Connection) -> None:
        enabled = _enabled(conn)
        was = feature in enabled
        if was != on:
            new = [f for f in ALL_FEATURES if (f in enabled and f != feature) or (f == feature and on)]
            conn.execute("UPDATE DatabaseMetadata SET enabled_features = ? WHERE id = 1", (json.dumps(new),))
            audit_route.record_change(ctx, conn, "setting", TARGET, f"feature:{feature}", was, on)
        if feature in MIRRORS:
            column, when_on, when_off = MIRRORS[feature]
            old = conn.execute(f"SELECT {column} FROM DatabaseMetadata WHERE id = 1").fetchone()[0]
            value = when_on if on else when_off
            if old != value:
                conn.execute(f"UPDATE DatabaseMetadata SET {column} = ? WHERE id = 1", (value,))
                audit_route.record_change(ctx, conn, "setting", TARGET, column, old, value)
    runtime.db().write(change)
    return get_features()


# -- archive settings ----------------------------------------------------------------


def _read(conn: Any) -> dict[str, Any]:
    row = conn.execute(f"SELECT {', '.join(COLUMNS)} FROM DatabaseMetadata WHERE id = 1").fetchone()
    out = dict(zip(COLUMNS, row))
    for k in BOOLS:
        out[k] = bool(out[k])
    return out


def get_archive_settings() -> ArchiveSettings:
    return _read(runtime.db().connection())  # type: ignore[return-value]


def _check_template(t: Any) -> str:
    if not isinstance(t, str) or not t.strip():
        raise invalid("organization_template", "a template is needed")
    t = t.strip()
    names = set(re.findall(r"\{([^}]*)\}", t))
    if not names <= PLACEHOLDERS:
        raise invalid("organization_template", f"unknown placeholder {sorted(names - PLACEHOLDERS)[0]}")
    if not names & {"YYYY", "year"}:
        raise invalid("organization_template", "the template must start from the year")
    if t.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", t) or \
            any(p in ("", ".", "..") for p in re.split(r"[\\/]", t)):
        raise invalid("organization_template", "the template must be a relative folder pattern")
    return t


def _check(key: str, value: Any) -> Any:
    if key not in COLUMNS:
        raise invalid(key, "unknown setting")
    if key in BOOLS and not isinstance(value, bool):
        raise invalid(key, "must be true or false")
    if key in INTS:
        lo, hi = INTS[key]
        if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
            raise invalid(key, f"must be {lo} to {hi}")
    if key == "album_copies_mode" and value not in COPIES_MODES:
        raise invalid(key, "must be live or snapshot")
    if key == "organization_template":
        return _check_template(value)
    return value


def update_archive_settings(ctx: RequestContext, changes: ArchiveSettingsChange) -> ArchiveSettings:
    if not isinstance(changes, dict):
        raise invalid("changes", "must be a dictionary")
    new = {k: _check(k, v) for k, v in changes.items()}

    def change(conn: sqlite3.Connection) -> None:
        current = _read(conn)
        diff = {k: v for k, v in new.items() if current[k] != v}
        if not diff:
            return
        conn.execute(f"UPDATE DatabaseMetadata SET {', '.join(f'{k} = ?' for k in diff)} WHERE id = 1",
                     [int(v) if isinstance(v, bool) else v for v in diff.values()])
        for k, v in diff.items():
            audit_route.record_change(ctx, conn, "setting", TARGET, k, current[k], v)
    runtime.db().write(change)
    return get_archive_settings()
