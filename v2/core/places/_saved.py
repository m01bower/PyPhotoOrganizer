"""Saved places (NH house, Nerja house): a name, a spot and a radius, recorded as target 'place'.

Photos placed with a saved place keep their position when the place is moved or deleted;
deleting it only clears their link to it (their method stays saved_place).
"""
from __future__ import annotations

import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import Page
from core.places import _common
from core.places.service import SavedPlace
from core.shared import runtime
from core.shared.audit_route import record_change

KEYS = ("name", "latitude", "longitude", "radius_m")
STANDARD_RADIUS_M = 100.0


def _row(conn: sqlite3.Connection, place_id: Any) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM SavedPlaces WHERE id = ?", (place_id,)).fetchone() \
        if isinstance(place_id, int) and not isinstance(place_id, bool) else None
    if row is None:
        raise not_found("saved place", place_id)
    return row


def _shape(conn: sqlite3.Connection, r: sqlite3.Row) -> SavedPlace:
    n = conn.execute("SELECT COUNT(*) FROM PhotoGPS WHERE saved_place_id = ? AND status = 'approved'",
                     (r["id"],)).fetchone()[0]
    return {"place_id": r["id"], "name": r["name"], "latitude": r["latitude"], "longitude": r["longitude"],
            "radius_m": r["radius_m"], "photo_count": n}


def _check(conn: sqlite3.Connection, spec: Any, place_id: int | None) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise invalid("spec", "must be a dictionary")
    unknown = set(spec) - set(KEYS)
    if unknown:
        raise invalid(sorted(unknown)[0], "unknown key")
    out: dict[str, Any] = {}
    if "name" in spec:
        if not isinstance(spec["name"], str) or not spec["name"].strip():
            raise invalid("name", "a saved place needs a name")
        out["name"] = spec["name"].strip()
        if conn.execute("SELECT 1 FROM SavedPlaces WHERE name = ? AND id IS NOT ?", (out["name"], place_id)).fetchone():
            raise ServiceError(ErrorCode.CONFLICT, f"a saved place named {out['name']} exists", {"name": out["name"]})
    for k in ("latitude", "longitude"):
        if k in spec:
            if not _common.number(spec[k]):
                raise invalid(k, "must be a number")
            out[k] = float(spec[k])
    _common.check_latlon(out.get("latitude", 0.0), out.get("longitude", 0.0))
    if "radius_m" in spec:
        if not _common.number(spec["radius_m"]) or spec["radius_m"] <= 0:
            raise invalid("radius_m", "must be above 0")
        out["radius_m"] = float(spec["radius_m"])
    return out


def listed(cursor: str | None, page_size: int | None) -> Page[SavedPlace]:
    conn = runtime.db().connection()
    rows = [_shape(conn, r) for r in conn.execute("SELECT * FROM SavedPlaces")]
    rows.sort(key=lambda p: [p["name"].lower(), p["place_id"]])
    return _common.page(rows, lambda p: [p["name"].lower(), p["place_id"]], cursor, page_size)


def create(ctx: RequestContext, spec: Any) -> SavedPlace:
    for key in ("name", "latitude", "longitude"):
        if not isinstance(spec, dict) or key not in spec:
            raise invalid(key, "is needed")

    def write(conn: sqlite3.Connection) -> SavedPlace:
        new = {"radius_m": STANDARD_RADIUS_M, **_check(conn, spec, None)}
        pid = int(conn.execute("INSERT INTO SavedPlaces (name, latitude, longitude, radius_m) VALUES (?, ?, ?, ?)",
                               tuple(new[k] for k in KEYS)).lastrowid)
        record_change(ctx, conn, "place", pid, "saved_place", None, new)
        return _shape(conn, _row(conn, pid))
    return runtime.db().write(write)


def update(ctx: RequestContext, place_id: Any, changes: Any) -> SavedPlace:
    def write(conn: sqlite3.Connection) -> SavedPlace:
        row = _row(conn, place_id)
        new = _check(conn, changes, row["id"])
        for k, v in new.items():
            if record_change(ctx, conn, "place", row["id"], k, row[k], v) is not None:
                conn.execute(f"UPDATE SavedPlaces SET {k} = ? WHERE id = ?", (v, row["id"]))
        return _shape(conn, _row(conn, row["id"]))
    return runtime.db().write(write)


def delete(ctx: RequestContext, place_id: Any) -> None:
    def write(conn: sqlite3.Connection) -> None:
        row = _row(conn, place_id)
        conn.execute("UPDATE PhotoGPS SET saved_place_id = NULL WHERE saved_place_id = ?", (row["id"],))
        conn.execute("DELETE FROM SavedPlaces WHERE id = ?", (row["id"],))
        record_change(ctx, conn, "place", row["id"], "saved_place", {k: row[k] for k in KEYS}, None)
    runtime.db().write(write)
