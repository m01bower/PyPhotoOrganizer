"""Needs review lists: queue counts, groups, the photos of a group, and one photo's question
(Spec 3, Step 9; Spec 7, Needs review and Issues box).

What: one SQL view of every photo in review (its newest UnreliableDates row joined to
its current archive revision, fields and original folder); the filters, groupings,
sorting and paging run on it in SQL.
Why: the Needs review section stays quick at hundreds of thousands of rows.
Outcome: plain data for the sidebar, the group list, the open group and the Issues box.

Rules:
- A photo waits in review while its review status is Pending; a photo picked for the
  spot-check (flag spot_check, not yet checked) waits only in the spot-check queue.
- While a photo waits, its score and level are the scorer's (UnreliableDates); once
  decided, the photo's own (UniquePhotos).
- Before 1900 is a queue of its own, at any score.
"""
from __future__ import annotations

import json
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page, PhotoId
import core.dates.service as dates
import core.filters.service as filters
from core.review import _common as c
from core.review import _state
from core.shared import date_queue, date_unknown, live, runtime

_CAMERA = ("CASE WHEN camera_model IS NULL OR camera_model = '' THEN NULL "
           "WHEN camera_make IS NULL OR lower(substr(camera_model, 1, length(camera_make))) = lower(camera_make) "
           "THEN camera_model ELSE camera_make || ' ' || camera_model END")

BASE = f"""
SELECT ud.photo_id AS pid, ud.review_status AS status, ud.flag_reason, ud.date_source AS ud_source,
       ud.suggested_date, ud.suggested_precision, ud.suggested_is_limit,
       CASE WHEN {date_queue.in_spot('ud')} THEN 1 ELSE 0 END AS in_spot,
       CASE WHEN ud.review_status = 'Pending' THEN COALESCE(ud.date_score, u.date_score) ELSE u.date_score END AS score,
       CASE WHEN ud.review_status = 'Pending' THEN COALESCE(ud.date_level, u.date_level) ELSE u.date_level END AS level,
       u.import_session_id AS session_id, u.date_source, u.date_precision,
       COALESCE(f.taken_local, u.create_datetime) AS taken_local,
       f.camera_make, f.camera_model, pf.folder_path AS folder, COALESCE(fr.reliability, 0.5) AS reliability
FROM UnreliableDates ud
JOIN UniquePhotos u ON u.file_hash = ({_state.CURRENT_REVISION.format(pid='ud.photo_id')})
LEFT JOIN PhotoFields f ON f.photo_id = ud.photo_id
LEFT JOIN PhotoFolders pf ON pf.photo_id = ud.photo_id AND pf.is_original = 1
LEFT JOIN FolderReliability fr ON fr.folder_path = pf.folder_path
WHERE ud.photo_id IS NOT NULL
  AND {date_queue.newest('ud')}
  AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = ud.photo_id AND COALESCE(d.is_restored, 0) = 0)
  AND ud.photo_id NOT IN ({live.PAIRED_CLIPS})
"""
_ROWS = f"SELECT b.*, {_CAMERA.replace('camera_', 'b.camera_')} AS camera FROM ({BASE}) b"

_PENDING = "(status = 'Pending' AND in_spot = 0)"
_QUEUE_SQL = {
    **{q: f"({_PENDING} AND level = {lv})" for q, lv in c.QUEUE_LEVEL.items()},
    "before_1900": f"({_PENDING} AND (flag_reason = 'before_1900' OR "
                   "(suggested_date IS NOT NULL AND suggested_date < '1900')))",
    "spot_check": "(in_spot = 1)",
}

_GROUP_KEY = {
    "folder": "COALESCE(folder, '')",
    "camera_batch": "COALESCE(camera, '') || '|' || COALESCE(folder, '')",
    "tag_or_album": ("COALESCE('tag:' || (SELECT MIN(t.tag_path) FROM PhotoTags t WHERE t.photo_id = pid "
                     "AND t.removed_timestamp IS NULL), 'album:' || (SELECT MIN(a.album_name) FROM Albums a "
                     "WHERE a.id IN (SELECT album_id FROM AlbumMembers WHERE photo_id = pid UNION "
                     "SELECT album_id FROM AlbumPhotos WHERE photo_id = pid)), '')"),
    "import_session": "COALESCE(session_id, '')",
    "duplicate_group": ("COALESCE('g:' || (SELECT MIN(g.id) FROM SimilarGroupMembers m JOIN SimilarGroups g "
                        "ON g.id = m.group_id WHERE m.photo_id = pid AND g.kind = 'duplicate'), 'p:' || pid)"),
    "time": ("CASE WHEN COALESCE(taken_local, suggested_date) IS NULL THEN '' "
             "WHEN length(COALESCE(taken_local, suggested_date)) >= 13 THEN "
             "substr(COALESCE(taken_local, suggested_date), 1, 11) || "
             "printf('%02d', (CAST(substr(COALESCE(taken_local, suggested_date), 12, 2) AS INTEGER) / 3) * 3) "
             "ELSE COALESCE(taken_local, suggested_date) END"),
}


# -- filters ---------------------------------------------------------------------------


def _list_of(f: dict[str, Any], key: str, kind: type, allowed: tuple | None = None) -> list[Any]:
    v = f[key]
    if not isinstance(v, list) or any(not isinstance(x, kind) or isinstance(x, bool) for x in v):
        raise invalid(f"filter.{key}", "must be a list")
    if allowed is not None and any(x not in allowed for x in v):
        raise invalid(f"filter.{key}", f"unknown value; use {', '.join(map(str, allowed))}")
    return v


def _number(f: dict[str, Any], key: str, lo: float, hi: float | None, whole: bool) -> Any:
    v = f[key]
    kinds = (int,) if whole else (int, float)
    if not isinstance(v, kinds) or isinstance(v, bool) or v < lo or (hi is not None and v > hi):
        raise invalid(f"filter.{key}", f"must be a {'whole ' if whole else ''}number from {lo}"
                                       + (f" to {hi}" if hi is not None else ""))
    return v


def where(ctx: RequestContext, f: Any) -> tuple[str, list[Any]]:
    """A ReviewFilter as SQL over the rows of _ROWS, with its parameters. INVALID_INPUT on a bad filter."""
    from core.review.service import ReviewFilter
    if f is None:
        f = {}
    if not isinstance(f, dict):
        raise invalid("filter", "a filter is a set of keys and values")
    unknown = set(f) - set(ReviewFilter.__annotations__)
    if unknown:
        raise invalid("filter", f"unknown filter keys: {sorted(unknown)}")
    sql: list[str] = []
    args: list[Any] = []
    if "queue" in f:
        if f["queue"] not in c.QUEUES:
            raise invalid("filter.queue", "unknown queue")
        sql.append(_QUEUE_SQL[f["queue"]])
    else:
        statuses = _list_of(f, "review_statuses", str, c.STATUSES) if "review_statuses" in f else ["Pending"]
        parts = [_PENDING] if "Pending" in statuses else []
        others = [s for s in statuses if s != "Pending"]
        if others:
            parts.append(f"status IN ({','.join('?' * len(others))})")
            args += others
        sql.append(f"({' OR '.join(parts)})" if parts else "0")
    if f.get("levels"):
        levels = _list_of(f, "levels", int, (1, 2, 3, 4, 5))
        sql.append(f"level IN ({','.join('?' * len(levels))})")
        args += levels
    if "score_min" in f:
        sql.append("COALESCE(score, 0) >= ?")
        args.append(_number(f, "score_min", 0, 100, True))
    if "score_max" in f:
        sql.append("COALESCE(score, 0) <= ?")
        args.append(_number(f, "score_max", 0, 100, True))
    if "conflict" in f:
        if not isinstance(f["conflict"], bool):
            raise invalid("filter.conflict", "must be true or false")
        sql.append(("" if f["conflict"] else "NOT ") + "(level = 4 OR EXISTS (SELECT 1 FROM PhotoIssues i "
                   "WHERE i.photo_id = pid AND i.issue = 'dates_disagree'))")
    if f.get("flags"):
        flags = _list_of(f, "flags", str, c.FLAGS)
        sql.append(f"EXISTS (SELECT 1 FROM PhotoIssues i WHERE i.photo_id = pid AND i.issue IN "
                   f"({','.join('?' * len(flags))}))")
        args += flags
    if "folder_reliability_min" in f:
        sql.append("reliability >= ?")
        args.append(_number(f, "folder_reliability_min", 0, 1, False))
    if "related_min" in f:
        sql.append("(SELECT COUNT(*) FROM PhotoFolders p2 JOIN PhotoFields f2 ON f2.photo_id = p2.photo_id "
                   "WHERE p2.folder_path = folder AND p2.is_original = 1 AND f2.taken_local IS NOT NULL) >= ?")
        args.append(_number(f, "related_min", 0, None, True))
    for key in ("camera", "session_id", "accepted_by"):
        if key in f and (not isinstance(f[key], str) or not f[key].strip()):
            raise invalid(f"filter.{key}", "must be text")
    if "camera" in f:
        sql.append("(lower(camera) = lower(?) OR lower(camera_model) = lower(?))")
        args += [f["camera"].strip()] * 2
    if "source_root_id" in f:
        sql.append("EXISTS (SELECT 1 FROM ImportStaging s WHERE s.photo_id = pid AND s.source_root_id = ?)")
        args.append(_number(f, "source_root_id", 1, None, True))
    if "session_id" in f:
        sql.append("(session_id = ? OR EXISTS (SELECT 1 FROM ImportStaging s WHERE s.photo_id = pid "
                   "AND s.session_id = ?))")
        args += [f["session_id"]] * 2
    if "accepted_by" in f:
        sql.append("(date_source = ? OR ud_source = ? OR flag_reason = ?)")
        args += [f["accepted_by"]] * 3
    if f.get("status_keywords"):
        words = [w.strip().casefold() for w in _list_of(f, "status_keywords", str)]
        marks = ",".join("?" * len(words))
        sql.append(f"EXISTS (SELECT 1 FROM PhotoTags t WHERE t.photo_id = pid AND t.removed_timestamp IS NULL "
                   f"AND (casefold(t.tag) IN ({marks}) OR casefold(t.tag_path) IN ({marks})))")
        args += words * 2
    if "filter_id" in f:
        sql.append("pid IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(_saved_filter_ids(ctx, _number(f, "filter_id", 1, None, True))))
    return " AND ".join(sql) or "1", args


def _saved_filter_ids(ctx: RequestContext, filter_id: int) -> list[int]:
    """Every photo a saved filter finds, photos still in review included."""
    saved = filters.get_saved_filter(ctx, filter_id)
    query = {**saved["filter"], "include_in_review": True}
    ids: list[int] = []
    cursor: str | None = None
    while True:
        got = filters.list_photos(ctx, query, cursor=cursor, page_size=1000)
        ids += [p["photo_id"] for p in got["items"]]
        cursor = got["next_cursor"]
        if not cursor:
            return ids


# -- photo summaries ----------------------------------------------------------------


def summaries(pids: list[int]) -> dict[int, dict[str, Any]]:
    """PhotoSummary for each photo ID that exists."""
    if not pids:
        return {}
    rows = runtime.db().query(
        f"SELECT p.photo_id, p.thumbnail_version, u.file_hash, u.relative_path, u.file_name, u.date_precision, "
        f"u.date_source, u.date_level, u.create_datetime, f.media_kind, f.taken_local, f.taken_utc_offset, "
        f"m.rating, m.color_label, "
        f"EXISTS (SELECT 1 FROM TriageActions t WHERE t.photo_id = p.photo_id AND t.action_type = 'favorite' "
        f"AND t.unmarked_timestamp IS NULL) AS fav, "
        f"EXISTS (SELECT 1 FROM TriageActions t WHERE t.photo_id = p.photo_id AND t.action_type = 'delete' "
        f"AND t.unmarked_timestamp IS NULL) AS red, "
        f"(SELECT d.review_status FROM UnreliableDates d WHERE d.photo_id = p.photo_id ORDER BY d.id DESC LIMIT 1) AS rs, "
        f"EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = p.photo_id AND COALESCE(d.is_restored, 0) = 0) AS vault, "
        f"s.original_filename, s.suggested_date, s.date_precision AS s_precision, s.date_is_limit, "
        f"s.date_level AS s_level, s.media_kind AS s_kind, s.file_hash AS s_hash "
        f"FROM PhotoIds p "
        f"LEFT JOIN UniquePhotos u ON u.file_hash = ({_state.CURRENT_REVISION.format(pid='p.photo_id')}) "
        f"LEFT JOIN PhotoFields f ON f.photo_id = p.photo_id "
        f"LEFT JOIN PhotoMarks m ON m.photo_id = p.photo_id "
        f"LEFT JOIN ImportStaging s ON s.id = (SELECT MAX(x.id) FROM ImportStaging x WHERE x.photo_id = p.photo_id "
        f"AND x.is_kept = 1) "
        f"WHERE p.photo_id IN (SELECT value FROM json_each(?))", (json.dumps(pids),))
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        archived = r["file_hash"] is not None
        if archived:
            t = c.taken(r["taken_local"] or r["create_datetime"], r["date_precision"], r["date_source"],
                        offset=r["taken_utc_offset"])
            name = (r["relative_path"] or r["file_name"] or "").rsplit("/", 1)[-1]
        else:
            given = date_unknown.given(runtime.db().connection(), r["photo_id"])     # decided while waiting
            t = c.taken(r["suggested_date"], r["s_precision"], "operator" if given else "camera",
                        bool(r["date_is_limit"]))
            name = r["original_filename"] or ""
        out[r["photo_id"]] = {
            "photo_id": r["photo_id"], "file_name": name,
            "media_kind": r["media_kind"] or r["s_kind"] or "photo", "taken": t,
            "rating": r["rating"] or 0, "colour_label": r["color_label"], "favourite": bool(r["fav"]),
            "red_x": bool(r["red"]), "review_status": r["rs"],
            "date_level": r["date_level"] if archived else r["s_level"],
            "stage": "in_vault" if r["vault"] else "archived" if archived else "queued",
            "thumbnail_version": r["thumbnail_version"], "file_hash": r["file_hash"] or r["s_hash"] or ""}
    return out


def flags_of(pids: list[int]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {p: [] for p in pids}
    marks = ",".join("?" * len(c.FLAGS))
    for r in runtime.db().query(f"SELECT photo_id, issue FROM PhotoIssues WHERE issue IN ({marks}) AND photo_id IN "
                                f"(SELECT value FROM json_each(?)) ORDER BY photo_id, issue",
                                (*c.FLAGS, json.dumps(pids))):
        out[r[0]].append(r[1])
    return out


def suggestion(r: Any) -> dict[str, Any] | None:
    """The date a review row would get (its suggestion), as a TakenDate."""
    return c.taken(r["suggested_date"], r["suggested_precision"], r["ud_source"] or "folder",
                   bool(r["suggested_is_limit"]))


# -- counts ----------------------------------------------------------------------------


def counts() -> dict[str, int]:
    cols = ", ".join(f"COALESCE(SUM(CASE WHEN {sql} THEN 1 ELSE 0 END), 0) AS {q}" for q, sql in _QUEUE_SQL.items())
    anywhere = " OR ".join(_QUEUE_SQL.values())
    r = runtime.db().query_one(f"SELECT {cols}, COALESCE(SUM(CASE WHEN {anywhere} THEN 1 ELSE 0 END), 0) AS total "
                               f"FROM ({_ROWS})")
    return {q: r[q] for q in (*c.QUEUES, "total")}


# -- groups ------------------------------------------------------------------------------


def _keyset(cursor: str | None, value_type: type) -> tuple[Any, Any] | None:
    pos = decode_cursor(cursor)
    if pos is None:
        return None
    if set(pos) != {"s", "k"} or not isinstance(pos["s"], (int, float)) or not isinstance(pos["k"], value_type):
        raise invalid("cursor", "the page cursor is not valid")
    return pos["s"], pos["k"]


def list_groups(ctx: RequestContext, f: Any, group_by: str, sort: str, cursor: str | None,
                page_size: int | None) -> Page[Any]:
    if group_by not in c.GROUP_BYS:
        raise invalid("group_by", "unknown grouping")
    if sort not in c.SORTS:
        raise invalid("sort", "unknown sort")
    size = check_page_size(page_size)
    after = _keyset(cursor, str)
    cond, args = where(ctx, f)
    sv = ("COALESCE(MIN(score), -1)" if sort == "lowest_score" else
          "-(CASE WHEN COUNT(DISTINCT COALESCE(folder, '')) = 1 THEN MAX(reliability) ELSE 0 END)")
    grouped = (f"SELECT gk, COUNT(*) AS n, MIN(score) AS lo, {sv} AS sv, COUNT(DISTINCT COALESCE(folder, '')) AS nf, "
               f"MAX(reliability) AS rel, MIN(folder) AS folder, MIN(camera) AS camera, MIN(session_id) AS session_id, "
               f"MIN(COALESCE(taken_local, suggested_date)) AS first_date "
               f"FROM (SELECT r.*, {_GROUP_KEY[group_by]} AS gk FROM ({_ROWS}) r WHERE {cond}) GROUP BY gk")
    db = runtime.db()
    total = db.query_one(f"SELECT COUNT(*) FROM ({grouped})", args)[0]
    page_sql = f"SELECT * FROM ({grouped})"
    page_args = list(args)
    if after is not None:
        page_sql += " WHERE sv > ? OR (sv = ? AND gk > ?)"
        page_args += [after[0], after[0], after[1]]
    rows = db.query(page_sql + " ORDER BY sv, gk LIMIT ?", page_args + [size + 1])
    more = len(rows) > size
    rows = rows[:size]
    suggested = _group_suggestions(ctx, cond, args, group_by, [r["gk"] for r in rows])
    shifts = _clock_shifts(ctx) if group_by == "camera_batch" and rows else {}
    items = []
    for r in rows:
        s = suggested.get(r["gk"])
        items.append({
            "group_id": encode_cursor({"g": group_by, "k": r["gk"]}), "group_by": group_by,
            "heading": _heading(group_by, r), "photo_count": r["n"], "suggested": s,
            "question": c.question(s and s["value"], s and s["precision"], bool(s and s.get("is_limit"))),
            "lowest_score": r["lo"], "folder_reliability": round(r["rel"], 3) if r["nf"] == 1 and r["folder"] else None,
            "shift": shifts.get((r["camera"], r["folder"])) if group_by == "camera_batch" else None})
    nxt = encode_cursor({"s": rows[-1]["sv"], "k": rows[-1]["gk"]}) if more and rows else ""
    return {"items": items, "next_cursor": nxt, "total": total}


def _group_suggestions(ctx: RequestContext, cond: str, args: list[Any], group_by: str,
                       keys: list[str]) -> dict[str, dict[str, Any]]:
    """The suggestion most photos of each group would get."""
    if not keys:
        return {}
    rows = runtime.db().query(
        f"SELECT gk, suggested_date, suggested_precision, suggested_is_limit, MIN(ud_source) AS ud_source, "
        f"COUNT(*) AS n FROM (SELECT r.*, {_GROUP_KEY[group_by]} AS gk FROM ({_ROWS}) r WHERE {cond}) "
        f"WHERE gk IN (SELECT value FROM json_each(?)) AND suggested_date IS NOT NULL "
        f"GROUP BY gk, suggested_date, suggested_precision, suggested_is_limit "
        f"ORDER BY gk, n DESC, suggested_date", [*args, json.dumps(keys)])
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r["gk"] not in out:
            out[r["gk"]] = suggestion(r)  # type: ignore[assignment]
    return out


def _clock_shifts(ctx: RequestContext) -> dict[tuple[str, str], dict[str, int]]:
    """Clock corrections C3 found, by (camera, original folder)."""
    out: dict[tuple[str, str], dict[str, int]] = {}
    cursor: str | None = None
    while True:
        got = dates.find_clock_shift_batches(ctx, cursor=cursor, page_size=1000)
        for b in got["items"]:
            out.setdefault((b["camera"], b["folder"]), dict(b["shift"]))  # type: ignore[arg-type]
        cursor = got["next_cursor"]
        if not cursor:
            return out


def _heading(group_by: str, r: Any) -> str:
    key = r["gk"]
    if group_by == "folder":
        return c.folder_name(key or None)
    if group_by == "camera_batch":
        return f"{r['camera'] or 'Unknown camera'}, {c.folder_name(r['folder'])}"
    if group_by == "tag_or_album":
        if key.startswith("tag:"):
            return key[4:].replace("|", " › ")
        return key[6:] if key.startswith("album:") else "No tag or album"
    if group_by == "import_session":
        return f"Import {key}" if key else "No import session"
    if group_by == "duplicate_group":
        return "Copies of one photo" if key.startswith("g:") else "Not in a duplicate group"
    if not key:
        return "No date"
    if len(key) == 13:
        start = int(key[11:13])
        return f"{c.pretty(key[:10], 'day')}, {start:02d}:00 to {start + 3:02d}:00"
    return c.pretty(key, None)


# -- the photos of a group ------------------------------------------------------------------


def _group_filter(group_id: str | None) -> tuple[str, list[Any]]:
    if group_id is None:
        return "1", []
    g = decode_cursor(group_id) if isinstance(group_id, str) and group_id else None
    if not g or g.get("g") not in c.GROUP_BYS or not isinstance(g.get("k"), str):
        raise invalid("group_id", "not a review group")
    return f"{_GROUP_KEY[g['g']]} = ?", [g["k"]]


def list_photos(ctx: RequestContext, group_id: str | None, f: Any, sort: str, cursor: str | None,
                page_size: int | None) -> Page[Any]:
    if sort not in c.SORTS:
        raise invalid("sort", "unknown sort")
    size = check_page_size(page_size)
    gcond, gargs = _group_filter(group_id)
    after = _keyset(cursor, int)
    cond, args = where(ctx, f)
    sv = "COALESCE(score, -1)" if sort == "lowest_score" else "-reliability"
    inner = f"SELECT r.*, {sv} AS sv FROM ({_ROWS}) r WHERE {cond} AND {gcond}"
    db = runtime.db()
    total = db.query_one(f"SELECT COUNT(*) FROM ({inner})", [*args, *gargs])[0]
    if group_id is not None and total == 0:
        raise not_found("review group", group_id)
    sql, extra = f"SELECT * FROM ({inner})", [*args, *gargs]
    if after is not None:
        sql += " WHERE sv > ? OR (sv = ? AND pid > ?)"
        extra += [after[0], after[0], after[1]]
    rows = db.query(sql + " ORDER BY sv, pid LIMIT ?", extra + [size + 1])
    more = len(rows) > size
    rows = rows[:size]
    pids = [r["pid"] for r in rows]
    summ, flags = summaries(pids), flags_of(pids)
    items = [{"photo": summ[r["pid"]], "current": summ[r["pid"]]["taken"], "will_get": suggestion(r),
              "date_score": r["score"], "date_level": r["level"], "flags": flags[r["pid"]]} for r in rows]
    nxt = encode_cursor({"s": rows[-1]["sv"], "k": rows[-1]["pid"]}) if more and rows else ""
    return {"items": items, "next_cursor": nxt, "total": total}


# -- one photo's question ----------------------------------------------------------------


def _review_row(photo_id: int) -> Any:
    return runtime.db().query_one(f"SELECT * FROM ({_ROWS}) WHERE pid = ?", (photo_id,))


def last_decision(photo_id: int) -> Any:
    """The photo's newest review decision still in force (its ChangeLog row), or None."""
    return runtime.db().query_one(
        "SELECT * FROM ChangeLog l WHERE l.target_type = 'photo' AND l.target_id = ? AND l.field = ? "
        "AND l.undoes_change_id IS NULL AND NOT EXISTS (SELECT 1 FROM ChangeLog u WHERE u.undoes_change_id = l.id) "
        "AND json_extract(l.new_value, '$.kind') != 'spot_check' ORDER BY l.id DESC LIMIT 1",
        (str(photo_id), _state.DECISION_FIELD))


def _replaced(old: dict[str, Any]) -> str:
    status = (old.get("review") or {}).get("status")
    if not old.get("taken"):
        return f"no date ({status})" if status else "no date"
    when = c.pretty(old["taken"], old.get("precision"))
    if old.get("source") in date_unknown.PERSON_SOURCES:
        return f"{when} (your earlier decision)"
    return f"{when} ({status or 'accepted at import'})"


def _sidecars(photo_id: int) -> list[dict[str, Any]]:
    # An imported sidecar is recorded against its staged file (the photo is not known when it is
    # found), so the kept copy's sidecars are found through ImportStaging.
    rows = runtime.db().query("SELECT source_path, kind, link_strength, is_stale FROM Sidecars WHERE (photo_id = ? "
                              "OR staging_id IN (SELECT id FROM ImportStaging WHERE photo_id = ? AND is_kept = 1)) "
                              "AND version_kind = 'original' AND link_strength != 'none' ORDER BY id",
                              (photo_id, photo_id))
    return [{"file_name": r["source_path"].replace("\\", "/").rsplit("/", 1)[-1], "kind": r["kind"],
             "strength": r["link_strength"], "stale": bool(r["is_stale"])} for r in rows]


def date_review(ctx: RequestContext, photo_id: PhotoId) -> dict[str, Any]:
    if not isinstance(photo_id, int) or isinstance(photo_id, bool):
        raise invalid("photo_id", "a photo ID is a whole number")
    evidence = dates.get_date_evidence(ctx, photo_id)          # NOT_FOUND for an unknown photo
    summary = summaries([photo_id]).get(photo_id)
    if summary is None:
        raise not_found("photo", photo_id)
    r = _review_row(photo_id)
    flags = flags_of([photo_id])[photo_id]
    if r is not None:
        s = suggestion(r)
        score, level = r["score"], r["level"]
    else:
        s = evidence["suggested"]
        score, level = evidence["date_score"], evidence["date_level"]
    waiting = r is not None and (r["in_spot"] or r["status"] == "Pending")
    disagree = r is not None and (r["level"] == 4 or evidence["conflicts"] > 0 or runtime.db().query_one(
        "SELECT 1 FROM PhotoIssues WHERE photo_id = ? AND issue = 'dates_disagree'", (photo_id,)) is not None)
    value, prec, limit = (s["value"], s["precision"], bool(s.get("is_limit"))) if s else (None, None, False)
    if not waiting:
        issue, q, why = "none", "Nothing to decide", "The date is settled."
    elif r["in_spot"]:
        issue, q, why = "spot_check", c.question(value, prec, limit), \
            "A random check of a date the app accepted on its own."
    elif r["flag_reason"] == "before_1900" or (r["suggested_date"] or "9999") < "1900":
        issue, q, why = "before_1900", "Is this year right?", "Dates before 1900 always need a person."
    elif disagree:
        issue, q, why = "dates_disagree", "Which date is right?", "The dates found disagree."
    elif s is None:
        issue, q, why = "nothing_says_when", c.question(None, None, False), \
            "Nothing in or around the file gives a date."
    elif limit or not r["taken_local"]:
        issue, q, why = "clues_only", c.question(value, prec, limit), "The photo has no date of its own, only clues."
    else:
        issue, q, why = "quick_look", c.question(value, prec, limit), "The date is weak or only a month or year."
    answers = [{"evidence_id": d["evidence_id"], "label": d["label"], "is_suggestion": bool(s and d["value"] == value),
                "date": c.taken(d["value"], d["precision"], d["family"])}
               for d in evidence["dates_found"] if d["role"] == "candidate"]
    if s and not limit and not any(a["is_suggestion"] for a in answers):
        answers.insert(0, {"evidence_id": None, "label": "Suggested", "is_suggestion": True, "date": s})
    dec = last_decision(photo_id)
    last = None
    if dec is not None:
        new, old = json.loads(dec["new_value"]), json.loads(dec["old_value"] or "null") or {}
        last = {"kind": new["kind"], "user_id": dec["user_id"], "decided": dec["changed_timestamp"],
                "replaced": _replaced(old)}
    return {"photo": summary, "issue": issue, "question": q, "why": why,
            "suggested": s if s and not limit else None, "answers": answers,
            "date_score": score, "date_level": level, "review_status": r["status"] if r is not None else None,
            "flags": flags, "in_spot_check": bool(r is not None and r["in_spot"]), "sidecars": _sidecars(photo_id),
            "evidence": evidence, "last_decision": last}
