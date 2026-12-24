"""Review decisions: a date, No date, a time shift, a spot-check dismissal, closing a
review, and Undo (Spec 3, Step 9; D-02, D-29).

What: each decision turns photos' date snapshots into new ones (core.review._state),
records each photo's change once in ChangeLog (field date_decision, old and new
snapshot, the request ID), then queues the date to be written into the files
(C6) and refiles the photos whose folder or name changes (C5).
Why: the operator's word is final, one decision settles a whole group, and one
request (or one time-shift job) is one Undo step.
Outcome: BatchResult counts of photos that changed; photos that already had the
decision are neither counted nor recorded; bad photos are listed in failed.

Rules:
- A typed date sets Corrected; a date already found (the suggestion or a date
  found) sets Approved; a time shift sets Corrected.
- Day or time precision: score 100, Level 1. Month or year (D-29): score 89, Level 2.
- A photo still waiting for approval is decided too (CC-088): its date is kept with its import row, it goes on
  waiting, and approval files it under that date and writes it into the file. No date is not offered there
  (Date unknown, No idea at all says it for good).
- Undo puts the file's own date fields back as well: a date nobody accepted is never left in a file (filewriter).
"""
from __future__ import annotations

import json
import logging
from typing import Any, Callable

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import BatchResult, Failure, JobId, PhotoId
from core.db.connection import utc_now
import core.archive.service as archive
import core.dates.service as dates
import core.filewriter.service as filewriter
from core.review import _common as c
from core.review import _state
from core.shared import audit_route, date_unknown, runtime
from core.shared.jobs import JobHandle

_log = logging.getLogger(__name__)

TIME_SHIFT_JOB = "time_shift"
CHUNK = 100

Plan = Callable[[dict[str, Any], str], Any]
"""Given a photo's snapshot and the decision time: its new snapshot, a failure, or None (nothing to do)."""


def _missing(conn: Any, pid: int) -> Failure:
    if conn.execute("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (pid,)).fetchone() is None:
        return c.fail(pid, ErrorCode.NOT_FOUND, "photo not found")
    return c.fail(pid, ErrorCode.CONFLICT, "the photo is not in the archive, and not waiting for approval")


def _apply(ctx: RequestContext, ids: list[int], kind: str, plan: Plan, extra: dict[str, Any] | None = None,
           skip: set[int] | None = None) -> tuple[list[int], list[Failure], list[int]]:
    """Decide a batch in one transaction. Returns (changed, failed, photos whose date changed)."""
    changed: list[int] = []
    failed: list[Failure] = []
    moved: list[int] = []
    now = utc_now()

    def run(conn: Any) -> None:
        for done in (changed, failed, moved):       # a busy retry runs the transaction again
            done.clear()
        for pid in ids:
            if skip and pid in skip:
                continue
            old = _state.read(conn, pid)
            if old is None:
                failed.append(_missing(conn, pid))
                continue
            new = plan(old, now)
            if new is None:
                continue
            if "code" in new:
                failed.append(new)  # type: ignore[arg-type]
                continue
            if _state.same(old, new):
                continue
            _state.record(ctx, conn, pid, old, {**new, "kind": kind, **(extra or {})})
            changed.append(pid)
            if (old["taken"], old["precision"]) != (new["taken"], new["precision"]):
                moved.append(pid)
    runtime.db().write(run)
    return changed, failed, moved


def after_change(ctx: RequestContext, photo_ids: list[int], decided: list[int] | None = None,
                 undone: list[int] | None = None) -> None:
    """Refile photos whose date folder or name changed, then queue their dates for writing into the files.
    decided: photos given or confirmed a date whose value did not change (an accepted suggestion): their
    date is written into the files too, so the file says what the operator approved (CC-068).
    undone: photos whose decision was taken back: their files are written again too, also when the photo has no
    date now, so the file goes back to its own date fields and the decision's marker leaves it (CC-088).
    A refile that fails leaves the photo marked as needing reorganisation (UnreliableDates).
    A photo waiting for approval has no archive file yet: approval files it and writes its date (CC-088)."""
    waiting = _waiting_ids([*photo_ids, *(decided or []), *(undone or [])])
    photo_ids = [p for p in photo_ids if p not in waiting]
    decided = [p for p in decided or [] if p not in waiting]
    undone = [p for p in undone or [] if p not in waiting]
    to_write = list(dict.fromkeys([*photo_ids, *(decided or [])]))
    if not to_write and not undone:
        return
    if not photo_ids:
        _queue_dates(ctx, to_write, undone)
        return
    result = archive.run_refile_photos(ctx, photo_ids)
    stuck = [f["id"] for f in result["failed"] if f["code"] != str(ErrorCode.NOT_FOUND)]
    if stuck:
        def flag(conn: Any) -> None:
            for pid in stuck:
                ud = _state.review_row(conn, int(pid))
                if ud is not None and not ud["needs_reorganization"]:
                    conn.execute("UPDATE UnreliableDates SET needs_reorganization = 1 WHERE id = ?", (ud["id"],))
                    audit_route.record_change(ctx, conn, "photo", pid, "needs_reorganization", 0, 1)
        runtime.db().write(flag)
    _queue_dates(ctx, to_write, undone)


def _waiting_ids(photo_ids: list[int]) -> set[int]:
    return {r[0] for r in runtime.db().query(
        "SELECT value FROM json_each(?) WHERE value NOT IN (SELECT photo_id FROM UniquePhotos WHERE photo_id IS NOT "
        "NULL)", (json.dumps(photo_ids),))}


def _queue_dates(ctx: RequestContext, photo_ids: list[int], undone: list[int]) -> None:
    """The date, or a Date unknown decision's marker (CC-082), into the files; what an undone decision wrote
    is taken out again, whether the photo has a date now or not."""
    with_date = [r[0] for r in runtime.db().query(
        "SELECT p.photo_id FROM PhotoFields p WHERE p.photo_id IN (SELECT value FROM json_each(?)) AND "
        "(p.taken_local IS NOT NULL OR EXISTS (SELECT 1 FROM UniquePhotos u WHERE u.photo_id = p.photo_id AND "
        f"{date_unknown.unknown_source('u.date_source')}))", (json.dumps(photo_ids),))]
    ids = list(dict.fromkeys([*with_date, *undone]))
    if ids:
        filewriter.run_queue_writes(ctx, ids, ["date"])


# -- dates ---------------------------------------------------------------------------


def set_taken_date(ctx: RequestContext, photo_ids: list[PhotoId], date: Any, use_suggestion: bool,
                   evidence_id: Any) -> BatchResult:
    ids = c.check_ids(photo_ids)
    if sum((date is not None, bool(use_suggestion), evidence_id is not None)) != 1:
        raise invalid("date", "give exactly one of: a date, use_suggestion, or evidence_id")
    if date is not None:
        answer = c.check_answer(date)
        result = _apply(ctx, ids, "date", lambda old, now: _state.dated(old, answer["value"], answer["precision"],
                                                                         "Corrected", now))
    elif evidence_id is not None:
        if not isinstance(evidence_id, int) or isinstance(evidence_id, bool):
            raise invalid("evidence_id", "an evidence ID is a whole number")
        if len(ids) != 1:
            raise invalid("evidence_id", "a date found can only be chosen for one photo")
        row = next((r for r in dates.get_date_evidence(ctx, ids[0])["dates_found"]
                    if r["evidence_id"] == evidence_id), None)
        if row is None:
            raise not_found("date found", evidence_id)
        if row["role"] != "candidate":
            raise invalid("evidence_id", "that date is only a limit or was ignored")
        result = _apply(ctx, ids, "evidence", lambda old, now: _state.dated(old, row["value"], row["precision"],
                                                                             "Approved", now))
    else:
        result = _apply(ctx, ids, "suggestion", _accept_suggestion)
    changed, failed, moved = result
    after_change(ctx, moved, decided=changed)
    return {"changed": len(changed), "failed": failed}


def set_date_unknown(ctx: RequestContext, photo_ids: list[PhotoId], about: Any) -> BatchResult:
    ids = c.check_ids(photo_ids)
    if about not in date_unknown.KINDS:
        raise invalid("about", "before_1900, before_1950 or no_idea")

    def plan(old: dict[str, Any], now: str) -> Any:
        new = _state.unknown(old, about, now)
        return None if old["source"] == new["source"] and old["taken"] == new["taken"] else new
    changed, failed, moved = _apply(ctx, ids, "date_unknown", plan)
    after_change(ctx, moved, decided=changed)
    return {"changed": len(changed), "failed": failed}


def _accept_suggestion(old: dict[str, Any], now: str) -> Any:
    if old["source"] in date_unknown.PERSON_SOURCES:     # the operator's own date is already the accepted one
        return None
    r = old["review"]
    if r is not None:
        value, precision, limit = r["suggested"], r["suggested_precision"], r["suggested_is_limit"]
    else:       # never in review: its own date is the suggestion
        value = old["taken"]
        precision, limit = old["precision"], False
    if not value:
        return c.fail(old["photo_id"], ErrorCode.CONFLICT, "there is no suggested date")
    if limit:
        return c.fail(old["photo_id"], ErrorCode.CONFLICT, "the suggestion is only a 'before' limit")
    return _state.dated(old, value, c.precision_of(value, precision) or "day", "Approved", now)


def set_no_date(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    ids = c.check_ids(photo_ids)

    def plan(old: dict[str, Any], now: str) -> Any:
        if old.get("waiting"):
            return c.fail(old["photo_id"], ErrorCode.CONFLICT,
                          "the photo is waiting for approval: choose Date unknown, No idea at all")
        if old["taken"] and old["source"] in date_unknown.PERSON_SOURCES:
            return c.fail(old["photo_id"], ErrorCode.CONFLICT,
                          "the photo has a date you confirmed: use Undo or give another date")
        if old["review"] is not None and old["review"]["status"] == "NoDate" and not old["taken"]:
            return None
        return _state.undated(old, now)
    changed, failed, moved = _apply(ctx, ids, "no_date", plan)
    after_change(ctx, moved)
    return {"changed": len(changed), "failed": failed}


# -- time shifts ---------------------------------------------------------------------


def plan_shift(old: dict[str, Any], shift: dict[str, int]) -> str | Failure:
    """The photo's shifted date, or a CONFLICT failure (no date, too coarse, off the calendar)."""
    if not old["taken"]:
        return c.fail(old["photo_id"], ErrorCode.CONFLICT, "the photo has no date to shift")
    try:
        return c.shift_value(old["taken"], c.precision_of(old["taken"], old["precision"]) or "day", shift)
    except ValueError as exc:
        return c.fail(old["photo_id"], ErrorCode.CONFLICT, str(exc))


def preview_time_shift(ctx: RequestContext, photo_ids: list[PhotoId], shift: Any, cursor: str | None,
                       page_size: int | None) -> dict[str, Any]:
    ids = c.check_ids(photo_ids)
    s = c.check_shift(shift)
    rows: list[dict[str, Any]] = []
    failed: list[Failure] = []
    conn = runtime.db().connection()
    for pid in ids:
        old = _state.read(conn, pid)
        if old is None:
            failed.append(_missing(conn, pid))
            continue
        new = plan_shift(old, s)
        if isinstance(new, dict):
            failed.append(new)
            continue
        prec = c.precision_of(old["taken"], old["precision"])
        rows.append({"photo_id": pid, "old": c.taken(old["taken"], prec, old["source"], offset=old["offset"]),
                     "new": c.taken(new, prec, "operator", offset=old["offset"])})
    return {"rows": c.page(rows, cursor, page_size), "count": len(rows), "failed": failed}


def start_time_shift(ctx: RequestContext, photo_ids: list[PhotoId], shift: Any) -> JobId:
    ids = c.check_ids(photo_ids)
    s = c.check_shift(shift)
    return runtime.jobs().submit(ctx, TIME_SHIFT_JOB, {"photo_ids": ids, "shift": s})


PERSON_1900 = ("1900", "1900-01", "1900-01-01")
"""The dates the operator gave to say "an old photo, date unknown" before Date unknown existed (CC-082)."""


def person_1900_to_unknown() -> list[int]:
    """At engine start: a 1900 date a person gave (1900, January 1900 or 1 January 1900, any time that day)
    becomes Date unknown, Old photo (before 1950), the operator's own convention (CC-082). The date stays
    (the files keep 1900). Nothing is queued for writing: the marker goes into the file the next time that
    file is written for any reason (filewriter build). One logged decision per photo (Undo works).
    Returns the photos changed."""
    ctx = RequestContext.new("job")
    ids = [r[0] for r in runtime.db().query(
        "SELECT DISTINCT u.photo_id FROM UniquePhotos u WHERE u.photo_id IS NOT NULL AND u.date_source = 'operator' "
        "AND (u.create_datetime IN (?, ?, ?) OR u.create_datetime LIKE '1900-01-01T%') AND u.file_hash = "
        f"({_state.CURRENT_REVISION.format(pid='u.photo_id')})", PERSON_1900)]
    if not ids:
        return []
    changed, _, _ = _apply(ctx, ids, "date_unknown", lambda old, now: _state.unknown(old, "before_1950", now))
    return changed


STANDIN_1900_NOTES = ("1 January 1900 with nothing else from the camera: treated as an unknown date",
                      "1 January 1900 in the file name: a stand-in, treated as an unknown date")
"""DateEvidence notes of the 1 January 1900 stand-in (core.dates._evidence, CC-081/CC-082)."""


def standin_1900_to_no_idea() -> list[int]:
    """At engine start: a photo whose only date is the 1 January 1900 stand-in (midnight to 1 a.m., not set by a
    person in this app) is Date unknown, No idea at all, the operator's decision of 19 Dec (CC-082, CC-094).
    Only photos with no date at all and nothing a person decided; one logged decision each (Undo works); no file
    is written or queued (the marker rides along with the next write of that file, as for person_1900_to_unknown).
    Returns the photos changed."""
    ctx = RequestContext.new("job")
    notes = ", ".join("?" * len(STANDIN_1900_NOTES))
    persons = ", ".join("?" * len(date_unknown.PERSON_SOURCES))
    ids = [r[0] for r in runtime.db().query(
        f"SELECT DISTINCT e.photo_id FROM DateEvidence e WHERE e.role = 'ignored' AND e.note IN ({notes}) "
        "AND e.photo_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM DateEvidence o WHERE o.photo_id = e.photo_id "
        "AND o.role = 'candidate') AND NOT EXISTS (SELECT 1 FROM UniquePhotos u WHERE u.photo_id = e.photo_id "
        f"AND (u.create_datetime IS NOT NULL OR COALESCE(u.date_source, '') IN ({persons}))) "
        "AND NOT EXISTS (SELECT 1 FROM UnreliableDates d WHERE d.photo_id = e.photo_id "
        "AND d.review_status NOT IN ('Pending')) "
        "AND NOT EXISTS (SELECT 1 FROM DeletedFiles x WHERE x.photo_id = e.photo_id "
        "AND COALESCE(x.is_restored, 0) = 0) "
        "AND NOT EXISTS (SELECT 1 FROM ChangeLog l WHERE l.target_type = 'photo' "
        "AND l.target_id = CAST(e.photo_id AS TEXT) AND l.field = ?)",       # decided (or undone) before: never again
        (*STANDIN_1900_NOTES, *date_unknown.PERSON_SOURCES, _state.DECISION_FIELD))]
    if not ids:
        return []
    changed, _, _ = _apply(ctx, ids, "date_unknown", lambda old, now: (
        None if old["source"] in date_unknown.PERSON_SOURCES or old["taken"] else _state.unknown(old, "no_idea", now)))
    return changed


def made_old() -> list[dict[str, Any]]:
    """The photos person_1900_to_unknown changed whose newest decision that still is."""
    return [{"photo_id": int(r[0]), "when": r[1]} for r in runtime.db().query(
        "SELECT l.target_id, l.changed_timestamp FROM ChangeLog l WHERE l.target_type = 'photo' AND l.field = ? "
        "AND l.source = 'job' AND json_extract(l.new_value, '$.source') = ? AND json_extract(l.old_value, '$.source') "
        "= 'operator' AND json_extract(l.old_value, '$.taken') LIKE '1900%' AND l.undoes_change_id IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM ChangeLog n WHERE n.target_type = 'photo' AND n.target_id = l.target_id "
        "AND n.field = l.field AND n.id > l.id) AND EXISTS (SELECT 1 FROM PhotoFields p WHERE p.photo_id = "
        "CAST(l.target_id AS INTEGER)) AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = "
        "CAST(l.target_id AS INTEGER) AND COALESCE(d.is_restored, 0) = 0) ORDER BY l.id DESC",
        (_state.DECISION_FIELD, date_unknown.SOURCE["before_1950"]))]


def register(runner: Any) -> None:
    runner.register(TIME_SHIFT_JOB, _time_shift_job, resumable=True)
    runtime.db().write(_state.clear_settled_issues)
    try:
        settled = standin_1900_to_no_idea()
        if settled:
            _log.info("%d photos with only the 1 January 1900 stand-in are now Date unknown, no idea at all",
                      len(settled))
        moved = person_1900_to_unknown()
        if moved:
            _log.info("%d photos dated 1900 by hand are now Date unknown, old photo (before 1950)", len(moved))
    except Exception:  # noqa: BLE001 - start-up goes on; the next start tries again
        _log.exception("turning hand-given 1900 dates into Date unknown failed")


def _time_shift_job(handle: JobHandle) -> dict[str, Any]:
    """Shift in chunks; a resumed run skips photos this request already shifted (one Undo step)."""
    ctx = handle.ctx
    ids, shift = handle.params["photo_ids"], handle.params["shift"]
    cp = handle.checkpoint or {}
    start, changed, failed = cp.get("next", 0), cp.get("changed", 0), list(cp.get("failed", []))
    done = {int(r[0]) for r in runtime.db().query(
        "SELECT target_id FROM ChangeLog WHERE request_id = ? AND field = ? AND target_type = 'photo'",
        (ctx.request_id, _state.DECISION_FIELD))}

    def plan(old: dict[str, Any], now: str) -> Any:
        new = plan_shift(old, shift)
        if isinstance(new, dict):
            return new
        return _state.dated(old, new, c.precision_of(old["taken"], old["precision"]) or "day", "Corrected", now,
                            keep_offset=True)
    for i in range(start, len(ids), CHUNK):
        if handle.should_stop():
            break
        chunk = ids[i:i + CHUNK]
        got, bad, moved = _apply(ctx, chunk, "time_shift", plan, {"shift": shift}, skip=done)
        after_change(ctx, moved)
        changed += len(got)
        failed += bad
        handle.save_checkpoint({"next": i + CHUNK, "changed": changed, "failed": failed})
        handle.progress(min(i + CHUNK, len(ids)), len(ids))
    return {"changed": changed, "failed": failed}


# -- spot-check ------------------------------------------------------------------------


def get_spot_check_rate() -> int:
    return int(runtime.db().query_one("SELECT spot_check_rate FROM DatabaseMetadata WHERE id = 1")[0])


def set_spot_check_rate(ctx: RequestContext, rate: Any) -> int:
    if not isinstance(rate, int) or isinstance(rate, bool) or not 0 <= rate <= 100_000:
        raise invalid("rate", "must be 0 (off) or a whole number up to 100,000")

    def change(conn: Any) -> None:
        old = conn.execute("SELECT spot_check_rate FROM DatabaseMetadata WHERE id = 1").fetchone()[0]
        if old != rate:
            conn.execute("UPDATE DatabaseMetadata SET spot_check_rate = ? WHERE id = 1", (rate,))
            audit_route.record_change(ctx, conn, "setting", "spot_check_rate", "spot_check_rate", old, rate)
    runtime.db().write(change)
    return rate


def remove_from_spot_check(ctx: RequestContext, photo_ids: list[PhotoId] | None) -> BatchResult:
    if photo_ids is None:
        ids = [r[0] for r in runtime.db().query(
            "SELECT d.photo_id FROM UnreliableDates d WHERE d.flag_reason = 'spot_check' AND d.correction_timestamp "
            "IS NULL AND d.id = (SELECT MAX(x.id) FROM UnreliableDates x WHERE x.photo_id = d.photo_id) "
            "ORDER BY d.photo_id")]
        if not ids:
            return {"changed": 0, "failed": []}
    else:
        ids = c.check_ids(photo_ids)

    def plan(old: dict[str, Any], now: str) -> Any:
        return _state.dismissed(old, now) if _state.in_spot_check(old) else None
    changed, failed, _ = _apply(ctx, ids, "spot_check", plan)
    # a photo waiting in the import staging area is never in the spot-check: it is just not counted
    failed = [f for f in failed if f["code"] == str(ErrorCode.NOT_FOUND)]
    return {"changed": len(changed), "failed": failed}


# -- closing a review (C5) ----------------------------------------------------------------


def set_review_status(ctx: RequestContext, photo_ids: list[PhotoId], status: Any) -> BatchResult:
    if status not in ("Reorganized", "Archived"):
        raise invalid("status", "only Reorganized or Archived")
    ids = c.check_ids(photo_ids)
    changed, failed = 0, []

    def run(conn: Any) -> None:
        nonlocal changed
        changed, failed[:] = 0, []
        for pid in ids:
            if conn.execute("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (pid,)).fetchone() is None:
                failed.append(c.fail(pid, ErrorCode.NOT_FOUND, "photo not found"))
                continue
            ud = _state.review_row(conn, pid)
            if ud is None or ud["review_status"] == "Pending":
                failed.append(c.fail(pid, ErrorCode.CONFLICT, "the photo's review is not decided"))
                continue
            if ud["review_status"] == status:
                continue
            values: tuple[Any, ...] = (status, 0 if status == "Reorganized" else ud["needs_reorganization"], ud["id"])
            conn.execute("UPDATE UnreliableDates SET review_status = ?, needs_reorganization = ? WHERE id = ?", values)
            audit_route.record_change(ctx, conn, "photo", pid, "review_status", ud["review_status"], status)
            changed += 1
    runtime.db().write(run)
    return {"changed": changed, "failed": failed}


# -- Undo -----------------------------------------------------------------------------------


_STILL_OPEN = ("(json_extract(l.new_value, '$.waiting.id') IS NULL OR EXISTS (SELECT 1 FROM ImportStaging s WHERE "
               "s.id = json_extract(l.new_value, '$.waiting.id') AND s.status = 'Queued' AND s.is_kept = 1))")
"""A decision made while its photo waited for approval can be undone only while it still waits: approving (or
rejecting) the photo settles it, and Undo goes on with the decision before it (CC-088)."""


def undo_last_decision(ctx: RequestContext, photo_ids: list[int] | None = None) -> BatchResult:
    db = runtime.db()
    restored: list[int] = []
    moved: list[int] = []
    unwritten: list[int] = []

    def run(conn: Any) -> None:
        restored.clear()
        moved.clear()
        unwritten.clear()
        last = conn.execute(
            "SELECT request_id FROM ChangeLog l WHERE l.user_id = ? AND l.target_type = 'photo' AND l.field = ? "
            "AND l.undoes_change_id IS NULL AND NOT EXISTS (SELECT 1 FROM ChangeLog u WHERE u.undoes_change_id = l.id) "
            f"AND {_STILL_OPEN} ORDER BY l.id DESC LIMIT 1", (ctx.user_id, _state.DECISION_FIELD)).fetchone()
        if last is None:
            raise ServiceError(ErrorCode.CONFLICT, "there is nothing to undo")
        rows = conn.execute(
            "SELECT * FROM ChangeLog l WHERE l.request_id = ? AND l.target_type = 'photo' AND l.field = ? "
            "AND l.undoes_change_id IS NULL AND NOT EXISTS (SELECT 1 FROM ChangeLog u WHERE u.undoes_change_id = l.id) "
            f"AND {_STILL_OPEN} ORDER BY l.id", (last[0], _state.DECISION_FIELD)).fetchall()
        if photo_ids is not None and not {int(r["target_id"]) for r in rows} & set(photo_ids):
            raise ServiceError(ErrorCode.CONFLICT, "that change can no longer be undone; nothing was changed")
        plans = []
        for row in rows:
            pid = int(row["target_id"])
            now, then, old = _state.read(conn, pid), json.loads(row["new_value"]), json.loads(row["old_value"])
            if now is None or not _state.same(now, then):
                raise ServiceError(ErrorCode.CONFLICT, "a later change has touched this photo's date",
                                   {"photo_id": pid})
            plans.append((pid, now, old, row["id"]))
        for pid, now, old, change_id in plans:
            _state.record(ctx, conn, pid, now, old, undoes=change_id)
            restored.append(pid)
            if (now["taken"], now["precision"]) != (old["taken"], old["precision"]):
                moved.append(pid)
            if (now["taken"], now["precision"], now["source"]) != (old["taken"], old["precision"], old["source"]):
                unwritten.append(pid)
    db.write(run)
    after_change(ctx, moved, undone=unwritten)
    return {"changed": len(restored), "failed": []}
