"""L8 stand-in: features and archive settings kept in the test database's
DatabaseMetadata row, so every other module's feature check
(core.shared.features) sees the switches. Writes no audit rows.
"""
from __future__ import annotations

import json
import re
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.contracts.shapes import Feature
from core.settings.service import ArchiveSettings, ArchiveSettingsChange, FeatureInfo
from core.shared import runtime
from core.shared.features import ALL_FEATURES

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
BOOLS = ("map_download_detail", "map_online_detail", "rotate_pixels", "new_album_export_default")
INTS = {"neighbour_window_minutes": (60, 1440), "neighbour_distance_m": (20, 1000)}
PLACEHOLDERS = {"YYYY", "MM", "DD", "year", "month", "day", "month_name", "month_sname", "day_name", "day_sname"}


def _enabled() -> list[str]:
    row = runtime.db().query_one("SELECT enabled_features FROM DatabaseMetadata WHERE id = 1")
    return json.loads(row[0])


def get_features(ctx: RequestContext) -> list[FeatureInfo]:
    on = set(_enabled())
    return [{"feature": f, "on": f in on, "name": NAMES[f][0], "note": NAMES[f][1]}  # type: ignore[typeddict-item]
            for f in ALL_FEATURES]


def set_feature(ctx: RequestContext, feature: Feature, on: bool) -> list[FeatureInfo]:
    if feature in CORE_PARTS:
        raise invalid("feature", f"{feature} is a core part and is always on")
    if feature not in ALL_FEATURES:
        raise invalid("feature", f"unknown feature {feature}")
    if not isinstance(on, bool):
        raise invalid("on", "must be true or false")
    enabled = _enabled()
    if (feature in enabled) != on:
        enabled = [f for f in ALL_FEATURES if (f in enabled and f != feature) or (f == feature and on)]
        sets, args = "enabled_features = ?", [json.dumps(enabled)]
        if feature == "review_before_archive":
            sets += ", auto_approve_level = ?"
            args.append(0 if on else 5)
        runtime.db().write(lambda c: c.execute(f"UPDATE DatabaseMetadata SET {sets} WHERE id = 1", args))
    return get_features(ctx)


def get_archive_settings(ctx: RequestContext) -> ArchiveSettings:
    row = runtime.db().query_one(
        "SELECT organization_template, map_download_detail, map_online_detail, neighbour_window_minutes, "
        "neighbour_distance_m, rotate_pixels, new_album_export_default, album_copies_mode "
        "FROM DatabaseMetadata WHERE id = 1")
    out: dict[str, Any] = dict(row)
    for k in BOOLS:
        out[k] = bool(out[k])
    return out  # type: ignore[return-value]


def _check_template(t: Any) -> None:
    if not isinstance(t, str) or not t.strip():
        raise invalid("organization_template", "a template is needed")
    names = set(re.findall(r"\{([^}]*)\}", t))
    if not names <= PLACEHOLDERS:
        raise invalid("organization_template", f"unknown placeholder {sorted(names - PLACEHOLDERS)[0]}")
    if not names & {"YYYY", "year"}:
        raise invalid("organization_template", "the template must start from the year")
    if t.startswith("/") or re.match(r"^[A-Za-z]:", t) or ".." in t.split("/"):
        raise invalid("organization_template", "the template must be a relative folder pattern")


def update_archive_settings(ctx: RequestContext, changes: ArchiveSettingsChange) -> ArchiveSettings:
    if not isinstance(changes, dict):
        raise invalid("changes", "must be a dictionary")
    allowed = set(ArchiveSettings.__annotations__)
    for key, value in changes.items():
        if key not in allowed:
            raise invalid(key, "unknown setting")
        if key in BOOLS and not isinstance(value, bool):
            raise invalid(key, "must be true or false")
        if key in INTS:
            lo, hi = INTS[key]
            if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
                raise invalid(key, f"must be {lo} to {hi}")
        if key == "album_copies_mode" and value not in ("live", "snapshot"):
            raise invalid(key, "must be live or snapshot")
        if key == "organization_template":
            _check_template(value)
    current = get_archive_settings(ctx)
    diff = {k: v for k, v in changes.items() if current[k] != v}  # type: ignore[literal-required]
    if diff:
        sets = ", ".join(f"{k} = ?" for k in diff)
        args = [int(v) if isinstance(v, bool) else v for v in diff.values()]
        runtime.db().write(lambda c: c.execute(f"UPDATE DatabaseMetadata SET {sets} WHERE id = 1", args))
    return get_archive_settings(ctx)
