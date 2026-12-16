"""find_places: place names as the operator types, from the offline lookup and the operator's own
positions (a place in the photos is always found, even with no GeoNames data on this machine).

Order: places with photos first, then names that start with the text, then the most photos,
then the biggest places, then by name.
"""
from __future__ import annotations

from typing import Any

from core.contracts.errors import invalid
from core.contracts.shapes import Page
from core.places import _common, _names
from core.places.service import PlaceName
from core.shared import runtime

Key = tuple[str, str, Any, Any]


def _own_places() -> dict[Key, dict[str, Any]]:
    """Every country, region and city of an approved position: photo count and middle."""
    out: dict[Key, dict[str, Any]] = {}
    for r in runtime.db().query(
            "SELECT g.country, g.region, g.city, g.latitude, g.longitude FROM PhotoGPS g WHERE g.status = 'approved' "
            f"AND g.country IS NOT NULL AND NOT {_common.IN_VAULT.format(col='g.photo_id')}"):
        for key in (("country", r["country"], None, None), ("region", r["country"], r["region"], None),
                    ("city", r["country"], r["region"], r["city"])):
            if key[0] == "region" and not r["region"] or key[0] == "city" and not r["city"]:
                continue
            e = out.setdefault(key, {"count": 0, "lat": 0.0, "lon": 0.0, "placed": 0})
            e["count"] += 1
            if r["latitude"] is not None:
                e["lat"] += r["latitude"]
                e["lon"] += r["longitude"]
                e["placed"] += 1
    return out


def find(text: Any, cursor: str | None, page_size: int | None) -> Page[PlaceName]:
    if not isinstance(text, str) or not text.strip():
        raise invalid("text", "type part of a place name")
    t = text.strip().lower()
    own = _own_places()
    rows: dict[Key, dict[str, Any]] = {}
    for p in _names.search(t):
        rows[p.key] = {"name": p.name, "level": p.level, "country": p.country, "region": p.region, "city": p.city,
                       "latitude": p.latitude, "longitude": p.longitude, "photo_count": 0, "_people": p.population}
    for key, e in own.items():
        level, country, region, city = key
        name = city or region or country
        if t not in name.lower():
            continue
        row = rows.get(key) or rows.setdefault(key, {
            "name": name, "level": level, "country": country, "region": region, "city": city, "_people": 0,
            "latitude": None, "longitude": None, "photo_count": 0})
        row["photo_count"] = e["count"]
        if row["latitude"] is None:
            at = (e["lat"] / e["placed"], e["lon"] / e["placed"]) if e["placed"] else _names.middle(country, region, city)
            row["latitude"], row["longitude"] = at if at else (0.0, 0.0)

    def order(r: dict[str, Any]) -> list[Any]:
        return [r["photo_count"] == 0, not r["name"].lower().startswith(t), -r["photo_count"], -r["_people"],
                r["name"].lower(), r["level"], r["country"], r["region"] or "", r["city"] or ""]
    items = sorted(rows.values(), key=order)
    got = _common.page(items, order, cursor, page_size)
    return {**got, "items": [{k: v for k, v in r.items() if k != "_people"} for r in got["items"]]}  # type: ignore[typeddict-item]
