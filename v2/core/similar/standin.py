"""L4 stand-in: similar photos served from memory.

Perceptual hashes and groups are kept in module state (photos 33-48 start
without a hash, except the print scan 40, which looks like photo 9) and put
back by fakes.reset(). The settings live in the test database's
DatabaseMetadata row. Because the sample photos' times are coarse, the
stand-in's time window is "taken on the same day". Writes no audit rows.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import JobId, Page, PhotoId
from core.filters.service import Filter
from core.shared import fakes, runtime
from core.similar import _filter
from core.shared.features import require_feature
from core.similar.service import (GroupStatus, SimilarGroup, SimilarGroupDetail, SimilarPhoto, SimilarSettings,
                                  SimilarSettingsChange)

MASK = (1 << 64) - 1
MAX_IDS = 10_000


def _scatter(pid: int) -> int:
    return (pid * 0x9E3779B97F4A7C15 + 0x632BE59BD9B4E019) & MASK


def _build() -> dict[str, Any]:
    hashes = {pid: _scatter(pid) for pid in range(1, 33)}
    hashes[2] = hashes[1] ^ 0b11              # a burst: 1, 2, 3
    hashes[3] = hashes[1] ^ 0b111
    hashes[8] = hashes[7] ^ 0b1               # a HEIC and its JPEG conversion
    hashes[20] = hashes[19] ^ 0b101           # Venice burst: 19, 20, 21
    hashes[21] = hashes[19] ^ 0b1001
    hashes[40] = hashes[9] ^ 0b1111           # a print scan of photo 9 under another date
    groups = {
        1: {"pick": 2, "status": "open", "members": {1: None, 2: None, 3: None}},
        2: {"pick": 7, "status": "kept_all", "members": {7: "keep", 8: "keep"}},
        3: {"pick": 19, "status": "open", "members": {19: None, 20: None, 21: None}},
    }
    return {"hashes": hashes, "groups": groups, "next_group": 4}


_state: dict[str, Any] = _build()


def _reset() -> None:
    global _state
    _state = _build()


fakes.on_reset(_reset)


def _on() -> None:
    require_feature(runtime.db(), "similar_photos")


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def _bits(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _facts(p: fakes.FakePhoto) -> dict[str, Any]:
    place = ", ".join(v for v in reversed(p.place) if v) if p.place else None
    return {"has_time": bool(p.taken and len(p.taken) >= 19), "camera": p.camera or None, "place": place or None}


def _day(p: fakes.FakePhoto) -> str | None:
    return p.taken[:10] if p.taken and len(p.taken) >= 10 else None


def get_similar_settings(ctx: RequestContext) -> SimilarSettings:
    _on()
    row = runtime.db().query_one("SELECT similar_on_import, similar_time_window, similar_threshold "
                                 "FROM DatabaseMetadata WHERE id = 1")
    return {"on_import": bool(row[0]), "time_window_seconds": row[1], "threshold_bits": row[2]}


def update_similar_settings(ctx: RequestContext, changes: SimilarSettingsChange) -> SimilarSettings:
    _on()
    if not isinstance(changes, dict):
        raise invalid("changes", "must be a dictionary")
    columns = {"on_import": "similar_on_import", "time_window_seconds": "similar_time_window",
               "threshold_bits": "similar_threshold"}
    for k, v in changes.items():
        if k not in columns:
            raise invalid(k, "unknown setting")
        if k == "on_import" and not isinstance(v, bool):
            raise invalid(k, "must be true or false")
        if k == "time_window_seconds" and (isinstance(v, bool) or v not in (2, 10, 60, 120, 600)):
            raise invalid(k, "must be 2, 10 or 60 seconds, or 2 or 10 minutes")
        if k == "threshold_bits" and (not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 64):
            raise invalid(k, "must be 0 to 64")
    current = get_similar_settings(ctx)
    diff = {columns[k]: int(v) for k, v in changes.items() if current[k] != v}  # type: ignore[literal-required]
    if diff:
        sets = ", ".join(f"{c} = ?" for c in diff)
        runtime.db().write(lambda c: c.execute(f"UPDATE DatabaseMetadata SET {sets} WHERE id = 1",
                                               list(diff.values())))
    return get_similar_settings(ctx)


def find_similar(ctx: RequestContext, photo_id: PhotoId,
                 scope: Literal["time_window", "whole_library"] = "time_window",
                 cursor: str | None = None, page_size: int | None = None,
                 filter: Filter | None = None) -> Page[SimilarPhoto]:
    _on()
    if scope not in ("time_window", "whole_library"):
        raise invalid("scope", "must be time_window or whole_library")
    me = fakes.get_photo(photo_id)
    threshold = get_similar_settings(ctx)["threshold_bits"]
    mine = _state["hashes"].get(photo_id)
    found: list[SimilarPhoto] = []
    if mine is not None:
        for pid, h in _state["hashes"].items():
            p = fakes.library().photos.get(pid)
            if p is None or pid == photo_id:
                continue
            if scope == "time_window" and (_day(p) is None or _day(p) != _day(me)):
                continue
            d = _bits(mine, h)
            if d <= threshold:
                together = any(photo_id in g["members"] and pid in g["members"] and g["status"] == "open"
                               for g in _state["groups"].values())
                found.append({"photo": fakes.summary(p), "closeness_bits": d, "facts": _facts(p),  # type: ignore[typeddict-item]
                              "why_not_stacked": None if together else "Not compared yet. Find similar photos "
                                                                       "(in Utilities) will stack these."})
    found.sort(key=lambda s: (s["closeness_bits"], s["photo"]["photo_id"]))
    if not _filter.is_empty(filter):
        matched = _filter.matching(ctx, filter, [s["photo"]["photo_id"] for s in found])
        found = [s for s in found if s["photo"]["photo_id"] in matched]
    return _page(found, cursor, page_size)


def _group_shape(gid: int, g: dict[str, Any]) -> SimilarGroup:
    lib = fakes.library()
    members = [pid for pid in g["members"] if pid in lib.photos]
    takens = sorted(lib.photos[pid].taken for pid in members if lib.photos[pid].taken)
    return {"group_id": gid, "pick_photo_id": g["pick"], "status": g["status"], "count": len(members),
            "first_taken": takens[0] if takens else None}


def list_similar_groups(ctx: RequestContext, status: GroupStatus | None = None, photo_id: PhotoId | None = None,
                        cursor: str | None = None, page_size: int | None = None,
                        filter: Filter | None = None) -> Page[SimilarGroup]:
    _on()
    if status is not None and status not in ("open", "settled", "kept_all"):
        raise invalid("status", "must be open, settled or kept_all")
    rows = [_group_shape(gid, g) for gid, g in _state["groups"].items()
            if (status is None or g["status"] == status) and (photo_id is None or photo_id in g["members"])]
    rows = [r for r in rows if r["count"]]
    if not _filter.is_empty(filter):
        lib = fakes.library()
        members = {r["group_id"]: [p for p in _state["groups"][r["group_id"]]["members"] if p in lib.photos] for r in rows}
        matched = _filter.matching(ctx, filter, [p for m in members.values() for p in m])
        rows = [r for r in rows if any(p in matched for p in members[r["group_id"]])]
    rows.sort(key=lambda r: (r["first_taken"] or "9999", r["group_id"]))
    return _page(rows, cursor, page_size)


def get_similar_group(ctx: RequestContext, group_id: int) -> SimilarGroupDetail:
    _on()
    g = _state["groups"].get(group_id)
    if g is None:
        raise not_found("similar group", group_id)
    lib = fakes.library()
    pick_hash = _state["hashes"].get(g["pick"], 0)
    members = [{"photo": fakes.summary(lib.photos[pid]), "closeness_bits": _bits(pick_hash, _state["hashes"].get(pid, 0)),
                "decision": decision, "facts": _facts(lib.photos[pid])} for pid, decision in g["members"].items() if pid in lib.photos]
    members.sort(key=lambda m: (m["closeness_bits"], m["photo"]["photo_id"]))
    return {**_group_shape(group_id, g), "members": members}  # type: ignore[typeddict-item]


def create_similar_stack(ctx: RequestContext, photo_ids: list[PhotoId]) -> SimilarGroup:
    _on()
    ids = list(dict.fromkeys(photo_ids or []))
    if len(ids) < 2:
        raise invalid("photo_ids", "choose two or more photos to stack")
    lib = fakes.library()
    for pid in ids:
        if pid not in lib.photos or pid not in _state["hashes"]:
            raise invalid("photo_ids", f"photo {pid} is not in the archive or has not been compared yet")
    hit = sorted(gid for gid, g in _state["groups"].items() if g["status"] == "open" and set(ids) & set(g["members"]))
    if len(hit) > 1:
        from core.contracts.errors import ErrorCode, ServiceError
        raise ServiceError(ErrorCode.CONFLICT, "Some of these photos are already in another stack.")
    if hit:
        gid = hit[0]
        for pid in ids:
            _state["groups"][gid]["members"].setdefault(pid, None)
    else:
        gid = _state["next_group"]
        _state["next_group"] += 1
        _state["groups"][gid] = {"pick": ids[0], "status": "open", "members": dict.fromkeys(ids)}
    return _group_shape(gid, _state["groups"][gid])


def _check_date(field: str, value: Any) -> None:
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        raise invalid(field, "must be an ISO 8601 date") from None


def _group(handle) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    params = handle.params
    threshold = params["threshold"]
    with fakes.lock():
        lib = fakes.library()
        if params["scope"] == "photos":
            ids = [pid for pid in params["photo_ids"] if pid in lib.photos]
        else:
            ids = sorted(lib.photos)
            if params["scope"] == "date_range":
                ids = [pid for pid in ids if lib.photos[pid].taken
                       and params["date_from"] <= lib.photos[pid].taken[:10] <= params["date_to"]]
        made = 0
        for pid in ids:
            if pid not in _state["hashes"]:
                _state["hashes"][pid] = _scatter(pid)
                made += 1
        grouped = {pid for g in _state["groups"].values() for pid in g["members"]}
        found = 0
        for i, a in enumerate(ids):
            if a in grouped:
                continue
            members = [a] + [b for b in ids[i + 1:] if b not in grouped and _day(lib.photos[a])
                             and _day(lib.photos[a]) == _day(lib.photos[b])
                             and _bits(_state["hashes"][a], _state["hashes"][b]) <= threshold]
            if len(members) > 1:
                gid = _state["next_group"]
                _state["next_group"] += 1
                _state["groups"][gid] = {"pick": members[0], "status": "open", "members": dict.fromkeys(members)}
                grouped.update(members)
                found += 1
        handle.progress(len(ids), len(ids))
    return {"changed": found, "failed": [], "hashes_made": made, "groups_found": found}


def start_find_similar(ctx: RequestContext, scope: Literal["archive", "date_range", "photos"] = "archive",
                       date_from: str | None = None, date_to: str | None = None,
                       photo_ids: list[PhotoId] | None = None) -> JobId:
    _on()
    if scope not in ("archive", "date_range", "photos"):
        raise invalid("scope", "must be archive, date_range or photos")
    if scope == "date_range":
        _check_date("date_from", date_from)
        _check_date("date_to", date_to)
        if date_from > date_to:  # type: ignore[operator]
            raise invalid("date_from", "must not be after date_to")
    elif date_from is not None or date_to is not None:
        raise invalid("date_from", "dates are only for the date_range scope")
    if scope == "photos":
        if not photo_ids:
            raise invalid("photo_ids", "at least one photo is needed")
        if len(photo_ids) > MAX_IDS:
            raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    elif photo_ids is not None:
        raise invalid("photo_ids", "photo IDs are only for the photos scope")
    threshold = get_similar_settings(ctx)["threshold_bits"]
    runtime.jobs().register("find_similar", _group)
    return runtime.jobs().submit(ctx, "find_similar", {"scope": scope, "date_from": date_from, "date_to": date_to,
                                                       "photo_ids": photo_ids, "threshold": threshold})
