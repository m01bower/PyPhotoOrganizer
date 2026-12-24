"""What every L3 function shares: the feature check, input checks, paging, which photos are
live, a photo's grid cell, the neighbour settings and distances.

A photo is live when it has a PhotoIds and a PhotoFields row and is not in the delete vault
(a DeletedFiles row not restored).
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable, get_args

from core.contracts.errors import ErrorCode, invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import DateSource, Failure, Page, PhotoId, PhotoSummary
from core.shared import live, runtime
from core.shared.features import require_feature

MAX_IDS = 10_000
EARTH_M = 6_371_000.0
_DATE_SOURCES = set(get_args(DateSource))

IN_VAULT = "EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = {col} AND d.is_restored = 0)"
LIVE = ("EXISTS (SELECT 1 FROM PhotoFields f WHERE f.photo_id = {col}) AND NOT " + IN_VAULT
        + " AND {col} NOT IN (" + live.PAIRED_CLIPS + ")")   # a Live Photo's clip: its still is on the map (CC-075)
# The photo a MetadataEvidence or EventClues row (alias e) belongs to. Import writes these rows at step 2, before
# copies are grouped into photos, so their own photo_id stays empty; the staged file's photo_id (set when it
# was grouped) names the photo. Use with "LEFT JOIN ImportStaging s ON s.id = e.staging_id".
EVIDENCE_PHOTO = "COALESCE(e.photo_id, s.photo_id)"
OWN_GPS = ("(e.sidecar_id IS NULL OR EXISTS (SELECT 1 FROM Sidecars sc WHERE sc.id = e.sidecar_id "
           "AND sc.link_strength IN ('locked', 'probable') AND sc.is_stale = 0))")
"""CC-096: GPS that is the photo's own: read from its file, or from a sidecar firmly paired with it and not out of
date. A weakly paired or stale sidecar may be another photo's: its GPS is never approved by itself."""
POSITION_KEYS = ("latitude", "longitude", "precision", "method", "country", "region", "city", "saved_place_id")


def on() -> None:
    require_feature(runtime.db(), "map_places")


# -- input checks ----------------------------------------------------------
def number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def check_latlon(lat: Any, lon: Any) -> None:
    if not number(lat) or not -90 <= lat <= 90:
        raise invalid("latitude", "must be -90 to 90")
    if not number(lon) or not -180 <= lon <= 180:
        raise invalid("longitude", "must be -180 to 180")


def check_bounds(b: Any) -> tuple[float, float, float, float]:
    """(south, west, north, east); west may be greater than east across the date line."""
    try:
        s, w, n, e = b["south"], b["west"], b["north"], b["east"]
    except (KeyError, TypeError):
        raise invalid("bounds", "south, west, north and east are needed") from None
    check_latlon(s, w)
    check_latlon(n, e)
    if s > n:
        raise invalid("bounds", "south must not be above north")
    return float(s), float(w), float(n), float(e)


def check_ids(ids: Any, field: str = "photo_ids") -> list[Any]:
    """The items without repeats, in the order given. INVALID_INPUT for an empty or too long list."""
    if not isinstance(ids, list) or not ids:
        raise invalid(field, "at least one is needed")
    if len(ids) > MAX_IDS:
        raise invalid(field, f"at most {MAX_IDS} per call")
    return list(dict.fromkeys(i if isinstance(i, int) and not isinstance(i, bool) else str(i) for i in ids))


def parse_time(field: str, value: Any) -> datetime:
    """An ISO 8601 date or time; a date or a time without zone is taken as UTC."""
    try:
        t = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (ValueError, AttributeError, TypeError):
        raise invalid(field, "must be an ISO 8601 date or time") from None
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t


def utc_text(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def failure(item: Any, code: ErrorCode, reason: str) -> Failure:
    return {"id": item, "code": str(code), "reason": reason}


# -- paging ----------------------------------------------------------------
def page(items: list[Any], key: Callable[[Any], Any], cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    """One page of items already sorted by key; the cursor holds the last key sent (keyset paging)."""
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    start = 0
    if pos is not None:
        if "k" not in pos:
            raise invalid("cursor", "this cursor is not from this list")
        last = _tupled(pos["k"])
        start = next((i for i, it in enumerate(items) if _tupled(json.loads(json.dumps(key(it)))) > last),
                     len(items))
    chunk = items[start:start + size]
    more = start + size < len(items)
    return {"items": chunk, "next_cursor": encode_cursor({"k": key(chunk[-1])}) if more and chunk else "",
            "total": len(items)}


def _tupled(v: Any) -> Any:
    return tuple(_tupled(x) for x in v) if isinstance(v, list) else v


# -- photos ----------------------------------------------------------------
def live_photos(conn: sqlite3.Connection | None, ids: list[Any]) -> set[int]:
    wanted = [p for p in ids if isinstance(p, int)]
    run = (conn or runtime.db().connection()).execute
    found: set[int] = set()
    for i in range(0, len(wanted), 500):
        chunk = wanted[i:i + 500]
        found |= {r[0] for r in run(f"SELECT p.photo_id FROM PhotoIds p WHERE p.photo_id IN "
                                    f"({','.join('?' * len(chunk))}) AND {LIVE.format(col='p.photo_id')}", chunk)}
    return found


def summaries(ids: list[int]) -> list[PhotoSummary]:
    """Grid cells for the photos, in the order given."""
    db = runtime.db()
    return live.decorate(db.connection(), [_summary(db.connection(), pid) for pid in ids])


def _summary(conn: sqlite3.Connection, pid: PhotoId) -> PhotoSummary:
    cur = conn.execute("SELECT * FROM UniquePhotos u WHERE u.photo_id = ? AND NOT EXISTS (SELECT 1 FROM UniquePhotos "
                       "r WHERE r.revised_photo = u.file_hash) ORDER BY u.rowid DESC LIMIT 1", (pid,)).fetchone()
    f = conn.execute("SELECT media_kind, taken_local, taken_utc_offset FROM PhotoFields WHERE photo_id = ?",
                     (pid,)).fetchone()
    marks = conn.execute("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (pid,)).fetchone()
    flags = {r[0] for r in conn.execute("SELECT action_type FROM TriageActions WHERE photo_id = ? "
                                        "AND unmarked_timestamp IS NULL", (pid,))}
    review = conn.execute("SELECT review_status FROM UnreliableDates WHERE photo_id = ? ORDER BY id DESC LIMIT 1",
                          (pid,)).fetchone()
    version = conn.execute("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,)).fetchone()
    taken = None
    if f is not None and f["taken_local"]:
        value = f["taken_local"]
        precision = (cur["date_precision"] if cur is not None else None) or \
            ("time" if "T" in value else {4: "year", 7: "month"}.get(len(value), "day"))
        source = cur["date_source"] if cur is not None and cur["date_source"] in _DATE_SOURCES else "camera"
        taken = {"value": value, "precision": precision, "source": source}
        if f["taken_utc_offset"]:
            taken["utc_offset"] = f["taken_utc_offset"]
    name = (cur["relative_path"] or cur["file_name"] or "").replace("\\", "/").rsplit("/", 1)[-1] if cur else ""
    return {  # type: ignore[typeddict-item]
        "photo_id": pid, "file_name": name, "media_kind": (f["media_kind"] if f is not None else None) or "photo",
        "taken": taken, "rating": marks["rating"] if marks else 0,
        "colour_label": marks["color_label"] if marks else None,
        "favourite": "favorite" in flags, "red_x": "delete" in flags,
        "review_status": review[0] if review else None,
        "date_level": cur["date_level"] if cur is not None else None,
        "stage": "archived" if cur is not None else "queued",
        "thumbnail_version": version[0] if version else 1,
        "file_hash": cur["file_hash"] if cur is not None else "",
    }


def query_ids(ctx: Any, query: dict | None) -> list[int] | None:
    """The photo IDs a filter finds (C8), or None for the whole archive."""
    if query is None:
        return None
    import core.filters.service as filters
    out: list[int] = []
    cursor: str | None = None
    while True:
        got = filters.list_photos(ctx, query, cursor=cursor, page_size=1000)  # type: ignore[arg-type]
        out += [p["photo_id"] for p in got["items"]]
        cursor = got["next_cursor"]
        if not cursor:
            return out


# -- settings and geometry -------------------------------------------------
def neighbour_settings() -> tuple[int, int]:
    """(window in minutes, distance in metres) from the archive settings."""
    row = runtime.db().query_one("SELECT neighbour_window_minutes, neighbour_distance_m FROM DatabaseMetadata "
                                 "ORDER BY id LIMIT 1")
    return (int(row[0]), int(row[1])) if row else (120, 100)


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_M * math.asin(math.sqrt(min(1.0, a)))


def inside(bounds: tuple[float, float, float, float], lat: float, lon: float) -> bool:
    s, w, n, e = bounds
    if not s <= lat <= n:
        return False
    return w <= lon <= e if w <= e else (lon >= w or lon <= e)


def position_of(row: sqlite3.Row | None) -> dict[str, Any] | None:
    """A PhotoGPS row as the audit records a position."""
    return None if row is None else {k: row[k] for k in POSITION_KEYS}
