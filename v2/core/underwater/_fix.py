"""The real C16 functions behind service.py.

What: per-photo state (UnderwaterState, D-07), the 'underwater' instruction
(_instruction), dives worked out from taken times, the depth-map job, and the
Check this one list.
Why/Outcome: see service.py.

Rules kept here:
- Every write goes through the audit route in the same transaction; a batch is one
  transaction under the caller's request ID. The instruction itself is set afterwards by
  edits.run_set_underwater (CC-004 item 18), which records it for Undo.
- UnderwaterState rows start at their defaults (not recognised, not touched, no check);
  a photo without a row reads as those defaults.
- The 'underwater_check' PhotoIssues row (this module's own issue kind) follows needs_check.
- The stored dive_key is refreshed whenever dives can change (the gap, a newly
  recognised photo); reads work dives out afresh from the taken times.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, Page, PhotoId, PhotoSummary
from core.db.connection import utc_now
from core.shared import audit_route, features, runtime
from core.shared.jobs import JobHandle
from core.underwater import _instruction, _model, _pixels

if TYPE_CHECKING:  # service.py imports this module
    from core.underwater.service import DepthMap, Dive, UnderwaterCheck, UnderwaterFix

MAX_IDS = 10_000
BATCH = 100
DEPTH_JOB = "underwater_fix"
RANGES = {"depth": (0, 100), "strength": (0, 100), "warmth": (-100, 100), "tint": (-100, 100),
          "brightness": (-100, 100), "contrast": (-100, 100), "saturation": (-100, 100)}
WATER_TYPES = ("blue_ocean", "green_lake")
DEFAULTS: dict[str, Any] = {"recognised": 0, "measured": None, "touched_by_operator": 0, "needs_check": 0,
                            "check_reason": None, "dive_key": None}
Outcome = bool | tuple[ErrorCode, str]


def need_feature() -> None:
    features.require_feature(runtime.db(), "underwater_fix")


def check_ids(photo_ids: list[PhotoId]) -> list[PhotoId]:
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    return list(dict.fromkeys(photo_ids))


def _exists(conn: sqlite3.Connection, pid: Any) -> bool:
    return isinstance(pid, int) and not isinstance(pid, bool) and \
        conn.execute("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (pid,)).fetchone() is not None


def _need_photo(conn: sqlite3.Connection, pid: Any) -> None:
    if not _exists(conn, pid):
        raise not_found("photo", pid)


def _is_video(conn: sqlite3.Connection, pid: int) -> bool:
    row = conn.execute("SELECT media_kind FROM PhotoFields WHERE photo_id = ?", (pid,)).fetchone()
    return row is not None and row[0] == "video"


# -- UnderwaterState ---------------------------------------------------------

def _state(conn: sqlite3.Connection, pid: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM UnderwaterState WHERE photo_id = ?", (pid,)).fetchone()
    if row is None:
        return None
    s = {k: row[k] for k in DEFAULTS}
    s["measured"] = json.loads(s["measured"]) if s["measured"] else None
    return s


def _put_state(ctx: RequestContext, conn: sqlite3.Connection, pid: int, **changes: Any) -> bool:
    """Change some UnderwaterState columns, audited one by one. False when nothing changed."""
    old = _state(conn, pid)
    base = old or DEFAULTS
    new = {**base, **changes}
    diff = [k for k in DEFAULTS if new[k] != base[k]]
    if not diff:
        return False
    stored = {**new, "measured": json.dumps(new["measured"], sort_keys=True) if new["measured"] else None}
    if old is None:
        conn.execute("INSERT INTO UnderwaterState (photo_id, recognised, measured, touched_by_operator, needs_check, "
                     "check_reason, dive_key, updated_timestamp) VALUES (?,?,?,?,?,?,?,?)",
                     (pid, *(stored[k] for k in DEFAULTS), utc_now()))
    else:
        sets = ", ".join(f"{k} = ?" for k in diff)
        conn.execute(f"UPDATE UnderwaterState SET {sets}, updated_timestamp = ? WHERE photo_id = ?",
                     (*(stored[k] for k in diff), utc_now(), pid))
    for k in diff:
        audit_route.record_change(ctx, conn, "photo", pid, f"underwater.{k}", base[k], new[k])
    if "needs_check" in diff or "check_reason" in diff:
        conn.execute("DELETE FROM PhotoIssues WHERE photo_id = ? AND issue = 'underwater_check'", (pid,))
        if new["needs_check"]:
            conn.execute("INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) "
                         "VALUES (?, 'underwater_check', ?, ?)", (pid, new["check_reason"], utc_now()))
    return True


# -- dives ---------------------------------------------------------------------

def _time(value: str | None) -> datetime | None:
    if not value or len(value) < 16:      # a dive needs a time of day
        return None
    try:
        return datetime.fromisoformat(value.replace(" ", "T")[:19])
    except ValueError:
        return None


def _gap(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT dive_gap_minutes FROM DatabaseMetadata WHERE id = 1").fetchone()[0])


def _dives(conn: sqlite3.Connection) -> list[list[int]]:
    """Recognised photos with a taken time, in taken order, split wherever the gap is longer than the dive gap."""
    gap = _gap(conn) * 60
    rows = conn.execute("SELECT s.photo_id, f.taken_local FROM UnderwaterState s JOIN PhotoFields f "
                        "ON f.photo_id = s.photo_id WHERE s.recognised = 1 AND f.media_kind = 'photo'").fetchall()
    timed = sorted(((t, r[0]) for r in rows if (t := _time(r[1])) is not None))
    dives: list[list[int]] = []
    last: datetime | None = None
    for t, pid in timed:
        if last is not None and (t - last).total_seconds() <= gap:
            dives[-1].append(pid)
        else:
            dives.append([pid])
        last = t
    return dives


def _dive_of(conn: sqlite3.Connection, pid: int) -> list[int]:
    return next((d for d in _dives(conn) if pid in d), [pid])


def _key(ids: list[int]) -> str:
    return f"dive-{ids[0]}"


def _refresh_dive_keys(ctx: RequestContext, conn: sqlite3.Connection) -> None:
    keys = {pid: _key(d) for d in _dives(conn) for pid in d}
    for pid, recognised in conn.execute("SELECT photo_id, recognised FROM UnderwaterState").fetchall():
        _put_state(ctx, conn, pid, dive_key=keys.get(pid, f"dive-{pid}") if recognised else None)


def get_dive(photo_id: PhotoId) -> Dive:
    conn = runtime.db().connection()
    _need_photo(conn, photo_id)
    st = _state(conn, photo_id)
    ids = _dive_of(conn, photo_id) if st and st["recognised"] else [photo_id]
    taken = [r[0] for pid in ids for r in conn.execute("SELECT taken_local FROM PhotoFields WHERE photo_id = ?",
                                                        (pid,)).fetchall()] or [None]
    return {"dive_key": _key(ids), "photo_ids": ids, "first_taken": taken[0], "last_taken": taken[-1],
            "gap_minutes": _gap(conn)}


def get_dive_gap() -> int:
    return _gap(runtime.db().connection())


def set_dive_gap(ctx: RequestContext, minutes: int) -> int:
    if not isinstance(minutes, int) or isinstance(minutes, bool) or not 5 <= minutes <= 720:
        raise invalid("minutes", "must be a whole number from 5 to 720")

    def change(conn: sqlite3.Connection) -> None:
        old = _gap(conn)
        if old != minutes:
            conn.execute("UPDATE DatabaseMetadata SET dive_gap_minutes = ? WHERE id = 1", (minutes,))
            audit_route.record_change(ctx, conn, "setting", "dive_gap_minutes", "value", old, minutes)
            _refresh_dive_keys(ctx, conn)
    runtime.db().write(change)
    return minutes


# -- one photo -------------------------------------------------------------------

def _fix_shape(conn: sqlite3.Connection, pid: int) -> UnderwaterFix:
    st = _state(conn, pid) or DEFAULTS
    ins = _instruction.active(conn, pid)
    return {"photo_id": pid, "on": ins is not None, "recognised": bool(st["recognised"]),
            "measured": st["measured"], "touchups": cast(Any, ins[1]) if ins else None,
            "touched_by_operator": bool(st["touched_by_operator"]), "needs_check": bool(st["needs_check"]),
            "check_reason": st["check_reason"],
            "dive_key": _key(_dive_of(conn, pid)) if st["recognised"] else None,
            "depth_map_ready": _pixels.depth_ready(_pixels.pixels_key(runtime.db(), pid))}


def get_fix(photo_id: PhotoId) -> UnderwaterFix:
    conn = runtime.db().connection()
    _need_photo(conn, photo_id)
    return _fix_shape(conn, photo_id)


# -- batches ---------------------------------------------------------------------

def _batch(ctx: RequestContext, ids: list[PhotoId],
           change: Callable[[sqlite3.Connection, int], Outcome]) -> tuple[list[int], list[Failure]]:
    """Run change for each photo in one transaction. Returns (changed IDs, failures)."""
    changed: list[int] = []
    failed: list[Failure] = []
    with runtime.db().transaction() as conn:
        for pid in ids:
            if not _exists(conn, pid):
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
                continue
            outcome = change(conn, pid)
            if isinstance(outcome, tuple):
                failed.append(Failure(id=pid, code=str(outcome[0]), reason=outcome[1]))
            elif outcome:
                changed.append(pid)
    return changed, failed


def _hand_over(ctx: RequestContext, wanted: dict[int, dict[str, Any] | None], changed: list[int],
               failed: list[Failure]) -> list[int]:
    """Once the state is saved, edits set the instructions (and make thumbnails, queue the files).
    Returns the changed photos, less any edits refused."""
    refused = _instruction.hand_over(ctx, wanted) if wanted else []
    failed += refused
    bad = {f["id"] for f in refused}
    return [pid for pid in changed if pid not in bad]


def add_fix(ctx: RequestContext, photo_ids: list[PhotoId]) -> dict[str, Any]:
    ids = check_ids(photo_ids)
    _model.require_model()
    db = runtime.db()
    conn = db.connection()
    measured: dict[int, tuple[bool, dict[str, Any], str | None]] = {}
    read_failed: list[Failure] = []
    for pid in ids:  # measure outside the write transaction: it reads the files
        if not _exists(conn, pid) or _is_video(conn, pid) or _instruction.active(conn, pid):
            continue
        st = _state(conn, pid)
        if st is None or st["measured"] is None:
            try:
                measured[pid] = _pixels.measure(_pixels.load_small(_pixels.current_file(db, pid)[1]))
            except ServiceError as exc:
                read_failed.append(Failure(id=pid, code=str(exc.code), reason=exc.message))
    unreadable = {f["id"] for f in read_failed}
    valid: list[int] = []
    wanted: dict[int, dict[str, Any] | None] = {}
    newly_recognised = False

    def change(c: sqlite3.Connection, pid: int) -> Outcome:
        nonlocal newly_recognised
        if _is_video(c, pid):
            return (ErrorCode.INVALID_INPUT, "videos cannot have the underwater fix")
        if pid in unreadable:
            return False
        valid.append(pid)
        if _instruction.active(c, pid):
            return False
        st = _state(c, pid)
        if pid in measured:
            recognised, values, reason = measured[pid]
            recognised = bool(st and st["recognised"]) or recognised
            newly_recognised |= recognised and not (st and st["recognised"])
            _put_state(ctx, c, pid, recognised=int(recognised), measured=values, needs_check=int(reason is not None),
                       check_reason=reason)
        else:
            values = st["measured"]  # type: ignore[index]
        wanted[pid] = values
        return True

    changed, failed = _batch(ctx, ids, change)
    if newly_recognised:
        db.write(lambda c: _refresh_dive_keys(ctx, c))
    changed = _hand_over(ctx, wanted, changed, failed)
    missing = [pid for pid in valid if not _pixels.depth_ready(_pixels.pixels_key(db, pid))]
    job_id = runtime.jobs().submit(ctx, DEPTH_JOB, {"photo_ids": missing}) if missing else None
    return {"changed": len(changed), "failed": failed + read_failed, "job_id": job_id}


def depth_job(job: JobHandle) -> dict[str, Any]:
    """Work out the depth maps not yet made (resumable: checkpoint every BATCH photos)."""
    db = runtime.db()
    ids: list[int] = job.params["photo_ids"]
    done = job.checkpoint or {"next": 0, "changed": 0, "failed": []}
    message = f"Working out depth maps. {_model.DEPTH_SOURCE_NOTE}"
    while done["next"] < len(ids):
        for pid in ids[done["next"]:done["next"] + BATCH]:
            try:
                key, path = _pixels.current_file(db, pid)
                if not _pixels.depth_ready(key):
                    _pixels.make_depth_map(key, path)
                    done["changed"] += 1
            except ServiceError as exc:
                done["failed"].append(Failure(id=pid, code=str(exc.code), reason=exc.message))
            done["next"] += 1
            job.progress(done["next"], len(ids), message)
        job.save_checkpoint(done)
        if job.should_stop():
            return done
    return {**done, "depth_source": _model.DEPTH_SOURCE, "depth_source_note": _model.DEPTH_SOURCE_NOTE}


def check_touchups(touchups: Any) -> dict[str, Any]:
    if not isinstance(touchups, dict) or not touchups:
        raise invalid("touchups", "at least one touch-up is needed")
    for k, v in touchups.items():
        if k == "water_type":
            if v not in WATER_TYPES:
                raise invalid("water_type", "must be blue_ocean or green_lake")
        elif k in RANGES:
            lo, hi = RANGES[k]
            if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
                raise invalid(k, f"must be a whole number from {lo} to {hi}")
        else:
            raise invalid(k, "unknown touch-up")
    return dict(touchups)


_NOT_ON = (ErrorCode.CONFLICT, "the underwater fix is not on this photo")


def apply_touchups(ctx: RequestContext, ids: list[PhotoId], values: dict[str, Any], single: bool) -> dict[str, Any]:
    kept = 0
    wanted: dict[int, dict[str, Any] | None] = {}

    def change(c: sqlite3.Connection, pid: int) -> Outcome:
        nonlocal kept
        ins = _instruction.active(c, pid)
        if ins is None:
            return _NOT_ON
        st = _state(c, pid) or DEFAULTS
        if st["touched_by_operator"] and not single:
            kept += 1
            return False
        if single:
            _put_state(ctx, c, pid, touched_by_operator=1)
        new = {**ins[1], **values}
        if new == ins[1]:
            return False
        wanted[pid] = new
        return True

    changed, failed = _batch(ctx, ids, change)
    changed = _hand_over(ctx, wanted, changed, failed)
    return {"changed": len(changed), "failed": failed, "kept_own": kept}


def set_touchups(ctx: RequestContext, photo_ids: list[PhotoId], touchups: Any) -> dict[str, Any]:
    ids = check_ids(photo_ids)
    values = check_touchups(touchups)
    return apply_touchups(ctx, ids, values, single=len(ids) == 1)


def set_touchups_for_dive(ctx: RequestContext, photo_id: PhotoId) -> dict[str, Any]:
    conn = runtime.db().connection()
    _need_photo(conn, photo_id)
    ins = _instruction.active(conn, photo_id)
    if ins is None:
        raise ServiceError(ErrorCode.CONFLICT, "the underwater fix is not on this photo", {"photo_id": photo_id})
    st = _state(conn, photo_id)
    dive = _dive_of(conn, photo_id) if st and st["recognised"] else [photo_id]
    others = [p for p in dive if p != photo_id and _instruction.active(conn, p)]
    if not others:
        return {"changed": 0, "failed": [], "kept_own": 0}
    return apply_touchups(ctx, others, ins[1], single=False)


def restore_touchups(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    ids = check_ids(photo_ids)
    wanted: dict[int, dict[str, Any] | None] = {}

    def change(c: sqlite3.Connection, pid: int) -> Outcome:
        ins = _instruction.active(c, pid)
        if ins is None:
            return _NOT_ON
        st = _state(c, pid) or DEFAULTS
        untouched = _put_state(ctx, c, pid, touched_by_operator=0)
        reset = st["measured"] is not None and st["measured"] != ins[1]
        if reset:
            wanted[pid] = st["measured"]
        return untouched or reset

    changed, failed = _batch(ctx, ids, change)
    changed = _hand_over(ctx, wanted, changed, failed)
    return {"changed": len(changed), "failed": failed}


def remove_fix(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    ids = check_ids(photo_ids)

    wanted: dict[int, dict[str, Any] | None] = {}

    def change(c: sqlite3.Connection, pid: int) -> Outcome:
        if _instruction.active(c, pid) is None:
            return False
        wanted[pid] = None
        _put_state(ctx, c, pid, touched_by_operator=0)
        return True

    changed, failed = _batch(ctx, ids, change)
    changed = _hand_over(ctx, wanted, changed, failed)
    return {"changed": len(changed), "failed": failed}


# -- depth map -------------------------------------------------------------------

def get_depth_map(photo_id: PhotoId, size: str) -> DepthMap:
    db = runtime.db()
    _need_photo(db.connection(), photo_id)
    if size not in _pixels.SHOW_SIDES:
        raise invalid("size", "must be screen, medium or large")
    _model.require_model()
    key = _pixels.pixels_key(db, photo_id)
    if not _pixels.depth_ready(key):
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "this photo's depth map has not been worked out yet: "
                           "add the fix first", {"photo_id": photo_id})
    row = db.query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (photo_id,))
    data, w, h = _pixels.show_depth_map(cast(str, key), int(row[0]) if row else 1, size)
    return {"data": data, "media_type": "image/jpeg", "width": w, "height": h, "near": 0.0, "far": 1.0}


# -- photos to check ---------------------------------------------------------------

def _summary(conn: sqlite3.Connection, pid: int) -> PhotoSummary:
    cur = conn.execute("SELECT file_hash, file_name, relative_path, date_precision, date_level, date_source "
                       "FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS (SELECT 1 FROM UniquePhotos n "
                       "WHERE n.revised_photo = u.file_hash) ORDER BY rowid DESC LIMIT 1", (pid,)).fetchone()
    f = conn.execute("SELECT media_kind, taken_local FROM PhotoFields WHERE photo_id = ?", (pid,)).fetchone()
    marks = conn.execute("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (pid,)).fetchone()
    flags = {r[0] for r in conn.execute("SELECT action_type FROM TriageActions WHERE photo_id = ? "
                                        "AND unmarked_timestamp IS NULL", (pid,))}
    review = conn.execute("SELECT review_status FROM UnreliableDates WHERE photo_id = ? ORDER BY id DESC LIMIT 1",
                          (pid,)).fetchone()
    vault = conn.execute("SELECT 1 FROM DeletedFiles WHERE photo_id = ? AND COALESCE(is_restored, 0) = 0 LIMIT 1",
                         (pid,)).fetchone()
    version = conn.execute("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,)).fetchone()
    taken = None
    if f is not None and f["taken_local"]:
        value = f["taken_local"]
        taken = {"value": value, "source": (cur["date_source"] if cur is not None else None) or "camera",
                 "precision": (cur["date_precision"] if cur is not None else None) or
                 ("time" if "T" in value else {4: "year", 7: "month"}.get(len(value), "day"))}
    name = (cur["relative_path"] or cur["file_name"]).replace("\\", "/").rsplit("/", 1)[-1] if cur else ""
    return cast(PhotoSummary, {
        "photo_id": pid, "file_name": name, "media_kind": f["media_kind"] if f is not None else "photo",
        "taken": taken, "rating": marks["rating"] if marks else 0,
        "colour_label": marks["color_label"] if marks else None, "favourite": "favorite" in flags,
        "red_x": "delete" in flags, "review_status": review[0] if review else None,
        "date_level": cur["date_level"] if cur is not None else None,
        "stage": "in_vault" if vault else "archived" if cur is not None else "queued",
        "thumbnail_version": version[0] if version else 1, "file_hash": cur["file_hash"] if cur is not None else ""})


def list_checks(cursor: str | None, page_size: int | None) -> Page[UnderwaterCheck]:
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    conn = runtime.db().connection()
    base = ("FROM UnderwaterState s LEFT JOIN PhotoFields f ON f.photo_id = s.photo_id "
            "WHERE s.needs_check = 1 AND EXISTS (SELECT 1 FROM PhotoIds i WHERE i.photo_id = s.photo_id)")
    args: list[Any] = []
    sql = f"SELECT s.photo_id, s.check_reason, COALESCE(f.taken_local, '') AS t {base}"
    if pos:
        try:
            args = [str(pos["t"]), int(pos["p"])]
        except (KeyError, TypeError, ValueError):
            raise invalid("cursor", "the page cursor is not valid") from None
        sql += " AND (COALESCE(f.taken_local, ''), s.photo_id) > (?, ?)"
    rows = conn.execute(sql + " ORDER BY t, s.photo_id LIMIT ?", (*args, size + 1)).fetchall()
    total = conn.execute(f"SELECT COUNT(*) {base}").fetchone()[0]
    items: list[UnderwaterCheck] = [{"photo": _summary(conn, r["photo_id"]), "reason": r["check_reason"] or ""}
                                    for r in rows[:size]]
    nxt = encode_cursor({"t": rows[size - 1]["t"], "p": rows[size - 1]["photo_id"]}) if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt, "total": total}


def approve_checks(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    ids = check_ids(photo_ids)

    def change(c: sqlite3.Connection, pid: int) -> Outcome:
        return _put_state(ctx, c, pid, needs_check=0, check_reason=None)

    changed, failed = _batch(ctx, ids, change)
    return {"changed": len(changed), "failed": failed}
