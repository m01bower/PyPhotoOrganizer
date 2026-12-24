"""Score weights and saved profiles (Spec 3, Step 5 Settings you can change; D-22).

What: the shipped default weights, defined here and nowhere else; checking a
set of weights; reading and saving them and the saved profiles in
DatabaseMetadata (score_weights '{}' means the shipped defaults).
Why: every number the scorer uses is a setting, stored per archive database.
Outcome: one place answers "which weights are in use".
"""
from __future__ import annotations

import copy
import json
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.dates.service import ScoreWeights
from core.shared import audit_route
from core.shared.runtime import db as runtime_db

RULES_VERSION = 4
"""The version of the scoring rules; every DateEvidence and FolderReliability row carries it. Photos still
waiting in Needs review that were scored under an older version are scored again at engine start.
2: the photo's own dates agree (CC-066). 3: doubts lower the score; a person's date saved in the file (CC-081).
4: the same clock time on 12 or more files in a folder is a stamped time on one day too; photos accepted
without a person under older rules are checked again once (CC-094)."""

STANDARD_NAME = "Standard"

DEFAULTS: ScoreWeights = {
    "standalone": {
        "person_confirmed": 100, "camera_exif": 90, "tool_exif": 90, "video_local_utc": 90, "video_alone": 80,
        "sibling_exif": 85,
        "gps": 80, "iptc": 75, "xmp": 70, "sidecar": 70, "partial_exif": 50, "filename_full": 50,
        "folder_day": 50, "folder_year_month": 45, "filename_year_month": 40, "typed_before_digital": 40,
        "folder_year": 35, "folder_year_range": 25, "sidecar_from_modified": 30, "os_copy_date": 10,
        "os_alone": 30,
    },
    "agree_max": 15, "disagree_max": 15, "copy_agree": 3, "filename_folder_agree": 5,
    "folder_reliability_swing": 5, "weak_agree_max": 15, "folder_disagree_max": 20, "after_disk_penalty": 20,
    "names_cap": 60, "auto_accept": 90, "level_2_min": 70, "level_3_min": 30, "digital_era_year": 1995,
    "needs_person_before": 1900,
}
"""The shipped defaults: the values tested on the four-library trial (Spec 3, Current rules)."""

_YEAR_KEYS = ("digital_era_year", "needs_person_before")


def defaults() -> ScoreWeights:
    return copy.deepcopy(DEFAULTS)


def check(weights: Any, field: str = "weights") -> ScoreWeights:
    """A validated copy of a full set of weights, or INVALID_INPUT."""
    if not isinstance(weights, dict) or set(weights) != set(DEFAULTS):
        raise invalid(field, "every weight must be given, and no others")
    st = weights["standalone"]
    if not isinstance(st, dict) or set(st) != set(DEFAULTS["standalone"]):
        raise invalid(f"{field}.standalone", "every source must be given, and no others")
    for k, v in st.items():
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 100:
            raise invalid(f"{field}.standalone.{k}", "must be a whole number from 0 to 100")
    for k, v in weights.items():
        if k == "standalone":
            continue
        if not isinstance(v, int) or isinstance(v, bool):
            raise invalid(f"{field}.{k}", "must be a whole number")
        if k in _YEAR_KEYS:
            if not 1800 <= v <= 2100:
                raise invalid(f"{field}.{k}", "must be a year from 1800 to 2100")
        elif not 0 <= v <= 100:
            raise invalid(f"{field}.{k}", "must be 0 to 100")
    if not weights["auto_accept"] > weights["level_2_min"] > weights["level_3_min"]:
        raise invalid(field, "level edges must be in order: auto_accept > level_2_min > level_3_min")
    return copy.deepcopy(weights)  # type: ignore[return-value]


def _from_stored(text: str | None) -> ScoreWeights:
    """Stored JSON over the defaults: '{}' (or a key left out) means the shipped value."""
    stored = json.loads(text or "{}")
    w = defaults()
    for k, v in stored.items():
        if k == "standalone" and isinstance(v, dict):
            w["standalone"].update({sk: sv for sk, sv in v.items() if sk in DEFAULTS["standalone"]})
        elif k in DEFAULTS:
            w[k] = v  # type: ignore[literal-required]
    return w


def _to_stored(w: ScoreWeights) -> str:
    return "{}" if w == DEFAULTS else json.dumps(w, sort_keys=True)


def current() -> ScoreWeights:
    row = runtime_db().query_one("SELECT score_weights FROM DatabaseMetadata WHERE id = 1")
    return _from_stored(row[0] if row else None)


def save(ctx: RequestContext, conn: sqlite3.Connection, new: ScoreWeights) -> bool:
    """Store new weights in the caller's transaction; False when they are already in use."""
    old = _from_stored(conn.execute("SELECT score_weights FROM DatabaseMetadata WHERE id = 1").fetchone()[0])
    if old == new:
        return False
    conn.execute("UPDATE DatabaseMetadata SET score_weights = ? WHERE id = 1", (_to_stored(new),))
    audit_route.record_change(ctx, conn, "setting", "score_weights", "score_weights", old, new)
    return True


# -- profiles -------------------------------------------------------------------


def stored_profiles(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    """The saved profiles ({name, weights}), the standard one not included."""
    sql = "SELECT score_profiles FROM DatabaseMetadata WHERE id = 1"
    row = conn.execute(sql).fetchone() if conn is not None else runtime_db().query_one(sql)
    out = []
    for p in json.loads(row[0] or "[]"):
        out.append({"name": p["name"], "weights": _from_stored(json.dumps(p.get("weights", {})))})
    return out


def save_profiles(ctx: RequestContext, conn: sqlite3.Connection, old: list[dict[str, Any]],
                  new: list[dict[str, Any]]) -> None:
    conn.execute("UPDATE DatabaseMetadata SET score_profiles = ? WHERE id = 1", (json.dumps(new, sort_keys=True),))
    audit_route.record_change(ctx, conn, "setting", "score_profiles", "score_profiles", old, new)
