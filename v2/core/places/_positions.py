"""Approved positions: placing photos by hand, accepting and rejecting suggestions, and
recording camera GPS.

PhotoGPS keeps at most one approved row per photo (D-24). A replaced approved row stays as
'rejected' with the reason "replaced", so its history is kept; open suggestions of a photo
that gets a position are dropped (deleted). Every change is recorded on the photo (field
'place' for the approved position, 'place_suggestion' for suggestions) in the same transaction,
and the photos whose position changed are queued to be written into their files (C6).
"""
from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from typing import Any

import core.filewriter.service as filewriter
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import BatchResult, Failure
from core.db.connection import utc_now
from core.places import _common, _names
from core.shared import runtime
from core.shared.audit_route import record_change

CAMERA_TAG_GROUPS = ("Composite", "XMP-exif")     # signed decimal degrees (ExifTool -n)
DISAGREE_M = 1_000
BATCH = 200
PAUSE_S = 0.1
"""Between the long jobs' write batches, so the app's own writes take their turn (SQLite has one writer). At least
SQLite's longest busy-wait sleep (100 ms), so a waiting write wakes inside the pause."""


def _with_names(new: dict[str, Any]) -> dict[str, Any]:
    if new["latitude"] is not None and not new.get("country"):
        new["country"], new["region"], new["city"] = _names.reverse(new["latitude"], new["longitude"])
    return new


def _approved(conn: sqlite3.Connection, pid: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM PhotoGPS WHERE photo_id = ? AND status = 'approved'", (pid,)).fetchone()


def suggestion_of(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in ("id", "latitude", "longitude", "precision", "method", "reliability", "reason",
                                "country", "region", "city", "status")}


def drop_suggestions(ctx: RequestContext, conn: sqlite3.Connection, pid: int, keep: int | None = None) -> None:
    for s in conn.execute("SELECT * FROM PhotoGPS WHERE photo_id = ? AND status = 'suggested' AND id IS NOT ?",
                          (pid, keep)).fetchall():
        conn.execute("DELETE FROM PhotoGPS WHERE id = ?", (s["id"],))
        record_change(ctx, conn, "photo", pid, "place_suggestion", suggestion_of(s), None)


def _replace(ctx: RequestContext, conn: sqlite3.Connection, pid: int, new: dict[str, Any], *,
             suggestion_id: int | None = None, extra: dict[str, Any] | None = None) -> bool:
    """Make new the photo's approved position (from a suggestion row, or a new row). False when unchanged."""
    old = _approved(conn, pid)
    if old is not None and _common.position_of(old) == new and suggestion_id is None:
        return False
    if old is not None:
        conn.execute("UPDATE PhotoGPS SET status = 'rejected', reason = 'replaced' WHERE id = ?", (old["id"],))
    cols = {**new, **(extra or {})}
    if suggestion_id is not None:
        conn.execute(f"UPDATE PhotoGPS SET status = 'approved', {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?",
                     (*cols.values(), suggestion_id))
    else:
        cols.update(photo_id=pid, status="approved", created_timestamp=utc_now())
        conn.execute(f"INSERT INTO PhotoGPS ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                     tuple(cols.values()))
    record_change(ctx, conn, "photo", pid, "place", _common.position_of(old), new)
    return True


def _hand_place(place: Any) -> dict[str, Any]:
    """The new position NewPlace asks for. INVALID_INPUT or NOT_FOUND (unknown saved place)."""
    how = place.get("how") if isinstance(place, dict) else None
    base = {"latitude": None, "longitude": None, "country": None, "region": None, "city": None,
            "saved_place_id": None}
    if how == "drag":
        if "latitude" not in place or "longitude" not in place:
            raise invalid("place", "drag needs latitude and longitude")
        _common.check_latlon(place["latitude"], place["longitude"])
        return _with_names({**base, "latitude": float(place["latitude"]), "longitude": float(place["longitude"]),
                            "precision": "operator", "method": "operator"})
    if how == "saved_place":
        sp = runtime.db().query_one("SELECT * FROM SavedPlaces WHERE id = ?", (place.get("saved_place_id"),))
        if sp is None:
            raise not_found("saved place", place.get("saved_place_id"))
        return _with_names({**base, "latitude": sp["latitude"], "longitude": sp["longitude"], "precision": "operator",
                            "method": "saved_place", "saved_place_id": sp["id"]})
    if how == "area":
        country = place.get("country")
        if not isinstance(country, str) or not country.strip():
            raise invalid("place", "an area needs at least a country")
        names = {k: (place.get(k) or "").strip() or None for k in ("region", "city")}
        if any(place.get(k) is not None and not isinstance(place.get(k), str) for k in ("region", "city")):
            raise invalid("place", "region and city are names")
        return {**base, "precision": "area", "method": "area", "country": country.strip(), **names}
    raise invalid("place.how", "must be drag, saved_place or area")


def set_place(ctx: RequestContext, photo_ids: Any, place: Any) -> BatchResult:
    ids = _common.check_ids(photo_ids)
    new = _hand_place(place)
    failed: list[Failure] = []
    changed: list[int] = []

    def write(conn: sqlite3.Connection) -> None:
        live = _common.live_photos(conn, ids)
        for pid in ids:
            if pid not in live:
                failed.append(_common.failure(pid, ErrorCode.NOT_FOUND, f"photo {pid} was not found"))
                continue
            drop_suggestions(ctx, conn, pid)
            if _replace(ctx, conn, pid, dict(new), extra={"gps_datetime": None, "based_on_photo_id": None,
                                                          "reliability": None, "reason": None}):
                changed.append(pid)
    runtime.db().write(write)
    _queue(ctx, changed)
    return {"changed": len(changed), "failed": failed}


def _queue(ctx: RequestContext, ids: list[int]) -> None:
    for i in range(0, len(ids), _common.MAX_IDS):
        filewriter.run_queue_writes(ctx, ids[i:i + _common.MAX_IDS], ["place"])


def _decide(items: list[tuple[Any, Any]], act: Any) -> tuple[BatchResult, list[int]]:
    failed: list[Failure] = []
    changed: list[int] = []

    def write(conn: sqlite3.Connection) -> None:
        for sid, extra in items:
            row = conn.execute("SELECT * FROM PhotoGPS WHERE id = ?", (sid,)).fetchone() \
                if isinstance(sid, int) and not isinstance(sid, bool) else None
            if row is None or not _common.live_photos(conn, [row["photo_id"]]):
                failed.append(_common.failure(sid, ErrorCode.NOT_FOUND, f"suggestion {sid} was not found"))
            elif row["status"] != "suggested":
                failed.append(_common.failure(sid, ErrorCode.CONFLICT, f"suggestion {sid} was already "
                                              + ("accepted" if row["status"] == "approved" else "rejected")))
            else:
                act(conn, row, extra)
                changed.append(row["photo_id"])
    runtime.db().write(write)
    return {"changed": len(changed), "failed": failed}, changed


def approve(ctx: RequestContext, items: Any) -> BatchResult:
    _common.check_ids(items, "items")
    pairs = []
    for it in items:
        if not isinstance(it, dict):
            raise invalid("items", "each item needs a suggestion_id")
        moved = "latitude" in it or "longitude" in it
        if moved:
            _common.check_latlon(it.get("latitude"), it.get("longitude"))
        pairs.append((it.get("suggestion_id"), (float(it["latitude"]), float(it["longitude"])) if moved else None))

    def accept(conn: sqlite3.Connection, s: sqlite3.Row, moved: tuple[float, float] | None) -> None:
        new = {**_common.position_of(s), "saved_place_id": None}  # type: ignore[dict-item]
        if moved:
            new.update(latitude=moved[0], longitude=moved[1], precision="operator", country=None, region=None,
                       city=None)
        drop_suggestions(ctx, conn, s["photo_id"], keep=s["id"])
        _replace(ctx, conn, s["photo_id"], _with_names(new), suggestion_id=s["id"])
    result, changed = _decide(pairs, accept)
    _queue(ctx, changed)
    return result


def reject(ctx: RequestContext, suggestion_ids: Any) -> BatchResult:
    ids = _common.check_ids(suggestion_ids, "suggestion_ids")

    def act(conn: sqlite3.Connection, s: sqlite3.Row, _: Any) -> None:
        conn.execute("UPDATE PhotoGPS SET status = 'rejected' WHERE id = ?", (s["id"],))
        record_change(ctx, conn, "photo", s["photo_id"], "place_suggestion", suggestion_of(s),
                      {**suggestion_of(s), "status": "rejected"})
    return _decide([(sid, None) for sid in ids], act)[0]


# -- "I don't need places for these" (CC-096) ---------------------------------------------
NOT_NEEDED = "Not needed: "
"""The reason of a suggestion a person put away; what follows is the suggestion's own reason, given back on Undo."""


def set_not_needed(ctx: RequestContext, photo_ids: Any, not_needed: Any = True) -> BatchResult:
    ids = _common.check_ids(photo_ids)
    if not isinstance(not_needed, bool):
        raise invalid("not_needed", "must be true or false")
    failed: list[Failure] = []
    changed: list[int] = []

    def write(conn: sqlite3.Connection) -> None:
        live = _common.live_photos(conn, ids)
        for pid in dict.fromkeys(ids):
            if pid not in live:
                failed.append(_common.failure(pid, ErrorCode.NOT_FOUND, f"photo {pid} was not found"))
                continue
            if not_needed:
                rows = conn.execute("SELECT * FROM PhotoGPS WHERE photo_id = ? AND status = 'suggested'",
                                    (pid,)).fetchall()
                for r in rows:
                    conn.execute("UPDATE PhotoGPS SET status = 'rejected', reason = ? WHERE id = ?",
                                 (NOT_NEEDED + (r["reason"] or ""), r["id"]))
                    record_change(ctx, conn, "photo", pid, "place_suggestion", suggestion_of(r),
                                  {**suggestion_of(r), "status": "rejected", "reason": NOT_NEEDED + (r["reason"] or "")})
            else:
                if _approved(conn, pid) is not None:
                    continue
                rows = conn.execute("SELECT * FROM PhotoGPS WHERE photo_id = ? AND status = 'rejected' AND "
                                    "substr(reason, 1, ?) = ?", (pid, len(NOT_NEEDED), NOT_NEEDED)).fetchall()
                for r in rows:
                    back = r["reason"][len(NOT_NEEDED):] or None
                    conn.execute("UPDATE PhotoGPS SET status = 'suggested', reason = ? WHERE id = ?", (back, r["id"]))
                    record_change(ctx, conn, "photo", pid, "place_suggestion", suggestion_of(r),
                                  {**suggestion_of(r), "status": "suggested", "reason": back})
            if rows:
                changed.append(pid)
    runtime.db().write(write)
    return {"changed": len(changed), "failed": failed}


# -- the upgrade: worked-out places nobody approved go back to suggestions (CC-096) ---------
DERIVED = ("neighbour", "track", "place_name")
PERSON_SOURCES = ("screen", "web", "mcp", "test")
TURNED_BACK = "Was placed without your OK, so it is only a suggestion now. "
"""The start of the reason of a place the upgrade turned back; the screens say it once."""


def turn_back_unapproved() -> list[int]:
    """At engine start: an approved position the app worked out (from photos before and after, a
    location track or place words) that no person approved becomes an open suggestion again, with
    its values kept. Camera GPS and positions a person set or accepted are never touched; no file
    is written, and a waiting write of its position is dropped. One ChangeLog row per photo
    (field place_suggestion, source job). Returns the photo IDs."""
    db = runtime.db()
    marks = ",".join("?" * len(PERSON_SOURCES))
    rows = db.query(
        f"SELECT g.* FROM PhotoGPS g WHERE g.status = 'approved' AND g.method IN ({','.join('?' * len(DERIVED))}) "
        "AND NOT EXISTS (SELECT 1 FROM ChangeLog l WHERE l.target_type = 'photo' "
        "AND l.target_id = CAST(g.photo_id AS TEXT) AND l.field = 'place' AND l.undoes_change_id IS NULL "
        f"AND l.source IN ({marks}) AND json_extract(l.new_value, '$.method') = g.method) ORDER BY g.photo_id",
        (*DERIVED, *PERSON_SOURCES))
    if not rows:
        return []
    ctx = RequestContext.new("job")

    def write(conn: sqlite3.Connection) -> list[int]:
        done = []
        for r in rows:
            reason = TURNED_BACK + (r["reason"] or "")
            if not conn.execute("UPDATE PhotoGPS SET status = 'suggested', reason = ? WHERE id = ? AND status = "
                                "'approved'", (reason, r["id"])).rowcount:
                continue
            conn.execute("DELETE FROM PendingFileWrites WHERE photo_id = ? AND field = 'gps'", (r["photo_id"],))
            record_change(ctx, conn, "photo", r["photo_id"], "place_suggestion", {**suggestion_of(r)},
                          {**suggestion_of(r), "status": "suggested", "reason": reason})
            done.append(r["photo_id"])
        return done
    return db.write(write)


# -- camera GPS ------------------------------------------------------------
def _gps_time(value: str | None) -> str | None:
    """ExifTool's '2019:06:14 08:00:00Z' as ISO 8601 UTC."""
    if not value or len(value) < 19:
        return None
    try:
        return _common.utc_text(_common.parse_time("gps", value[:10].replace(":", "-") + "T" + value[11:19]))
    except ServiceError:                     # an unreadable GPS time is simply not used
        return None


def record_camera_positions(ctx: RequestContext, photo_ids: list[int] | None,
                            progress: Callable[[int, int], None] | None = None) -> int:
    """Approve the camera's own GPS (read at import into MetadataEvidence) for live photos that have no
    position and never had a camera position; the file's GPS wins over a sidecar's, and two GPS
    positions more than DISAGREE_M apart flag the photo 'places_disagree'. Returns how many were placed.

    Written in short transactions of BATCH photos with a pause between them, so other writes take
    their turn; progress(done, total) is called before the first and after each batch."""
    who = _common.EVIDENCE_PHOTO
    scope, params = "", []
    if photo_ids is not None:
        scope, params = f" AND {who} IN (SELECT value FROM json_each(?))", [json.dumps(photo_ids)]
    rows = runtime.db().query(
        f"SELECT {who} AS photo_id, e.origin, e.tag_group, e.tag_name, e.value, e.id, e.staging_id, e.sidecar_id, "
        "IFNULL(s.is_kept, 0) AS kept FROM MetadataEvidence e LEFT JOIN ImportStaging s ON s.id = e.staging_id WHERE "
        "e.tag_name IN ('GPSLatitude', 'GPSLongitude', 'GPSDateTime', 'GPSAltitude') AND e.tag_group IN "
        f"('Composite', 'XMP-exif') AND {_common.OWN_GPS} AND {who} IS NOT NULL{scope} AND NOT EXISTS (SELECT 1 FROM PhotoGPS g "
        f"WHERE g.photo_id = {who} AND (g.status = 'approved' OR g.method = 'camera')) ORDER BY e.id", params)
    # One set of tags per file or sidecar read (copies of one photo each have their own), so a latitude
    # from one copy is never paired with another copy's longitude.
    found: dict[int, dict[tuple[str, int, Any, Any, str], dict[str, str]]] = {}
    for r in rows:
        key = (r["origin"], r["kept"], r["staging_id"], r["sidecar_id"], r["tag_group"])
        found.setdefault(r["photo_id"], {}).setdefault(key, {}).setdefault(r["tag_name"], r["value"])
    pids = sorted(found)
    placed = 0
    if progress:
        progress(0, len(pids))

    def write(conn: sqlite3.Connection, chunk: list[int]) -> int:
        n = 0
        live = _common.live_photos(conn, chunk)
        for pid in chunk:
            if pid in live and _place_camera(ctx, conn, pid, found[pid]):
                n += 1
        return n
    for i in range(0, len(pids), BATCH):
        chunk = pids[i:i + BATCH]
        placed += runtime.db().write(lambda conn: write(conn, chunk))
        if progress:
            progress(i + len(chunk), len(pids))
        time.sleep(PAUSE_S)
    return placed


def _place_camera(ctx: RequestContext, conn: sqlite3.Connection, pid: int,
                  sources: dict[tuple[str, int, Any, Any, str], dict[str, str]]) -> bool:
    """Approve one photo's camera GPS (see record_camera_positions). False when it has none usable,
    or got a position since it was read."""
    if conn.execute("SELECT 1 FROM PhotoGPS WHERE photo_id = ? AND (status = 'approved' OR method = 'camera')",
                    (pid,)).fetchone() is not None:
        return False
    spots = []
    # the file before a sidecar, the kept copy before the others
    for _, tags in sorted(sources.items(), key=lambda kv: (kv[0][0] != "file", -kv[0][1], str(kv[0][2]))):
        try:
            lat, lon = float(tags["GPSLatitude"]), float(tags["GPSLongitude"])
            _common.check_latlon(lat, lon)
        except (KeyError, ValueError, TypeError, ServiceError):     # unusable GPS is skipped
            continue
        if (lat, lon) != (0.0, 0.0):
            spots.append((lat, lon, tags))
    if not spots:
        return False
    lat, lon, tags = spots[0]
    far = [s for s in spots[1:] if _common.distance_m(lat, lon, s[0], s[1]) > DISAGREE_M]
    if far:
        conn.execute("INSERT OR IGNORE INTO PhotoIssues (photo_id, issue, detail, created_timestamp) "
                     "VALUES (?, 'places_disagree', ?, ?)",
                     (pid, f"the file's GPS and a sidecar's GPS are {int(_common.distance_m(lat, lon, *far[0][:2]))} m apart",
                      utc_now()))
    new = _with_names({"latitude": lat, "longitude": lon, "precision": "exact", "method": "camera",
                       "country": None, "region": None, "city": None, "saved_place_id": None})
    _replace(ctx, conn, pid, new, extra={"reliability": "high", "gps_datetime": _gps_time(tags.get("GPSDateTime")),
                                         "altitude": _float(tags.get("GPSAltitude"))})
    return True


def _float(v: str | None) -> float | None:
    try:
        return float(v) if v else None
    except ValueError:
        return None
