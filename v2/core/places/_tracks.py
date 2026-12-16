"""Location tracks: GPX files and phone location history, stored as points in UTC.

GPX: every <trkpt> (and <rtept>/<wpt>) with a time. Phone location history: Google Takeout's
Records.json ({"locations": [...]} with latitudeE7/longitudeE7 and timestamp or timestampMs), or
a plain list of {latitude, longitude, timestamp, accuracy}. Points without a time are skipped;
a track needs at least one point with a time. Tracks.source is 'file' for GPX, 'app' for history.
"""
from __future__ import annotations

import json
import sqlite3
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.shapes import Page
from core.db.connection import utc_now
from core.places import _common
from core.places.service import Track, TrackPoint
from core.shared import runtime
from core.shared.audit_route import record_change

MAX_BYTES = 50 * 1024 * 1024
Point = tuple[str, float, float, "float | None"]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_gpx(content: str) -> list[Point]:
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        raise invalid("content", "this is not a GPX document") from None
    if _local(root.tag) != "gpx":
        raise invalid("content", "this is not a GPX document")
    points = []
    for el in root.iter():
        if _local(el.tag) not in ("trkpt", "rtept", "wpt"):
            continue
        when = next((c.text for c in el if _local(c.tag) == "time" and c.text), None)
        if not when:
            continue
        try:
            lat, lon = float(el.attrib["lat"]), float(el.attrib["lon"])
            _common.check_latlon(lat, lon)
            points.append((_common.utc_text(_common.parse_time("time", when)), lat, lon, None))
        except (KeyError, ValueError, ServiceError):
            raise invalid("content", "a track point has no valid position or time") from None
    return points


def parse_history(content: str) -> list[Point]:
    try:
        data = json.loads(content)
        locations = data["locations"] if isinstance(data, dict) else data
        points = []
        for loc in locations:
            lat = loc["latitudeE7"] / 1e7 if "latitudeE7" in loc else float(loc["latitude"])
            lon = loc["longitudeE7"] / 1e7 if "longitudeE7" in loc else float(loc["longitude"])
            if "timestampMs" in loc:
                when = datetime.fromtimestamp(int(loc["timestampMs"]) / 1000, timezone.utc)
            else:
                when = _common.parse_time("timestamp", loc["timestamp"])
            _common.check_latlon(lat, lon)
            acc = loc.get("accuracy")
            points.append((_common.utc_text(when), float(lat), float(lon), float(acc) if _common.number(acc) else None))
        return points
    except (ValueError, KeyError, TypeError, AttributeError, ServiceError):
        raise invalid("content", "this is not phone location history") from None


def create(ctx: RequestContext, name: Any, content: Any, kind: Any) -> Track:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "a track needs a name")
    if kind not in ("gpx", "app"):
        raise invalid("kind", "must be gpx or app")
    if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_BYTES:
        raise invalid("content", "the track must be text of at most 50 MB")
    name = name.strip()
    points = sorted(parse_gpx(content) if kind == "gpx" else parse_history(content))
    if not points:
        raise invalid("content", "the track has no points with a time")
    source = "file" if kind == "gpx" else "app"

    def write(conn: sqlite3.Connection) -> int:
        if conn.execute("SELECT 1 FROM Tracks WHERE name = ?", (name,)).fetchone():
            raise ServiceError(ErrorCode.CONFLICT, f"a track named {name} exists", {"name": name})
        tid = int(conn.execute("INSERT INTO Tracks (source, name, point_count, starts, ends, added_timestamp) "
                               "VALUES (?, ?, ?, ?, ?, ?)",
                               (source, name, len(points), points[0][0], points[-1][0], utc_now())).lastrowid)
        conn.executemany("INSERT INTO TrackPoints (track_id, source, source_name, timestamp, latitude, longitude, "
                         "accuracy_m) VALUES (?, ?, ?, ?, ?, ?, ?)", [(tid, source, name, *p) for p in points])
        record_change(ctx, conn, "place", f"track:{tid}", "track", None,
                      {"name": name, "kind": kind, "points": len(points)})
        return tid
    tid = runtime.db().write(write)
    return _track(runtime.db().query_one("SELECT * FROM Tracks WHERE id = ?", (tid,)))


def _track(r: Any) -> Track:
    return {"name": r["name"], "kind": "gpx" if r["source"] == "file" else "app", "points": r["point_count"],
            "first": r["starts"], "last": r["ends"]}


def tracks(cursor: str | None, page_size: int | None) -> Page[Track]:
    rows = runtime.db().query("SELECT * FROM Tracks ORDER BY id DESC")
    got = _common.page(list(rows), lambda r: -r["id"], cursor, page_size)
    return {**got, "items": [_track(r) for r in got["items"]]}  # type: ignore[typeddict-item]


def points(date_from: Any, date_to: Any, cursor: str | None, page_size: int | None) -> Page[TrackPoint]:
    for field, v in (("date_from", date_from), ("date_to", date_to)):
        if v is None:
            raise invalid(field, "a time is needed")
    lo = _common.utc_text(_common.parse_time("date_from", date_from))
    hi = _common.utc_text(_common.parse_time("date_to", date_to))
    if lo > hi:
        raise invalid("date_from", "must not be after date_to")
    rows = runtime.db().query("SELECT p.id, p.timestamp, p.latitude, p.longitude, p.accuracy_m, "
                              "IFNULL(t.name, p.source_name) AS track_name FROM TrackPoints p "
                              "LEFT JOIN Tracks t ON t.id = p.track_id WHERE p.timestamp BETWEEN ? AND ? "
                              "ORDER BY p.timestamp, p.id", (lo, hi))
    got = _common.page(list(rows), lambda r: [r["timestamp"], r["id"]], cursor, page_size)
    return {**got, "items": [{"timestamp": r["timestamp"], "latitude": r["latitude"], "longitude": r["longitude"],  # type: ignore[typeddict-item]
                              "accuracy_m": r["accuracy_m"], "track_name": r["track_name"] or ""}
                             for r in got["items"]]}


def near(when_utc: str, window_s: float) -> tuple[Any, Any] | None:
    """The track points just before and just after a moment (UTC text), each within window_s, or None."""
    db = runtime.db()
    t = _common.parse_time("t", when_utc).timestamp()
    lo = _common.utc_text(datetime.fromtimestamp(t - window_s, timezone.utc))
    hi = _common.utc_text(datetime.fromtimestamp(t + window_s, timezone.utc))
    cols = "p.timestamp, p.latitude, p.longitude, IFNULL(t.name, p.source_name) AS track_name"
    join = "FROM TrackPoints p LEFT JOIN Tracks t ON t.id = p.track_id"
    before = db.query_one(f"SELECT {cols} {join} WHERE p.timestamp BETWEEN ? AND ? ORDER BY p.timestamp DESC "
                          "LIMIT 1", (lo, when_utc))
    after = db.query_one(f"SELECT {cols} {join} WHERE p.timestamp BETWEEN ? AND ? ORDER BY p.timestamp LIMIT 1",
                         (when_utc, hi))
    return (before, after) if before is not None and after is not None else None
