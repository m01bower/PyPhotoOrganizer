"""L3 stand-in: the map and locations contract served from memory.

Positions start from the shared sample library (Tuscany and Venice photos
have camera GPS); suggestions, saved places, tracks and map areas are kept in
module state and put back by fakes.reset(). The filter `query` is accepted but
not applied (the stand-in has no filter engine). Writes no files or audit rows.
"""
from __future__ import annotations

import copy
import json
import math
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Literal

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, JobId, Page, PhotoId, PhotoSummary, SessionId
from core.places.service import (LocationGroup, MapFile, LocationSuggestion, MapArea, MapBounds, MapData, MapBubble, WorldMapOffer, MapCountryChoices, MapCountryPick, MapSummary,
                                 Method, NewPlace, PlaceName, Precision, Reliability, SavedPlace, SavedPlaceSpec,
                                 SuggestionApproval, Track, TrackPoint)
from core.shared import fakes, runtime
from core.shared.features import require_feature

MAX_IDS = 10_000
MAX_TRACK_BYTES = 50 * 1024 * 1024
RELIABILITY_ORDER = {"high": 0, "area_only": 1, "none": 2}

# The offline place list: name -> (level, country, region, city, latitude, longitude)
GAZETTEER: dict[str, tuple[str, str, str | None, str | None, float, float]] = {
    "Italy": ("country", "Italy", None, None, 42.8, 12.5),
    "Tuscany": ("region", "Italy", "Tuscany", None, 43.4, 11.1),
    "Siena": ("city", "Italy", "Tuscany", "Siena", 43.32, 11.33),
    "Florence": ("city", "Italy", "Tuscany", "Florence", 43.77, 11.25),
    "Pienza": ("city", "Italy", "Tuscany", "Pienza", 43.08, 11.68),
    "Veneto": ("region", "Italy", "Veneto", None, 45.6, 11.9),
    "Venice": ("city", "Italy", "Veneto", "Venice", 45.43, 12.33),
    "United States": ("country", "United States", None, None, 39.8, -98.6),
    "New Hampshire": ("region", "United States", "New Hampshire", None, 43.7, -71.6),
    "Conway": ("city", "United States", "New Hampshire", "Conway", 43.98, -71.12),
    "Campton": ("city", "United States", "New Hampshire", "Campton", 43.85, -71.65),
    "Spain": ("country", "Spain", None, None, 40.2, -3.7),
    "Andalusia": ("region", "Spain", "Andalusia", None, 37.5, -4.7),
    "Nerja": ("city", "Spain", "Andalusia", "Nerja", 36.76, -3.87),
}


def _build() -> dict[str, Any]:
    positions: dict[int, dict[str, Any]] = {}
    for p in fakes.library().photos.values():
        if p.latlon:
            country, region, city = p.place or (None, None, None)
            positions[p.photo_id] = {"latitude": p.latlon[0], "longitude": p.latlon[1], "precision": "exact",
                                     "method": "camera", "country": country, "region": region, "city": city,
                                     "saved_place_id": None}
    sugg = {
        1: {"photo_id": 37, "latitude": 43.981, "longitude": -71.121, "precision": "estimated",
            "method": "neighbour", "reliability": "high", "reason": "35 minutes after scan_003, 40 m away",
            "based_on": [36], "country": "United States", "region": "New Hampshire", "city": "Conway",
            "status": "suggested"},
        2: {"photo_id": 38, "latitude": 43.981, "longitude": -71.122, "precision": "estimated",
            "method": "neighbour", "reliability": "high", "reason": "50 minutes after scan_003, 60 m away",
            "based_on": [36], "country": "United States", "region": "New Hampshire", "city": "Conway",
            "status": "suggested"},
        3: {"photo_id": 39, "latitude": None, "longitude": None, "precision": "area", "method": "place_name",
            "reliability": "area_only", "reason": "Folder name 'Lake house 1987' and keyword Conway",
            "based_on": [], "country": "United States", "region": "New Hampshire", "city": "Conway",
            "status": "suggested"},
    }
    return {
        "positions": positions, "suggestions": sugg, "next_suggestion": 4,
        "saved_places": {1: {"place_id": 1, "name": "NH house", "latitude": 43.98, "longitude": -71.12,
                             "radius_m": 100.0}},
        "next_place": 2, "tracks": {}, "track_points": [],
        "areas": {"world": {"area_id": "world", "name": "World (built in)", "status": "built_in",
                            "size_bytes": 3_200_000_000, "automatic": False, "job_id": None, "max_zoom": 10},
                  "tuscany": {"area_id": "tuscany", "name": "Tuscany", "status": "downloaded",
                              "size_bytes": 410_000_000, "automatic": True, "job_id": None, "max_zoom": 15}},
    }


_state: dict[str, Any] = _build()


def _reset() -> None:
    global _state
    _state = _build()


fakes.on_reset(_reset)


# -- helpers ---------------------------------------------------------------
def _on() -> None:
    require_feature(runtime.db(), "map_places")


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def _check_ids(ids: list, field: str = "photo_ids") -> None:  # type: ignore[type-arg]
    if not ids:
        raise invalid(field, "at least one is needed")
    if len(ids) > MAX_IDS:
        raise invalid(field, f"at most {MAX_IDS} per call")


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_latlon(lat: Any, lon: Any) -> None:
    if not _number(lat) or not -90 <= lat <= 90:
        raise invalid("latitude", "must be -90 to 90")
    if not _number(lon) or not -180 <= lon <= 180:
        raise invalid("longitude", "must be -180 to 180")


def _check_bounds(b: MapBounds) -> None:
    try:
        s, w, n, e = b["south"], b["west"], b["north"], b["east"]
    except (KeyError, TypeError):
        raise invalid("bounds", "south, west, north and east are needed") from None
    _check_latlon(s, w)
    _check_latlon(n, e)
    if s > n:
        raise invalid("bounds", "south must not be above north")


def _inside(b: MapBounds, lat: float, lon: float) -> bool:
    if not b["south"] <= lat <= b["north"]:
        return False
    if b["west"] <= b["east"]:
        return b["west"] <= lon <= b["east"]
    return lon >= b["west"] or lon <= b["east"]       # across the date line


def _drawn_at(pos: dict[str, Any]) -> tuple[float, float] | None:
    if pos["latitude"] is not None:
        return pos["latitude"], pos["longitude"]
    for key in ("city", "region", "country"):
        if pos.get(key) in GAZETTEER:
            g = GAZETTEER[pos[key]]
            return g[4], g[5]
    return None


def _positioned(bounds: MapBounds, year: int | None) -> list[tuple[fakes.FakePhoto, dict[str, Any], float, float]]:
    out = []
    lib = fakes.library()
    for pid, pos in _state["positions"].items():
        p = lib.photos.get(pid)
        at = _drawn_at(pos)
        if p is None or at is None or not _inside(bounds, *at):
            continue
        if year is not None and not (p.taken or "").startswith(f"{year:04d}"):
            continue
        out.append((p, pos, at[0], at[1]))
    out.sort(key=lambda t: (t[0].taken or "9999", t[0].photo_id))
    return out


def _check_date(field: str, value: str | None) -> None:
    if value is None:
        return
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError, TypeError):
        raise invalid(field, "must be an ISO 8601 date or time") from None


# -- map -------------------------------------------------------------------
def list_map_bubbles(ctx: RequestContext, bounds: MapBounds, zoom: int, query: dict | None = None,
                     year: int | None = None, cursor: str | None = None,
                     page_size: int | None = None) -> Page[MapBubble]:
    _on()
    _check_bounds(bounds)
    if not isinstance(zoom, int) or isinstance(zoom, bool) or not 0 <= zoom <= 22:
        raise invalid("zoom", "must be 0 to 22")
    cell = 360.0 / (2 ** zoom) / 4
    cells: dict[tuple[int, int], list[tuple[fakes.FakePhoto, dict[str, Any], float, float]]] = {}
    for item in _positioned(bounds, year):
        key = (math.floor(item[2] / cell), math.floor(item[3] / cell))
        cells.setdefault(key, []).append(item)
    bubbles: list[MapBubble] = []
    for (i, j), items in sorted(cells.items()):
        counts = {"exact": 0, "estimated": 0, "area": 0, "operator": 0}
        for _, pos, _, _ in items:
            counts[pos["precision"]] += 1
        bubbles.append({
            "latitude": sum(t[2] for t in items) / len(items), "longitude": sum(t[3] for t in items) / len(items),
            "count": len(items), "photo_id": items[0][0].photo_id if len(items) == 1 else None,
            "bounds": {"south": max(-90.0, i * cell), "west": max(-180.0, j * cell),
                       "north": min(90.0, (i + 1) * cell), "east": min(180.0, (j + 1) * cell)},
            "precision": counts,  # type: ignore[typeddict-item]
        })
    return _page(bubbles, cursor, page_size)


def list_map_photos(ctx: RequestContext, bounds: MapBounds, query: dict | None = None, year: int | None = None,
                    cursor: str | None = None, page_size: int | None = None) -> Page[PhotoSummary]:
    _on()
    _check_bounds(bounds)
    return _page([fakes.summary(t[0]) for t in _positioned(bounds, year)], cursor, page_size)


def get_map_summary(ctx: RequestContext, bounds: MapBounds, query: dict | None = None) -> MapSummary:
    _on()
    _check_bounds(bounds)
    items = _positioned(bounds, None)
    years: dict[int, int] = {}
    for p, *_ in items:
        if p.taken:
            years[int(p.taken[:4])] = years.get(int(p.taken[:4]), 0) + 1
    no_pos = sum(1 for pid in fakes.library().photos if pid not in _state["positions"])
    return {"years": [{"year": y, "count": c} for y, c in sorted(years.items())],
            "photos_in_view": len(items), "no_position_count": no_pos}


# -- placing by hand -------------------------------------------------------
def set_photo_place(ctx: RequestContext, photo_ids: list[PhotoId], place: NewPlace) -> BatchResult:
    _on()
    _check_ids(photo_ids)
    how = place.get("how") if isinstance(place, dict) else None
    if how == "drag":
        if "latitude" not in place or "longitude" not in place:
            raise invalid("place", "drag needs latitude and longitude")
        _check_latlon(place["latitude"], place["longitude"])
        new = {"latitude": float(place["latitude"]), "longitude": float(place["longitude"]),
               "precision": "operator", "method": "operator", "country": None, "region": None, "city": None,
               "saved_place_id": None}
    elif how == "saved_place":
        sp = _state["saved_places"].get(place.get("saved_place_id"))
        if sp is None:
            raise not_found("saved place", place.get("saved_place_id"))
        new = {"latitude": sp["latitude"], "longitude": sp["longitude"], "precision": "operator",
               "method": "saved_place", "country": None, "region": None, "city": None,
               "saved_place_id": sp["place_id"]}
    elif how == "area":
        if not isinstance(place.get("country"), str) or not place["country"].strip():
            raise invalid("place", "an area needs at least a country")
        new = {"latitude": None, "longitude": None, "precision": "area", "method": "area",
               "country": place["country"], "region": place.get("region"), "city": place.get("city"),
               "saved_place_id": None}
    else:
        raise invalid("place.how", "must be drag, saved_place or area")
    changed, failed = 0, []
    with fakes.lock():
        for pid in dict.fromkeys(photo_ids):
            if pid not in fakes.library().photos:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
                continue
            for s in _state["suggestions"].values():
                if s["photo_id"] == pid and s["status"] == "suggested":
                    s["status"] = "dropped"
            if _state["positions"].get(pid) == new:
                continue
            _state["positions"][pid] = dict(new)
            changed += 1
    return {"changed": changed, "failed": failed}


# -- suggestions -----------------------------------------------------------
def _suggest(handle) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    ids = handle.params.get("photo_ids")
    added = 0
    with fakes.lock():
        lib = fakes.library()
        targets = ids if ids is not None else sorted(lib.photos)
        for pid in targets:
            p = lib.photos.get(pid)
            if p is None or pid in _state["positions"] or not p.place:
                continue
            if any(s["photo_id"] == pid and s["method"] == "place_name" for s in _state["suggestions"].values()):
                continue                                   # offered before, or rejected: never again
            country, region, city = p.place
            sid = _state["next_suggestion"]
            _state["next_suggestion"] += 1
            _state["suggestions"][sid] = {
                "photo_id": pid, "latitude": None, "longitude": None, "precision": "area", "method": "place_name",
                "reliability": "area_only", "reason": f"Place word {city or region or country} in the metadata",
                "based_on": [], "country": country, "region": region, "city": city, "status": "suggested"}
            added += 1
    handle.progress(len(targets), len(targets))
    return {"changed": added, "failed": [], "suggested": added}


def start_location_suggestions(ctx: RequestContext, photo_ids: list[PhotoId] | None = None) -> JobId:
    _on()
    if photo_ids is not None:
        _check_ids(photo_ids)
    runtime.jobs().register("place_photos", _suggest)
    return runtime.jobs().submit(ctx, "place_photos", {"photo_ids": photo_ids})


def _group_id(p: fakes.FakePhoto, method: str) -> str:
    return f"{(p.taken or 'undated')[:10]}|{method}"


def _open_suggestions() -> list[tuple[int, dict[str, Any], fakes.FakePhoto]]:
    lib = fakes.library()
    return [(sid, s, lib.photos[s["photo_id"]]) for sid, s in sorted(_state["suggestions"].items())
            if s["status"] == "suggested" and s["photo_id"] in lib.photos]


def list_location_groups(ctx: RequestContext, method: Method | None = None, reliability: Reliability | None = None,
                         precision: Precision | None = None, date_from: str | None = None,
                         date_to: str | None = None, camera: str | None = None, cursor: str | None = None,
                         page_size: int | None = None) -> Page[LocationGroup]:
    _on()
    _check_date("date_from", date_from)
    _check_date("date_to", date_to)
    groups: dict[str, dict[str, Any]] = {}
    for _, s, p in _open_suggestions():
        if method and s["method"] != method or reliability and s["reliability"] != reliability:
            continue
        if precision and s["precision"] != precision or camera and p.camera != camera:
            continue
        taken = p.taken or ""
        if date_from and taken[:len(date_from)] < date_from or date_to and taken[:len(date_to)] > date_to:
            continue
        gid = _group_id(p, s["method"])
        g = groups.setdefault(gid, {"group_id": gid, "label": f"{taken[:10] or 'No date'}, {s['city'] or s['region'] or s['country'] or 'unknown place'}",
                                    "method": s["method"], "reliability": s["reliability"], "count": 0,
                                    "first_taken": p.taken, "last_taken": p.taken})
        g["count"] += 1
        if p.taken:
            g["first_taken"] = min(filter(None, [g["first_taken"], p.taken]))
            g["last_taken"] = max(filter(None, [g["last_taken"], p.taken]))
    items = sorted(groups.values(), key=lambda g: (RELIABILITY_ORDER[g["reliability"]], -g["count"], g["group_id"]))
    return _page(items, cursor, page_size)


def _suggestion(sid: int, s: dict[str, Any], p: fakes.FakePhoto) -> LocationSuggestion:
    return {"suggestion_id": sid, "photo": fakes.summary(p), "latitude": s["latitude"], "longitude": s["longitude"],
            "precision": s["precision"], "method": s["method"], "reliability": s["reliability"],
            "reason": s["reason"], "based_on_photo_ids": list(s["based_on"]), "country": s["country"],
            "region": s["region"], "city": s["city"]}


def list_location_suggestions(ctx: RequestContext, group_id: str, cursor: str | None = None,
                              page_size: int | None = None) -> Page[LocationSuggestion]:
    _on()
    items = [_suggestion(sid, s, p) for sid, s, p in _open_suggestions() if _group_id(p, s["method"]) == group_id]
    if not items:
        raise not_found("location group", group_id)
    return _page(items, cursor, page_size)


def _decide(ids: list[int], action) -> BatchResult:  # type: ignore[no-untyped-def]
    changed, failed = 0, []
    with fakes.lock():
        for sid, extra in ids:
            s = _state["suggestions"].get(sid)
            if s is None or s["photo_id"] not in fakes.library().photos:
                failed.append(Failure(id=sid, code=str(ErrorCode.NOT_FOUND), reason="suggestion not found"))
            elif s["status"] != "suggested":
                failed.append(Failure(id=sid, code=str(ErrorCode.CONFLICT), reason=f"already {s['status']}"))
            else:
                action(s, extra)
                changed += 1
    return {"changed": changed, "failed": failed}


def approve_location_suggestions(ctx: RequestContext, items: list[SuggestionApproval]) -> BatchResult:
    _on()
    _check_ids(items, "items")
    pairs = []
    for it in items:
        moved = "latitude" in it or "longitude" in it
        if moved:
            _check_latlon(it.get("latitude"), it.get("longitude"))
        pairs.append((it.get("suggestion_id"), (it["latitude"], it["longitude"]) if moved else None))

    def accept(s: dict[str, Any], moved: tuple[float, float] | None) -> None:
        s["status"] = "approved"
        pos = {"latitude": s["latitude"], "longitude": s["longitude"], "precision": s["precision"],
               "method": s["method"], "country": s["country"], "region": s["region"], "city": s["city"],
               "saved_place_id": None}
        if moved:
            pos.update(latitude=moved[0], longitude=moved[1], precision="operator")
        _state["positions"][s["photo_id"]] = pos
        for other in _state["suggestions"].values():
            if other is not s and other["photo_id"] == s["photo_id"] and other["status"] == "suggested":
                other["status"] = "dropped"
    return _decide(pairs, accept)


def reject_location_suggestions(ctx: RequestContext, suggestion_ids: list[int]) -> BatchResult:
    _on()
    _check_ids(suggestion_ids, "suggestion_ids")

    def reject(s: dict[str, Any], _: Any) -> None:
        s["status"] = "rejected"
    return _decide([(sid, None) for sid in dict.fromkeys(suggestion_ids)], reject)


def set_places_not_needed(ctx: RequestContext, photo_ids: list[PhotoId], not_needed: bool = True) -> BatchResult:
    _on()
    _check_ids(photo_ids)
    if not isinstance(not_needed, bool):
        raise invalid("not_needed", "must be true or false")
    changed, failed = 0, []
    with fakes.lock():
        for pid in dict.fromkeys(photo_ids):
            if pid not in fakes.library().photos:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason=f"photo {pid} was not found"))
                continue
            if not not_needed and pid in _state["positions"]:
                continue
            frm, to = ("suggested", "not_needed") if not_needed else ("not_needed", "suggested")
            mine = [s for s in _state["suggestions"].values() if s["photo_id"] == pid and s["status"] == frm]
            for s in mine:
                s["status"] = to
            changed += bool(mine)
    return {"changed": changed, "failed": failed}


# -- tracks ----------------------------------------------------------------
def _utc(value: str) -> str:
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_gpx(content: str) -> list[tuple[str, float, float, float | None]]:
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        raise invalid("content", "this is not a GPX document") from None
    points = []
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] != "trkpt":
            continue
        time = next((c.text for c in el if c.tag.rsplit("}", 1)[-1] == "time"), None)
        try:
            lat, lon = float(el.attrib["lat"]), float(el.attrib["lon"])
            _check_latlon(lat, lon)
            if time:
                points.append((_utc(time), lat, lon, None))
        except (KeyError, ValueError):
            raise invalid("content", "a track point has no valid position or time") from None
    return points


def _parse_app(content: str) -> list[tuple[str, float, float, float | None]]:
    try:
        data = json.loads(content)
        locs = data["locations"] if isinstance(data, dict) else data
        points = []
        for loc in locs:
            lat = loc["latitudeE7"] / 1e7 if "latitudeE7" in loc else loc["latitude"]
            lon = loc["longitudeE7"] / 1e7 if "longitudeE7" in loc else loc["longitude"]
            if "timestamp" in loc:
                ts = _utc(loc["timestamp"])
            else:
                ts = datetime.fromtimestamp(int(loc["timestampMs"]) / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            _check_latlon(lat, lon)
            points.append((ts, float(lat), float(lon), loc.get("accuracy")))
        return points
    except (ValueError, KeyError, TypeError):
        raise invalid("content", "this is not phone location history") from None


def create_track(ctx: RequestContext, name: str, content: str, kind: Literal["gpx", "app"] = "gpx") -> Track:
    _on()
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "a track needs a name")
    if kind not in ("gpx", "app"):
        raise invalid("kind", "must be gpx or app")
    if not isinstance(content, str) or len(content.encode()) > MAX_TRACK_BYTES:
        raise invalid("content", "the track must be text of at most 50 MB")
    name = name.strip()
    if name in _state["tracks"]:
        raise ServiceError(ErrorCode.CONFLICT, f"a track named {name} exists", {"name": name})
    points = sorted(_parse_gpx(content) if kind == "gpx" else _parse_app(content))
    if not points:
        raise invalid("content", "the track has no points with a time")
    with fakes.lock():
        _state["track_points"] += [{"timestamp": t, "latitude": la, "longitude": lo, "accuracy_m": acc,
                                    "track_name": name} for t, la, lo, acc in points]
        _state["track_points"].sort(key=lambda tp: tp["timestamp"])
        track = {"name": name, "kind": kind, "points": len(points), "first": points[0][0], "last": points[-1][0]}
        _state["tracks"][name] = track
    return dict(track)  # type: ignore[return-value]


def list_tracks(ctx: RequestContext, cursor: str | None = None, page_size: int | None = None) -> Page[Track]:
    _on()
    return _page([dict(t) for t in reversed(list(_state["tracks"].values()))], cursor, page_size)


def list_track_points(ctx: RequestContext, date_from: str, date_to: str, cursor: str | None = None,
                      page_size: int | None = None) -> Page[TrackPoint]:
    _on()
    for field, v in (("date_from", date_from), ("date_to", date_to)):
        if v is None:
            raise invalid(field, "a time is needed")
        _check_date(field, v)
    lo, hi = _utc(date_from), _utc(date_to)
    if lo > hi:
        raise invalid("date_from", "must not be after date_to")
    return _page([dict(tp) for tp in _state["track_points"] if lo <= tp["timestamp"] <= hi], cursor, page_size)


# -- saved places ----------------------------------------------------------
def _place(sp: dict[str, Any]) -> SavedPlace:
    n = sum(1 for pid, pos in _state["positions"].items()
            if pos.get("saved_place_id") == sp["place_id"] and pid in fakes.library().photos)
    return {**sp, "photo_count": n}  # type: ignore[typeddict-item]


def _check_place(spec: SavedPlaceSpec, place_id: int | None) -> None:
    if not isinstance(spec, dict):
        raise invalid("spec", "must be a dictionary")
    unknown = set(spec) - {"name", "latitude", "longitude", "radius_m"}
    if unknown:
        raise invalid(sorted(unknown)[0], "unknown key")
    if "name" in spec:
        if not isinstance(spec["name"], str) or not spec["name"].strip():
            raise invalid("name", "a saved place needs a name")
        if any(sp["name"] == spec["name"].strip() and sp["place_id"] != place_id
               for sp in _state["saved_places"].values()):
            raise ServiceError(ErrorCode.CONFLICT, f"a saved place named {spec['name']} exists", {"name": spec["name"]})
    if "latitude" in spec or "longitude" in spec:
        _check_latlon(spec.get("latitude", 0.0), spec.get("longitude", 0.0))
    if "radius_m" in spec and (not _number(spec["radius_m"]) or spec["radius_m"] <= 0):
        raise invalid("radius_m", "must be above 0")


def list_saved_places(ctx: RequestContext, cursor: str | None = None,
                      page_size: int | None = None) -> Page[SavedPlace]:
    _on()
    return _page([_place(sp) for sp in sorted(_state["saved_places"].values(), key=lambda s: s["name"].lower())],
                 cursor, page_size)


def create_saved_place(ctx: RequestContext, spec: SavedPlaceSpec) -> SavedPlace:
    _on()
    for key in ("name", "latitude", "longitude"):
        if not isinstance(spec, dict) or key not in spec:
            raise invalid(key, "is needed")
    _check_place(spec, None)
    with fakes.lock():
        pid = _state["next_place"]
        _state["next_place"] += 1
        _state["saved_places"][pid] = {"place_id": pid, "name": spec["name"].strip(),
                                       "latitude": float(spec["latitude"]), "longitude": float(spec["longitude"]),
                                       "radius_m": float(spec.get("radius_m", 100.0))}
    return _place(_state["saved_places"][pid])


def update_saved_place(ctx: RequestContext, place_id: int, changes: SavedPlaceSpec) -> SavedPlace:
    _on()
    sp = _state["saved_places"].get(place_id)
    if sp is None:
        raise not_found("saved place", place_id)
    _check_place(changes, place_id)
    for k, v in changes.items():
        sp[k] = v.strip() if k == "name" else float(v)  # type: ignore[union-attr, arg-type]
    return _place(sp)


def delete_saved_place(ctx: RequestContext, place_id: int) -> None:
    _on()
    if _state["saved_places"].pop(place_id, None) is None:
        raise not_found("saved place", place_id)


# -- place names -----------------------------------------------------------
def find_places(ctx: RequestContext, text: str, cursor: str | None = None,
                page_size: int | None = None) -> Page[PlaceName]:
    _on()
    if not isinstance(text, str) or not text.strip():
        raise invalid("text", "type part of a place name")
    t = text.strip().lower()
    rows: list[PlaceName] = []
    for name, (level, country, region, city, lat, lon) in GAZETTEER.items():
        if t not in name.lower():
            continue
        count = sum(1 for pos in _state["positions"].values()
                    if pos.get({"country": "country", "region": "region", "city": "city"}[level]) == name)
        rows.append({"name": name, "level": level, "country": country, "region": region, "city": city,  # type: ignore[typeddict-item]
                     "latitude": lat, "longitude": lon, "photo_count": count})
    rows.sort(key=lambda r: (r["photo_count"] == 0, not r["name"].lower().startswith(t), r["name"]))
    return _page(rows, cursor, page_size)


# -- map storage -----------------------------------------------------------
def _download(handle) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    area = _state["areas"].get(handle.params["area_id"])
    if area is not None:
        area.update(status="downloaded", size_bytes=350_000_000, job_id=None)
    handle.progress(1, 1)
    return {"area_id": handle.params["area_id"], "size_bytes": 350_000_000}


def list_map_areas(ctx: RequestContext, cursor: str | None = None, page_size: int | None = None) -> Page[MapArea]:
    _on()
    return _page([copy.deepcopy(a) for a in _state["areas"].values()], cursor, page_size)


def get_map_data(ctx: RequestContext) -> MapData:
    _on()
    return {"world_map": True, "place_names": True, "map_labels": True, "can_add_areas": True}


def get_world_map_offer(ctx: RequestContext) -> WorldMapOffer:
    _on()
    return {"state": "on_computer", "size_bytes": 3_600_000_000, "downloaded_bytes": 3_600_000_000, "job_id": None,
            "problem": None, "offline": False, "max_zoom": 10, "build": None, "more": None}


def get_map_country_choices(ctx: RequestContext) -> MapCountryChoices:
    _on()
    return {"items": [], "world_on_computer": True, "world_size_bytes": 0, "offline": False, "build": None}


def start_map_countries_download(ctx: RequestContext, countries: list[MapCountryPick]) -> JobId:
    _on()
    raise ServiceError(ErrorCode.CONFLICT, "those countries are already on this computer", {})


def start_world_map_download(ctx: RequestContext, more: bool = False) -> JobId:
    _on()
    raise ServiceError(ErrorCode.CONFLICT, "the world map is already on this computer", {})


def start_map_area_download(ctx: RequestContext, name: str, bounds: MapBounds) -> JobId:
    _on()
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "an area needs a name")
    _check_bounds(bounds)
    if any(a["name"] == name.strip() for a in _state["areas"].values()):
        raise ServiceError(ErrorCode.CONFLICT, f"an area named {name} exists", {"name": name})
    area_id = name.strip().lower().replace(" ", "-")
    _state["areas"][area_id] = {"area_id": area_id, "name": name.strip(), "status": "downloading", "size_bytes": 0,
                                "automatic": False, "job_id": None, "max_zoom": 15}
    runtime.jobs().register("map_download", _download)
    job_id = runtime.jobs().submit(ctx, "map_download", {"area_id": area_id, "bounds": dict(bounds)})
    if _state["areas"][area_id]["status"] == "downloading":
        _state["areas"][area_id]["job_id"] = job_id
    return job_id


def delete_map_area(ctx: RequestContext, area_id: str) -> None:
    _on()
    area = _state["areas"].get(area_id)
    if area is None:
        raise not_found("map area", area_id)
    if area["status"] == "built_in":
        raise ServiceError(ErrorCode.CONFLICT, "the built-in world map is always kept", {"area_id": area_id})
    if area["status"] == "downloading":
        raise ServiceError(ErrorCode.CONFLICT, "the area is still downloading", {"area_id": area_id})
    del _state["areas"][area_id]


def get_map_file(ctx: RequestContext, relative: str) -> MapFile:
    """Stand-in: the sample has no map files on disk."""
    raise not_found("map file", relative)



def run_record_import_places(ctx: RequestContext, session_id: SessionId) -> BatchResult:
    """The sample library's imports are already placed: nothing to record."""
    if not isinstance(session_id, str) or not session_id.strip():
        raise not_found("import session", session_id)
    return {"changed": 0, "failed": []}
