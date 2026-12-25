"""The Find similar photos job (type find_similar): missing perceptual hashes first, then the
time-window grouping over the whole archive, a date range or a selection (Spec 3, Similar
photos, "Two ways to run it").

1. Hashes. Every photo of the scope whose current revision has no perceptual hash gets one
   from its archive file (UniquePhotos.perceptual_hash, see the note below). A file that
   cannot be decoded (a video, a damaged file) stays without one and is not a failure.
2. Grouping. The scope's shots and the archive's shots taken within the time window of them
   are sorted by time; two shots link when they are within the window and their hashes differ
   by at most the threshold, transitively (a burst chains). A shot with a date but no time of
   day links with the shots of the same day by look alone, only as a near copy (at most
   min(threshold, 6) bits apart, CC-100); it never links with another day. A cluster needs two photos and at
   least one of the scope. Two photos that already share a settled or kept-all group never
   link again, so a decided stack is not offered again.
3. Each cluster extends the open group it touches (the oldest, when several) or forms a new
   one. The suggested pick is the sharpest member, worked out again when a group grows, and
   each member's closeness is its distance to the pick. Nothing is ever decided here.
4. PhotoIssues 'similar_stack' (L4's own issue kind) is put in step with the open groups.
   Groups are saved in batches; sharpness is measured before each batch's write, so the
   database is never held while files are read.

The job writes nothing but derived data (hashes, suggestions), so it is safe to run again
and resumes by starting over. Ownership note: UniquePhotos belongs to C5, but no C5
function fills a missing perceptual hash; L4 writes only that column, only where it is NULL.
"""
from __future__ import annotations

import bisect
import sqlite3
from datetime import date, timedelta
from typing import Any

import numpy as np

from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError, invalid
from core.contracts.shapes import JobId, PhotoId
from core.db.connection import utc_now
from core.shared import runtime, similar_log, storage
from core.shared.jobs import JobHandle
from core.similar._common import CURRENT, IN_VAULT, STACKED, Shot, date_only_bits, library_shots, settings_row
from core.shared.image_hash import sharpness
from core.similar._hashing import as_array, bits, distances, phash_file

JOB_TYPE = "find_similar"
MAX_IDS = 10_000
_BATCH = 200


# -- the request -------------------------------------------------------------------------

def _check_date(field: str, value: Any) -> None:
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        raise invalid(field, "must be an ISO 8601 date (YYYY-MM-DD)") from None


def start(ctx: RequestContext, scope: str, date_from: str | None, date_to: str | None,
          photo_ids: list[PhotoId] | None) -> JobId:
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
        if not isinstance(photo_ids, list) or not photo_ids:
            raise invalid("photo_ids", "at least one photo is needed")
        if len(photo_ids) > MAX_IDS:
            raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
        if not all(isinstance(p, int) and not isinstance(p, bool) for p in photo_ids):
            raise invalid("photo_ids", "must be photo IDs")
    elif photo_ids is not None:
        raise invalid("photo_ids", "photo IDs are only for the photos scope")
    params = {"scope": scope, "date_from": date_from, "date_to": date_to,
              "photo_ids": sorted(set(photo_ids)) if photo_ids else None}
    return runtime.jobs().submit(ctx, JOB_TYPE, params)


def _scope_sql(params: dict[str, Any]) -> tuple[str, tuple[Any, ...]]:
    if params["scope"] == "date_range":
        return "AND substr(u.create_datetime, 1, 10) BETWEEN ? AND ?", (params["date_from"], params["date_to"])
    if params["scope"] == "photos":
        ids = params["photo_ids"]
        return f"AND u.photo_id IN ({','.join('?' * len(ids))})", tuple(ids)
    return "", ()


# -- 1. hashes ---------------------------------------------------------------------------

def _hash_scope(where: str, params: tuple[Any, ...]) -> tuple[str, tuple[Any, ...]]:
    """Photos that need a hash: the scope's, and for a date range or a selection also the photos
    taken on the same days or the day either side, where its time-window neighbours are."""
    if not where:
        return "", ()
    days = {r[0] for r in runtime.db().query(
        f"SELECT DISTINCT substr(u.create_datetime, 1, 10) FROM UniquePhotos u WHERE {CURRENT} {where} "
        f"AND length(u.create_datetime) >= 10", params)}
    near = sorted({(date.fromisoformat(d) + timedelta(days=k)).isoformat() for d in days if _is_day(d)
                   for k in (-1, 0, 1)})
    if not near:
        return where, params
    return (f"AND ({where.removeprefix('AND ')} OR substr(u.create_datetime, 1, 10) IN ({','.join('?' * len(near))}))",
            (*params, *near))


def _is_day(text: str) -> bool:
    try:
        date.fromisoformat(text)
        return True
    except ValueError:
        return False


def _make_hashes(handle: JobHandle, where: str, params: tuple[Any, ...]) -> int:
    db = runtime.db()
    where, params = _hash_scope(where, params)
    rows = db.query(
        f"SELECT u.file_hash, u.root_id, u.relative_path FROM UniquePhotos u "
        f"LEFT JOIN PhotoFields f ON f.photo_id = u.photo_id "
        f"WHERE u.perceptual_hash IS NULL AND {CURRENT} AND NOT {IN_VAULT} "
        f"AND COALESCE(f.media_kind, u.storage_type, 'photo') != 'video' {where} ORDER BY u.photo_id", params)
    made = 0
    for start in range(0, len(rows), _BATCH):
        handle.stop_if_asked()
        found = []
        for r in rows[start:start + _BATCH]:
            if r["root_id"] is None or not r["relative_path"]:
                continue
            try:
                h = phash_file(storage.resolve(db, r["root_id"], r["relative_path"]))
            except ServiceError:
                h = None
            if h is not None:
                found.append((h, r["file_hash"]))
        if found:
            db.write(lambda c: c.executemany(
                "UPDATE UniquePhotos SET perceptual_hash = ? WHERE file_hash = ? AND perceptual_hash IS NULL", found))
        made += len(found)
        handle.progress(min(start + _BATCH, len(rows)), len(rows), f"Perceptual hashes made: {made}")
    return made


# -- 2. clusters -------------------------------------------------------------------------

def _decided_pairs(conn: sqlite3.Connection) -> set[tuple[int, int]]:
    """Photo pairs that already share a settled or kept-all similar group."""
    rows = conn.execute("SELECT a.photo_id, b.photo_id FROM SimilarGroups g "
                        "JOIN SimilarGroupMembers a ON a.group_id = g.id "
                        "JOIN SimilarGroupMembers b ON b.group_id = g.id AND b.photo_id > a.photo_id "
                        "WHERE g.kind = 'similar' AND g.status != 'open'").fetchall()
    return {(r[0], r[1]) for r in rows}


def _neighbours(own: list[Shot], everyone: list[Shot], window: timedelta) -> list[Shot]:
    """The scope's shots plus every other shot taken within the window of one of them, and the shots
    of the days a date-only shot of the scope was taken (date-only shots of those days too)."""
    ids = {s.photo_id for s in own}
    times = sorted(s.taken for s in own if s.taken is not None)
    own_days = {s.day for s in own if s.day is not None}
    loose_days = {s.day for s in own if s.date_only}
    extra = []
    for s in everyone:
        if s.photo_id in ids:
            continue
        if s.day is not None and (s.day in loose_days or (s.date_only and s.day in own_days)):
            extra.append(s)
            continue
        if s.taken is None:
            continue
        i = bisect.bisect_left(times, s.taken - window)
        if i < len(times) and times[i] <= s.taken + window:
            extra.append(s)
    return own + extra


def clusters(shots: list[Shot], own: set[int], window: timedelta, threshold: int,
             decided: set[tuple[int, int]]) -> list[list[Shot]]:
    """Timed shots link within the window and the threshold; a date-only shot links with any shot of
    the same day that is a near copy (date_only_bits), so it joins or forms stacks the usual way."""
    timed = sorted((s for s in shots if s.taken is not None), key=lambda s: (s.taken, s.photo_id))
    loose = sorted((s for s in shots if s.date_only), key=lambda s: s.photo_id)
    shots = timed + loose
    times = [s.taken for s in timed]
    hashes = as_array([s.phash for s in shots])
    parent = list(range(len(shots)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def link(i: int, j: int) -> None:
        pair = (min(shots[i].photo_id, shots[j].photo_id), max(shots[i].photo_id, shots[j].photo_id))
        if pair not in decided:
            parent[root(j)] = root(i)

    for i, s in enumerate(timed):
        end = bisect.bisect_right(times, s.taken + window)  # type: ignore[operator]
        if end <= i + 1:
            continue
        for j in (i + 1 + np.nonzero(distances(s.phash, hashes[i + 1:end]) <= threshold)[0]).tolist():
            link(i, j)
    if loose:
        strict = date_only_bits(threshold)
        by_day: dict[str, list[int]] = {}
        for i, s in enumerate(shots):
            if s.day is not None:
                by_day.setdefault(s.day, []).append(i)
        for i in range(len(timed), len(shots)):
            day = [j for j in by_day.get(shots[i].day or "", []) if j != i]
            if not day:
                continue
            d = distances(shots[i].phash, hashes[day])
            for k in np.nonzero(d <= strict)[0].tolist():
                link(i, day[k])
    groups: dict[int, list[Shot]] = {}
    for i, s in enumerate(shots):
        groups.setdefault(root(i), []).append(s)
    return [g for g in groups.values() if len(g) > 1 and any(s.photo_id in own for s in g)]


# -- 3. groups ---------------------------------------------------------------------------

def _path(db: Any, s: Shot) -> Any:
    if s.root_id is None or not s.relative_path:
        return None
    try:
        return storage.resolve(db, s.root_id, s.relative_path)
    except ServiceError:
        return None


def _save(conn: sqlite3.Connection, cluster: list[Shot], shots: dict[int, Shot], sharp: dict[int, float]) -> bool:
    """Extend the open group the cluster touches, or form one. True when a group was formed or grew.
    sharp holds the cluster's sharpness, worked out before the write; a member found only in the
    database (an earlier member of the open group) is measured here."""
    ids = [s.photo_id for s in cluster]
    marks = ",".join("?" * len(ids))
    open_of = {r[0]: r[1] for r in conn.execute(
        f"SELECT m.photo_id, MIN(g.id) FROM SimilarGroupMembers m JOIN SimilarGroups g ON g.id = m.group_id "
        f"WHERE g.kind = 'similar' AND g.status = 'open' AND m.photo_id IN ({marks}) GROUP BY m.photo_id", ids)}
    new = [pid for pid in ids if pid not in open_of]
    if not new:
        return False
    if open_of:
        gid = min(open_of.values())
    else:
        gid = conn.execute("INSERT INTO SimilarGroups (kind, pick_photo_id, status, created_timestamp, made_with) "
                           "VALUES ('similar', NULL, 'open', ?, ?)", (utc_now(), similar_log.made_with(conn))).lastrowid
    conn.executemany("INSERT OR IGNORE INTO SimilarGroupMembers (group_id, photo_id, closeness_bits) VALUES (?, ?, 0)",
                     [(gid, pid) for pid in new])
    members = [r[0] for r in conn.execute("SELECT photo_id FROM SimilarGroupMembers WHERE group_id = ?", (gid,))]
    for pid in members:
        if pid not in sharp:
            sharp[pid] = (sharpness(_path(runtime.db(), shots[pid])) if pid in shots else None) or -1.0
    pick = max(members, key=lambda pid: (sharp[pid], -pid))
    conn.execute("UPDATE SimilarGroups SET pick_photo_id = ? WHERE id = ?", (pick, gid))
    if pick in shots:
        conn.executemany("UPDATE SimilarGroupMembers SET closeness_bits = ? WHERE group_id = ? AND photo_id = ?",
                         [(bits(shots[pick].phash, shots[pid].phash), gid, pid) for pid in members if pid in shots])
    return True


def sync_issues(conn: sqlite3.Connection) -> None:
    """PhotoIssues 'similar_stack' (L4's own kind): exactly the photos still in the archive of the open
    similar groups that hold two or more of them (CC-046)."""
    conn.execute(f"DELETE FROM PhotoIssues WHERE issue = 'similar_stack' AND photo_id NOT IN ({STACKED})")
    conn.execute(f"INSERT OR IGNORE INTO PhotoIssues (photo_id, issue, created_timestamp) "
                 f"SELECT DISTINCT photo_id, 'similar_stack', ? FROM ({STACKED})", (utc_now(),))


# -- the job -----------------------------------------------------------------------------

def run(handle: JobHandle) -> dict[str, Any]:
    db = runtime.db()
    where, params = _scope_sql(handle.params)
    made = _make_hashes(handle, where, params)
    handle.stop_if_asked()
    handle.progress(0, None, "Grouping similar photos")
    _, window_s, threshold = settings_row()
    window = timedelta(seconds=window_s)
    conn = db.connection()
    everyone = library_shots(conn)
    if handle.params["scope"] == "archive":
        own, shots = everyone, everyone
    else:
        own = library_shots(conn, where, params)
        shots = _neighbours(own, everyone, window)
    found = clusters(shots, {s.photo_id for s in own}, window, threshold, _decided_pairs(conn))
    by_id = {s.photo_id: s for s in everyone}
    groups = 0
    for start in range(0, len(found), _BATCH):
        handle.stop_if_asked()
        batch = found[start:start + _BATCH]
        sharp = {s.photo_id: sharpness(_path(db, s)) or -1.0 for cluster in batch for s in cluster}

        def write(c: sqlite3.Connection) -> int:
            n = sum(1 for cluster in batch if _save(c, cluster, by_id, sharp))
            sync_issues(c)
            return n

        groups += db.write(write)
        handle.progress(min(start + _BATCH, len(found)), len(found), f"Similar groups found: {groups}")
    if not found:
        db.write(sync_issues)
    handle.progress(len(found), len(found), f"Similar groups found: {groups}")
    return {"changed": groups, "failed": [], "hashes_made": made, "groups_found": groups}
