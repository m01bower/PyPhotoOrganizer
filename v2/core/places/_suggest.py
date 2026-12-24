"""Location suggestions: the place_photos job and the location review window's lists.

The job first records the camera GPS read at import (exact positions need no approval), then,
for each live photo with no approved position, offers at most one suggestion, the first of:
- track: the photo's moment (UTC) lies between two location-track points, each within
  TRACK_GAP minutes; the position is between them, in proportion to the time (high, estimated);
- neighbour: camera-GPS photos taken before and after it, each within the time window, whose
  positions are within the distance of each other (core.settings); the spot is their middle
  (high, estimated);
- place word: the city, region and country fields in the metadata, else a keyword or folder word
  that names a place in the offline list or among the operator's places (area only). A word that
  names several places ("Salem") is settled by the photo's surroundings, never by size: the place
  nearest the camera-GPS photos taken within WORD_DAYS of it; else the one place near the library's
  approved positions or saved places; else the one place in a country the library is in; else
  nothing (CC-093). An open place-word suggestion that this rule no longer gives is withdrawn when
  the job runs again; approved positions are never touched.
Positions set by hand are never anchors. A suggestion the photo was offered before (open or
rejected: same method and same spot or place) is never offered again.
Groups for the review window are a day, a method and a reliability.
"""
from __future__ import annotations

import bisect
import json
import re
import sqlite3
import time
from datetime import datetime, timedelta
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.contracts.shapes import BatchResult, Page
from core.db.connection import utc_now
from core.places import _common, _names, _positions, _tracks
from core.places.service import LocationGroup, LocationSuggestion
from core.shared import features, runtime
from core.shared.audit_route import record_change
from core.shared.jobs import JobHandle

JOB_TYPE = "place_photos"
BATCH = 200
CAMERA_MESSAGE = "Placing camera positions"
SUGGEST_MESSAGE = "Working out suggested positions"
TRACK_GAP = timedelta(minutes=30)
WORD_DAYS = timedelta(days=3)       # camera-GPS photos this close in time tell which "Salem" is meant
WORD_NEAR_M = 500_000               # a place this close to them (or to the library's positions) fits
WORD_REASONS = ("Keyword '", "Folder word '")
RELIABILITY_ORDER = {"high": 0, "area_only": 1, "none": 2}
METHOD_WORDS = {"track": "from a location track", "neighbour": "from photos taken before and after",
                "place_name": "from place words"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
PLACE_FIELDS = {"City": "city", "State": "region", "Province-State": "region", "Country": "country",
                "Country-PrimaryLocationName": "country"}
_WORDS = re.compile(r"[^\W\d_]+(?:[ '\-][^\W\d_]+)*", re.UNICODE)


# -- the job ---------------------------------------------------------------
def run(job: JobHandle) -> dict[str, Any]:
    ids = job.params.get("photo_ids")
    cp = job.checkpoint or {}
    start = int(cp.get("done", 0))
    camera = int(cp.get("camera", 0))
    if "camera" not in cp:          # older checkpoints have no "camera": the camera step is done when done > 0
        if start == 0:
            job.progress(0, None, CAMERA_MESSAGE)
            camera = _positions.record_camera_positions(
                job.ctx, ids, lambda done, total: job.progress(done, total, CAMERA_MESSAGE))
        job.save_checkpoint({"done": start, "added": int(cp.get("added", 0)), "camera": camera})
    job.progress(start, None, SUGGEST_MESSAGE)
    targets = _targets(ids)
    s = _Suggester()
    added = int(cp.get("added", 0))
    job.progress(start, len(targets), SUGGEST_MESSAGE)
    for i in range(start, len(targets), BATCH):
        added += s.offer_batch(job.ctx, targets[i:i + BATCH])
        done = min(i + BATCH, len(targets))
        job.save_checkpoint({"done": done, "added": added, "camera": camera})
        job.progress(done, len(targets), SUGGEST_MESSAGE)
        if job.should_stop():
            break
        time.sleep(_positions.PAUSE_S)
    return {"changed": added, "failed": [], "suggested": added, "camera_positions": camera}


def record_import(ctx: RequestContext, session_id: Any) -> BatchResult:
    """run_record_import_places: an import's camera GPS approved, and its photos with only place
    words in their metadata offered a place-name suggestion. Nothing while map_places is off."""
    db = runtime.db()
    if not isinstance(session_id, str) or db.query_one("SELECT 1 FROM ImportSession WHERE session_id = ?",
                                                       (session_id,)) is None:
        raise not_found("import session", session_id)
    if "map_places" not in features.enabled_features(db):
        return {"changed": 0, "failed": []}
    ids = [r[0] for r in db.query("SELECT DISTINCT photo_id FROM ImportStaging WHERE session_id = ? "
                                  "AND photo_id IS NOT NULL ORDER BY photo_id", (session_id,))]
    if not ids:
        return {"changed": 0, "failed": []}
    placed = _positions.record_camera_positions(ctx, ids)
    targets = _targets(ids)
    suggested = 0
    if targets:
        s = _Suggester(words_only=True)
        for i in range(0, len(targets), BATCH):
            suggested += s.offer_batch(ctx, targets[i:i + BATCH])
    return {"changed": placed + suggested, "failed": []}


def _targets(ids: list[int] | None) -> list[int]:
    scope = " AND p.photo_id IN (SELECT value FROM json_each(?))" if ids is not None else ""
    return [r[0] for r in runtime.db().query(
        f"SELECT p.photo_id FROM PhotoIds p WHERE {_common.LIVE.format(col='p.photo_id')} AND NOT EXISTS "
        f"(SELECT 1 FROM PhotoGPS g WHERE g.photo_id = p.photo_id AND (g.status = 'approved' OR "
        f"(g.status = 'rejected' AND substr(g.reason, 1, {len(_positions.NOT_NEEDED)}) = '{_positions.NOT_NEEDED}')))"
        f"{scope} ORDER BY p.photo_id", [json.dumps(ids)] if ids is not None else [])]


def _local(value: str | None) -> datetime | None:
    if not value or "T" not in value:
        return None
    try:
        return datetime.fromisoformat(value[:19])
    except ValueError:
        return None


def _offset(text: str | None) -> timedelta | None:
    m = re.fullmatch(r"([+-])(\d\d):?(\d\d)", text or "")
    if not m:
        return None
    delta = timedelta(hours=int(m[2]), minutes=int(m[3]))
    return delta if m[1] == "+" else -delta


class _Suggester:
    """The anchors (camera GPS photos), day offsets and known place names, read once per job.

    offer_batch works out a batch's suggestions with reads only (each photo's place words read for the
    whole batch at once, by index), then writes them in one short transaction."""

    def __init__(self, words_only: bool = False) -> None:
        db = runtime.db()
        self.words_only = words_only
        self.window = timedelta(minutes=_common.neighbour_settings()[0])
        self.distance = _common.neighbour_settings()[1]
        self.anchors: list[tuple[datetime, int, float, float]] = []
        self.day_offset: dict[str, timedelta] = {}     # local day -> UTC offset seen on camera GPS times
        self.names: dict[int, str] = {}
        self.tracks = False
        # the camera-GPS anchors also settle ambiguous place words, so the import step reads them too
        rows = db.query("SELECT g.photo_id, g.latitude, g.longitude, g.gps_datetime, f.taken_local, "
                        "f.taken_utc_offset FROM PhotoGPS g JOIN PhotoFields f ON f.photo_id = g.photo_id "
                        "WHERE g.status = 'approved' AND g.method = 'camera' AND g.latitude IS NOT NULL")
        self.anchors = sorted((t, r["photo_id"], r["latitude"], r["longitude"]) for r in rows
                              if (t := _local(r["taken_local"])) is not None)
        for r in rows:
            t, gps = _local(r["taken_local"]), r["gps_datetime"]
            if t is not None and gps:
                self.day_offset.setdefault(r["taken_local"][:10],
                                           t - _common.parse_time("gps", gps).replace(tzinfo=None))
        if not words_only:
            self.names = {r["photo_id"]: (r["relative_path"] or r["file_name"] or "").replace("\\", "/").rsplit("/", 1)[-1]
                          for r in db.query("SELECT photo_id, relative_path, file_name FROM UniquePhotos "
                                            "WHERE photo_id IS NOT NULL")}
            self.tracks = db.query_one("SELECT 1 FROM TrackPoints LIMIT 1") is not None
        self.times = [a[0] for a in self.anchors]
        self.known: dict[str, tuple[str, str | None, str | None]] = {}
        # only approved positions count as known: an open (maybe wrong) suggestion must not vouch for itself
        for r in db.query("SELECT DISTINCT country, region, city FROM PhotoGPS WHERE country IS NOT NULL "
                          "AND status = 'approved'"):
            for level, name in (("city", r["city"]), ("region", r["region"]), ("country", r["country"])):
                if name:
                    self.known.setdefault(name.lower(), (r["country"], r["region"] if level != "country" else None,
                                                         r["city"] if level == "city" else None))

        # where the library is: approved spots (rounded to about 10 km) and saved places; its countries
        spots = {(round(r[0], 1), round(r[1], 1)) for r in db.query(
            "SELECT latitude, longitude FROM PhotoGPS WHERE status = 'approved' AND latitude IS NOT NULL")}
        spots |= {(round(r[0], 1), round(r[1], 1)) for r in db.query("SELECT latitude, longitude FROM SavedPlaces")}
        self.spots = sorted(spots)
        self.countries = {r[0] for r in db.query("SELECT DISTINCT country FROM PhotoGPS WHERE status = 'approved' "
                                                 "AND country IS NOT NULL")}

    def _withdraw(self, conn: sqlite3.Connection, pids: list[int], words: dict[int, Any],
                  fields: dict[int, Any]) -> dict[int, list[sqlite3.Row]]:
        """Open keyword/folder-word suggestions the place-word rule no longer gives (a far-off "Salem")."""
        out: dict[int, list[sqlite3.Row]] = {}
        for r in _rows(conn, "SELECT * FROM PhotoGPS WHERE photo_id IN ({}) AND status = 'suggested' "
                             "AND method = 'place_name'", pids):
            if not (r["reason"] or "").startswith(WORD_REASONS):
                continue
            f = fields.get(r["photo_id"])
            now = self._place_word(*words.get(r["photo_id"], ({}, [])), _local(f["taken_local"]) if f else None)
            if now is None or (now["country"], now["region"], now["city"]) != (r["country"], r["region"], r["city"]):
                out.setdefault(r["photo_id"], []).append(r)
        return out

    def offer_batch(self, ctx: RequestContext, pids: list[int]) -> int:
        """Offer each photo its first suggestion not offered before. Returns how many were offered."""
        db = runtime.db()
        conn = db.connection()
        fields = {r["photo_id"]: r for r in _rows(conn, "SELECT photo_id, taken_local, taken_utc_offset FROM "
                                                        "PhotoFields WHERE photo_id IN ({})", pids)}
        words = self._words(conn, pids)
        stale = self._withdraw(conn, pids, words, fields)
        ways: dict[int, list[dict[str, Any]]] = {}
        for pid in pids:
            f = fields.get(pid)
            taken = _local(f["taken_local"]) if f else None
            found = (self._place_word(*words.get(pid, ({}, [])), taken),) if self.words_only else \
                (self._track(f, taken), self._neighbour(taken), self._place_word(*words.get(pid, ({}, [])), taken))
            if any(found):
                ways[pid] = [w for w in found if w is not None]
        if not ways and not stale:
            return 0

        def write(c: sqlite3.Connection) -> int:
            for pid, rows in stale.items():
                for old in rows:
                    if c.execute("DELETE FROM PhotoGPS WHERE id = ? AND status = 'suggested'", (old["id"],)).rowcount:
                        record_change(ctx, c, "photo", pid, "place_suggestion", _positions.suggestion_of(old), None)
            offered: dict[int, list[sqlite3.Row]] = {}
            for r in _rows(c, "SELECT photo_id, method, latitude, longitude, country, region, city FROM PhotoGPS "
                              "WHERE photo_id IN ({}) AND status IN ('suggested', 'rejected')", list(ways)):
                offered.setdefault(r["photo_id"], []).append(r)
            n = 0
            for pid, found_ways in ways.items():
                for found in found_ways:
                    if any(_same(found, o) for o in offered.get(pid, [])):
                        continue
                    row = {**found, "photo_id": pid, "status": "suggested", "created_timestamp": utc_now()}
                    sid = c.execute(f"INSERT INTO PhotoGPS ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                                    tuple(row.values())).lastrowid
                    new = c.execute("SELECT * FROM PhotoGPS WHERE id = ?", (sid,)).fetchone()
                    record_change(ctx, c, "photo", pid, "place_suggestion", None, _positions.suggestion_of(new))
                    n += 1
                    break
            return n
        return db.write(write)

    def _words(self, conn: sqlite3.Connection, pids: list[int]) -> dict[int, tuple[dict[str, str], list[tuple[str, str]]]]:
        """Each photo's place fields (the kept copy first) and its keyword and folder-word clues, for a batch.
        A row's photo is its own photo_id, else its staged file's (EVIDENCE_PHOTO); read by index both ways."""
        out: dict[int, tuple[dict[str, str], list[tuple[str, str]]]] = {}
        tags = tuple(PLACE_FIELDS)
        marks = ", ".join("?" * len(tags))
        evidence = []
        for sql in ("SELECT e.photo_id AS pid, e.tag_name, e.value, IFNULL(s.is_kept, 0) AS kept, e.id "
                    "FROM MetadataEvidence e LEFT JOIN ImportStaging s ON s.id = e.staging_id "
                    f"WHERE e.photo_id IN ({{}}) AND e.tag_name IN ({marks}) AND e.value IS NOT NULL",
                    "SELECT s.photo_id AS pid, e.tag_name, e.value, s.is_kept AS kept, e.id "
                    "FROM ImportStaging s JOIN MetadataEvidence e ON e.staging_id = s.id "
                    f"WHERE s.photo_id IN ({{}}) AND e.photo_id IS NULL AND e.tag_name IN ({marks}) "
                    "AND e.value IS NOT NULL"):
            evidence += _rows(conn, sql, pids, tags)
        for r in sorted(evidence, key=lambda r: (-r["kept"], r["id"])):
            out.setdefault(r["pid"], ({}, []))[0].setdefault(PLACE_FIELDS[r["tag_name"]], r["value"].strip())
        clues = []
        for sql in ("SELECT e.photo_id AS pid, e.clue_type, e.value, e.id FROM EventClues e WHERE e.photo_id IN ({}) "
                    "AND e.clue_type IN ('keyword', 'folder_word')",
                    "SELECT s.photo_id AS pid, e.clue_type, e.value, e.id FROM ImportStaging s JOIN EventClues e "
                    "ON e.staging_id = s.id WHERE s.photo_id IN ({}) AND e.photo_id IS NULL "
                    "AND e.clue_type IN ('keyword', 'folder_word')"):
            clues += _rows(conn, sql, pids)
        for r in sorted(clues, key=lambda r: (r["clue_type"] != "keyword", r["id"])):
            out.setdefault(r["pid"], ({}, []))[1].append((r["clue_type"], r["value"]))
        return out

    def _track(self, f: Any, taken: datetime | None) -> dict[str, Any] | None:
        if taken is None or not self.tracks:
            return None
        offset = _offset(f["taken_utc_offset"]) or self.day_offset.get(f["taken_local"][:10])
        if offset is None:
            return None
        utc = taken - offset
        near = _tracks.near(utc.strftime("%Y-%m-%dT%H:%M:%SZ"), TRACK_GAP.total_seconds())
        if near is None:
            return None
        a, b = near
        ta, tb = (_common.parse_time("t", p["timestamp"]).replace(tzinfo=None) for p in near)
        share = 0.0 if tb == ta else (utc - ta) / (tb - ta)
        lat = a["latitude"] + (b["latitude"] - a["latitude"]) * share
        lon = a["longitude"] + (b["longitude"] - a["longitude"]) * share
        return _estimate("track", lat, lon, None,
                         f"On the track '{a['track_name']}' at {utc:%H:%M} UTC")

    def _neighbour(self, taken: datetime | None) -> dict[str, Any] | None:
        if taken is None or not self.anchors:
            return None
        i = bisect.bisect_left(self.times, taken)
        before = self.anchors[i - 1] if i > 0 else None
        after = self.anchors[i] if i < len(self.anchors) else None
        if before is None or after is None or taken - before[0] > self.window or after[0] - taken > self.window:
            return None
        apart = _common.distance_m(before[2], before[3], after[2], after[3])
        if apart > self.distance:
            return None
        near = before if taken - before[0] <= after[0] - taken else after
        minutes = int(abs((taken - near[0]).total_seconds()) // 60)
        word = "after" if near is before else "before"
        reason = (f"{minutes} minutes {word} {self.names.get(near[1]) or f'photo {near[1]}'}, "
                  f"{int(_common.distance_m(near[2], near[3], (before[2] + after[2]) / 2, (before[3] + after[3]) / 2))} m away")
        return _estimate("neighbour", (before[2] + after[2]) / 2, (before[3] + after[3]) / 2, near[1], reason)

    def _place_word(self, fields: dict[str, str], clues: list[tuple[str, str]],
                    taken: datetime | None = None) -> dict[str, Any] | None:
        if fields.get("country"):
            reason = "City, region and country in the metadata: " + ", ".join(
                v for v in (fields.get("city"), fields.get("region"), fields["country"]) if v)
            return _area(fields["country"], fields.get("region"), fields.get("city"), reason)
        for kind, value in clues:
            phrases = _WORDS.findall(value)
            # the whole value, its runs of words ("San Gimignano"), then each word alone ("Holiday Spain")
            for word in [value, *phrases, *(w for ph in phrases for w in re.split(r"[ '\-]", ph))]:
                found = self._name(word.strip(), taken)
                if found is not None:
                    what = "Keyword" if kind == "keyword" else "Folder word"
                    return _area(*found[0], f"{what} '{word.strip()}'{found[1]}")
        return None

    def _name(self, word: str, taken: datetime | None = None) -> tuple[tuple[str, str | None, str | None], str] | None:
        """The place a word names and a note on how it was chosen, or None when it is unclear."""
        if len(word) < 3:
            return None
        found = _names.candidates(word, set(self.known))
        if not found:
            k = self.known.get(word.lower())
            return (k, "") if k else None
        p, note = self._pick(found, taken)
        if p is None:
            return None
        return (p.country, p.region, p.city), note

    def _pick(self, found: list[Any], taken: datetime | None) -> tuple[Any, str]:
        near = self._near_in_time(taken)
        if near:      # camera GPS the same days: the place must be near them, the nearest one wins
            fits = sorted((min(_common.distance_m(p.latitude, p.longitude, a, b) for a, b in near), i, p)
                          for i, p in enumerate(found))
            fits = [f for f in fits if f[0] <= WORD_NEAR_M]
            if not fits:
                return None, ""
            return fits[0][2], (" (the place of that name nearest the photos taken the same days)"
                                if len(found) > 1 else "")
        if len(found) == 1:
            return found[0], ""
        close = [p for p in found if self._near_library(p)]
        if len(close) == 1:
            return close[0], " (the place of that name near your other photos)"
        if not close:
            home = [p for p in found if p.country in self.countries]
            if len(home) == 1:
                return home[0], " (the place of that name in a country your photos are in)"
        return None, ""     # several places fit, or none: no guess

    def _near_in_time(self, taken: datetime | None) -> list[tuple[float, float]]:
        if taken is None or not self.anchors:
            return []
        lo = bisect.bisect_left(self.times, taken - WORD_DAYS)
        hi = bisect.bisect_right(self.times, taken + WORD_DAYS)
        return [(a[2], a[3]) for a in self.anchors[lo:hi]]

    def _near_library(self, p: Any) -> bool:
        return any(abs(lat - p.latitude) < 5 and _common.distance_m(p.latitude, p.longitude, lat, lon) <= WORD_NEAR_M
                   for lat, lon in self.spots)


def _rows(conn: sqlite3.Connection, sql: str, ids: list[int], extra: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    """sql with "IN ({})" filled for ids (at most 500 a query), then the extra parameters."""
    out: list[sqlite3.Row] = []
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        out += conn.execute(sql.format(", ".join("?" * len(chunk))), (*chunk, *extra)).fetchall()
    return out


def _estimate(method: str, lat: float, lon: float, based_on: int | None, reason: str) -> dict[str, Any]:
    country, region, city = _names.reverse(lat, lon)
    return {"latitude": lat, "longitude": lon, "precision": "estimated", "method": method, "reliability": "high",
            "based_on_photo_id": based_on, "reason": reason, "country": country, "region": region, "city": city}


def _area(country: str, region: str | None, city: str | None, reason: str) -> dict[str, Any]:
    return {"latitude": None, "longitude": None, "precision": "area", "method": "place_name",
            "reliability": "area_only", "reason": reason, "country": country, "region": region, "city": city}


def _same(new: dict[str, Any], old: sqlite3.Row) -> bool:
    if new["method"] != old["method"]:
        return False
    if new["latitude"] is None or old["latitude"] is None:
        return (new["country"], new["region"], new["city"]) == (old["country"], old["region"], old["city"])
    return _common.distance_m(new["latitude"], new["longitude"], old["latitude"], old["longitude"]) < 1.0


def start(ctx: RequestContext, photo_ids: Any) -> int:
    if photo_ids is not None:
        photo_ids = [p for p in _common.check_ids(photo_ids) if isinstance(p, int)]
    return runtime.jobs().submit(ctx, JOB_TYPE, {"photo_ids": photo_ids})


# -- the review window -----------------------------------------------------
def _open(filters: dict[str, Any]) -> list[sqlite3.Row]:
    conds, params = ["g.status = 'suggested'", _common.LIVE.format(col="g.photo_id")], []
    for key in ("method", "reliability", "precision"):
        if filters.get(key) is not None:
            conds.append(f"g.{key} = ?")
            params.append(filters[key])
    for key, op in (("date_from", ">="), ("date_to", "<=")):
        value = filters.get(key)
        if value is not None:
            _common.parse_time(key, value)
            conds.append(f"substr(IFNULL(f.taken_local, ''), 1, ?) {op} ?")
            params += [len(value), value]
    if filters.get("camera") is not None:
        conds.append("(f.camera_model = ? OR trim(IFNULL(f.camera_make, '') || ' ' || IFNULL(f.camera_model, '')) = ?)")
        params += [filters["camera"]] * 2
    return runtime.db().query(f"SELECT g.*, f.taken_local FROM PhotoGPS g JOIN PhotoFields f ON f.photo_id = g.photo_id "
                              f"WHERE {' AND '.join(conds)} ORDER BY IFNULL(f.taken_local, '~'), g.id", params)


def _group_id(r: sqlite3.Row) -> str:
    return f"{(r['taken_local'] or 'undated')[:10]}|{r['method']}|{r['reliability'] or 'none'}"


def _day_words(day: str) -> str:
    """'2019-06-14' -> '14 June 2019'; '1987-08' -> 'August 1987'; 'undated' -> 'No date'."""
    parts = day.split("-")
    if day == "undated" or not all(p.isdigit() for p in parts):
        return "No date"
    month = MONTHS[int(parts[1]) - 1] if len(parts) > 1 and 1 <= int(parts[1]) <= 12 else ""
    return " ".join(p for p in (str(int(parts[2])) if len(parts) > 2 else "", month, parts[0]) if p)


def groups(filters: dict[str, Any], cursor: str | None, page_size: int | None) -> Page[LocationGroup]:
    found: dict[str, dict[str, Any]] = {}
    places: dict[str, dict[str, int]] = {}
    for r in _open(filters):
        gid = _group_id(r)
        g = found.setdefault(gid, {"group_id": gid, "method": r["method"], "reliability": r["reliability"] or "none",
                                   "count": 0, "first_taken": r["taken_local"], "last_taken": r["taken_local"]})
        g["count"] += 1
        if r["taken_local"]:
            g["first_taken"] = min(filter(None, [g["first_taken"], r["taken_local"]]))
            g["last_taken"] = max(filter(None, [g["last_taken"], r["taken_local"]]))
        name = r["city"] or r["region"] or r["country"]
        if name:
            places.setdefault(gid, {})[name] = places.setdefault(gid, {}).get(name, 0) + 1
    for gid, g in found.items():
        where = max(places[gid].items(), key=lambda kv: kv[1])[0] if gid in places else METHOD_WORDS.get(g["method"], "")
        g["label"] = f"{_day_words(gid.split('|')[0])}, {where}".rstrip(", ")
    items = sorted(found.values(), key=lambda g: [RELIABILITY_ORDER[g["reliability"]], -g["count"], g["group_id"]])
    return _common.page(items, lambda g: [RELIABILITY_ORDER[g["reliability"]], -g["count"], g["group_id"]],
                        cursor, page_size)


def suggestions(group_id: Any, cursor: str | None, page_size: int | None) -> Page[LocationSuggestion]:
    if not isinstance(group_id, str) or group_id.count("|") != 2:
        raise not_found("location group", group_id)
    rows = [r for r in _open({"method": group_id.split("|")[1]}) if _group_id(r) == group_id]
    if not rows:
        raise not_found("location group", group_id)
    got = _common.page(rows, lambda r: [r["taken_local"] or "~", r["id"]], cursor, page_size)
    cells = {s["photo_id"]: s for s in _common.summaries([r["photo_id"] for r in got["items"]])}
    return {**got, "items": [{  # type: ignore[typeddict-item]
        "suggestion_id": r["id"], "photo": cells[r["photo_id"]], "latitude": r["latitude"], "longitude": r["longitude"],
        "precision": r["precision"], "method": r["method"], "reliability": r["reliability"] or "none",
        "reason": r["reason"] or "", "based_on_photo_ids": [r["based_on_photo_id"]] if r["based_on_photo_id"] else [],
        "country": r["country"], "region": r["region"], "city": r["city"]} for r in got["items"]]}


def check_filters(method: Any, reliability: Any, precision: Any) -> None:
    for field, value, allowed in (("method", method, ("camera", "neighbour", "track", "place_name", "saved_place",
                                                       "area", "operator")),
                                  ("reliability", reliability, tuple(RELIABILITY_ORDER)),
                                  ("precision", precision, ("exact", "estimated", "area", "operator"))):
        if value is not None and value not in allowed:
            raise invalid(field, f"must be one of {', '.join(allowed)}")
