"""The map: bubbles per grid cell, the photos in an area, the year bar.

Approved positions with coordinates are grouped into cells in the database (one query, on the
coordinates index); area-only positions are drawn at their place's middle (offline lookup) and
added to the cell they fall in. A cell is a quarter of a 256-pixel map tile at the zoom, so
bubbles split as the map zooms in. Photos in the delete vault are never shown.
"""
from __future__ import annotations

import json
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.contracts.shapes import Page, PhotoSummary
from core.places import _common, _names
from core.places.service import MapBubble, MapSummary
from core.shared import runtime

PRECISIONS = ("exact", "estimated", "area", "operator")
_APPROVED = ("FROM PhotoGPS g JOIN PhotoFields f ON f.photo_id = g.photo_id WHERE g.status = 'approved' "
             f"AND NOT {_common.IN_VAULT.format(col='g.photo_id')}")


def _scope(ids: list[int] | None, year: int | None) -> tuple[str, list[Any]]:
    sql, params = "", []
    if year is not None:
        if not isinstance(year, int) or isinstance(year, bool):
            raise invalid("year", "must be a year")
        sql += " AND substr(f.taken_local, 1, 4) = ?"
        params.append(f"{year:04d}")
    if ids is not None:
        sql += " AND g.photo_id IN (SELECT value FROM json_each(?))"
        params.append(json.dumps(ids))
    return sql, params


def _box(b: tuple[float, float, float, float]) -> tuple[str, list[Any]]:
    s, w, n, e = b
    lon = "g.longitude BETWEEN ? AND ?" if w <= e else "(g.longitude >= ? OR g.longitude <= ?)"
    return f" AND g.latitude BETWEEN ? AND ? AND {lon}", [s, n, w, e]


def _area_places(bounds: tuple[float, float, float, float], scope: tuple[str, list[Any]]) -> list[tuple[float, float, Any]]:
    """Area-only positions inside the bounds, drawn at their place's middle: (lat, lon, row) per photo."""
    out = []
    rows = runtime.db().query(f"SELECT g.photo_id, g.precision, g.country, g.region, g.city, f.taken_local {_APPROVED} "
                              f"AND g.latitude IS NULL{scope[0]}", scope[1])
    middles: dict[tuple[Any, Any, Any], tuple[float, float] | None] = {}
    for r in rows:
        key = (r["country"], r["region"], r["city"])
        if key not in middles:
            middles[key] = _names.middle(*key)
        at = middles[key]
        if at is not None and _common.inside(bounds, *at):
            out.append((at[0], at[1], r))
    return out


def bubbles(ctx: RequestContext, bounds: Any, zoom: Any, query: dict | None, year: int | None,
            cursor: str | None, page_size: int | None) -> Page[MapBubble]:
    b = _common.check_bounds(bounds)
    if not isinstance(zoom, int) or isinstance(zoom, bool) or not 0 <= zoom <= 22:
        raise invalid("zoom", "must be 0 to 22")
    scope = _scope(_common.query_ids(ctx, query), year)
    cell = 360.0 / (2 ** zoom) / 4
    box = _box(b)
    counts = ", ".join(f"SUM(g.precision = '{p}')" for p in PRECISIONS)
    cells: dict[tuple[int, int], list[Any]] = {}
    for r in runtime.db().query(
            f"SELECT CAST((g.latitude + 90) / ? AS INTEGER) AS i, CAST((g.longitude + 180) / ? AS INTEGER) AS j, "
            f"COUNT(*), SUM(g.latitude), SUM(g.longitude), MIN(g.photo_id), {counts} {_APPROVED}{box[0]}{scope[0]} "
            "GROUP BY i, j", [cell, cell, *box[1], *scope[1]]):
        cells[(r[0], r[1])] = [r[2], r[3], r[4], r[5], *r[6:10]]
    for lat, lon, r in _area_places(b, scope):
        c = cells.setdefault((int((lat + 90) // cell), int((lon + 180) // cell)), [0, 0.0, 0.0, r[0], 0, 0, 0, 0])
        c[0] += 1
        c[1] += lat
        c[2] += lon
        c[3] = min(c[3], r[0])
        c[4 + PRECISIONS.index(r[1])] += 1
    out: list[MapBubble] = []
    for (i, j), (n, la, lo, first, *by) in sorted(cells.items()):
        out.append({"latitude": la / n, "longitude": lo / n, "count": n, "photo_id": first if n == 1 else None,
                    "bounds": {"south": max(-90.0, i * cell - 90), "west": max(-180.0, j * cell - 180),
                               "north": min(90.0, (i + 1) * cell - 90), "east": min(180.0, (j + 1) * cell - 180)},
                    "precision": dict(zip(PRECISIONS, by))})  # type: ignore[typeddict-item]
    return _common.page(out, lambda x: [x["bounds"]["south"], x["bounds"]["west"]], cursor, page_size)


def _in_view(ctx: RequestContext, bounds: Any, query: dict | None, year: int | None) -> list[tuple[int, str | None]]:
    """(photo ID, taken) of every photo with an approved position in the area, oldest first."""
    b = _common.check_bounds(bounds)
    scope = _scope(_common.query_ids(ctx, query), year)
    box = _box(b)
    found = {r[0]: r[1] for r in runtime.db().query(
        f"SELECT g.photo_id, f.taken_local {_APPROVED}{box[0]}{scope[0]}", [*box[1], *scope[1]])}
    for _, _, r in _area_places(b, scope):
        found[r["photo_id"]] = r["taken_local"]
    return sorted(found.items(), key=_order)


def _order(item: tuple[int, str | None]) -> list[Any]:
    return [item[1] is None, item[1] or "", item[0]]


def photos(ctx: RequestContext, bounds: Any, query: dict | None, year: int | None, cursor: str | None,
           page_size: int | None) -> Page[PhotoSummary]:
    got = _common.page(_in_view(ctx, bounds, query, year), _order, cursor, page_size)
    return {**got, "items": _common.summaries([pid for pid, _ in got["items"]])}  # type: ignore[typeddict-item]


def summary(ctx: RequestContext, bounds: Any, query: dict | None) -> MapSummary:
    view = _in_view(ctx, bounds, query, None)
    years: dict[int, int] = {}
    for _, taken in view:
        if taken and taken[:4].isdigit():
            years[int(taken[:4])] = years.get(int(taken[:4]), 0) + 1
    ids = _common.query_ids(ctx, query)
    scope = " AND p.photo_id IN (SELECT value FROM json_each(?))" if ids is not None else ""
    row = runtime.db().query_one(
        f"SELECT COUNT(*) FROM PhotoIds p WHERE {_common.LIVE.format(col='p.photo_id')} AND NOT EXISTS "
        f"(SELECT 1 FROM PhotoGPS g WHERE g.photo_id = p.photo_id AND g.status = 'approved'){scope}",
        [json.dumps(ids)] if ids is not None else [])
    return {"years": [{"year": y, "count": c} for y, c in sorted(years.items())], "photos_in_view": len(view),
            "no_position_count": int(row[0]) if row else 0}
