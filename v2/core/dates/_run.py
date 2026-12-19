"""Scoring runs: the import step, the rescore job and the weights preview.

What: run_score_step scores the 'grouped' copy groups of one import session;
the rescore job scores again photos not yet approved; preview works out what
new weights would do without writing anything.
Why: Spec 3, Step 5 (scoring runs once per group from step 4) and Settings and
tuning (rescore only photos not yet approved; preview before applying).
Outcome: StepProgress for the import job; a 'rescore' job with
{changed, failed, skipped, rules_version}.
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.contracts.shapes import Failure, JobId, PhotoId, SessionId, StepProgress
import core.filters.service as filters
from core.dates import _weights
from core.dates._data import SCORED_STEPS, Loader, Scored, write_folders, write_scored
from core.dates.service import ScoreWeights, WeightsPreview
from core.shared import audit_route, runtime
from core.shared.jobs import JobHandle

_log = logging.getLogger(__name__)

CHECKPOINT_EVERY = 100


def _failure(exc: Exception, ident: int) -> Failure:
    code = str(exc.code) if isinstance(exc, ServiceError) else "INTERNAL"
    return Failure(id=ident, code=code, reason=str(exc) or type(exc).__name__)


def check_session(session_id: SessionId) -> None:
    if runtime.db().query_one("SELECT 1 FROM ImportSession WHERE session_id = ?", (session_id,)) is None:
        raise not_found("import session", session_id)


# -- the import step -----------------------------------------------------------


def run_score_step(ctx: RequestContext, session_id: SessionId, limit: int) -> StepProgress:
    db = runtime.db()
    check_session(session_id)
    limit = max(1, int(limit))
    groups = db.query("SELECT photo_id, COUNT(*) AS n FROM ImportStaging WHERE session_id = ? AND step = 'grouped' "
                      "GROUP BY photo_id ORDER BY MIN(id)", (session_id,))
    picked: list[int] = []
    failed: list[Failure] = []
    files = 0
    for g in groups:
        if files >= limit:
            break
        if g["photo_id"] is None:   # step 4 gives every group a photo ID; a row without one cannot be scored
            for r in db.query("SELECT id FROM ImportStaging WHERE session_id = ? AND step = 'grouped' "
                              "AND photo_id IS NULL", (session_id,)):
                failed.append(Failure(id=r["id"], code=str(ErrorCode.NOT_FOUND), reason="the file has no photo ID"))
            files += g["n"]
            continue
        picked.append(g["photo_id"])
        files += g["n"]
    loader = Loader(db, _weights.current())
    rows_by_photo = loader.photo_rows(picked)
    scored: list[tuple[Scored, set[int]]] = []
    for pid in picked:
        rows = rows_by_photo.get(pid, [])
        advance = {r["id"] for r in rows if r["session_id"] == session_id and r["step"] == "grouped"}
        try:
            scored.append((loader.score(pid, rows), advance))
        except Exception as exc:  # one photo's bad evidence never stops the import
            failed += [_failure(exc, sid) for sid in sorted(advance)]
    done = sum(len(a) for _, a in scored)

    def write(conn: sqlite3.Connection) -> None:
        for s, advance in scored:
            write_scored(conn, s, advance)
        write_folders(conn, list(loader.folders.values()))
        for f in failed:
            conn.execute("UPDATE ImportStaging SET step = 'failed', problem = ? WHERE id = ? AND step = 'grouped'",
                         (f"date scoring: {f['reason']}"[:500], f["id"]))
    db.write(write)
    remaining = db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND step = 'grouped'",
                             (session_id,))[0]
    return {"done": done, "remaining": remaining, "failed": failed}


# -- which photos a rescore touches ------------------------------------------------


def photo_state(db: Any, photo_id: int) -> str:
    """'open' (scored, not yet approved), 'approved', 'unscored' or 'missing'."""
    if db.query_one("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (photo_id,)) is None:
        return "missing"
    up = db.query("SELECT date_score, date_source FROM UniquePhotos WHERE photo_id = ?", (photo_id,))
    if up:
        if any(r["date_score"] == 100 or r["date_source"] == "operator" for r in up):
            return "approved"
        pending = db.query_one("SELECT 1 FROM UnreliableDates WHERE photo_id = ? AND review_status = 'Pending'",
                               (photo_id,))
        return "open" if pending else "approved"
    rows = db.query("SELECT status, step FROM ImportStaging WHERE photo_id = ? AND step != 'failed'", (photo_id,))
    if not any(r["step"] in SCORED_STEPS for r in rows):
        return "unscored"
    if any(r["status"] == "Approved" for r in rows):
        return "approved"
    return "open" if any(r["status"] in ("Staged", "Queued") for r in rows) else "approved"


def open_photo_ids(db: Any, session_id: SessionId | None = None) -> list[int]:
    """Photos a weights change would rescore: scored and not yet approved (optionally one session's)."""
    steps = ",".join(f"'{s}'" for s in SCORED_STEPS)
    if session_id is None:
        rows = db.query(f"SELECT DISTINCT photo_id FROM ImportStaging WHERE photo_id IS NOT NULL AND step IN ({steps}) "
                        "UNION SELECT photo_id FROM UnreliableDates WHERE photo_id IS NOT NULL "
                        "AND review_status = 'Pending'")
    else:
        rows = db.query("SELECT DISTINCT photo_id FROM ImportStaging WHERE photo_id IS NOT NULL AND session_id = ?",
                        (session_id,))
    return [pid for pid in sorted(r[0] for r in rows) if photo_state(db, pid) == "open"]


def current_score(db: Any, photo_id: int) -> tuple[int | None, int | None, str | None, str | None]:
    """(score, level, precision, suggested) as last saved: the archive's values once filed."""
    up = db.query_one("SELECT date_score, date_level, date_precision FROM UniquePhotos WHERE photo_id = ? "
                      "ORDER BY date_score IS NULL LIMIT 1", (photo_id,))
    st = db.query_one("SELECT date_score, date_level, date_precision, suggested_date FROM ImportStaging "
                      "WHERE photo_id = ? AND date_score IS NOT NULL ORDER BY is_kept DESC, id DESC LIMIT 1",
                      (photo_id,))
    if up is not None:
        return up[0], up[1], up[2], st[3] if st else None
    return (st[0], st[1], st[2], st[3]) if st else (None, None, None, None)


# -- rescore -----------------------------------------------------------------------


def _write_rescored(ctx: RequestContext, conn: sqlite3.Connection, s: Scored) -> None:
    old, new = write_scored(conn, s)
    if old != new:
        audit_route.record_change(ctx, conn, "photo", s.photo_id, "date_issues", sorted(old), sorted(new))
    r = s.result
    for up in conn.execute("SELECT file_hash, date_score, date_level, date_precision FROM UniquePhotos "
                           "WHERE photo_id = ?", (s.photo_id,)).fetchall():
        conn.execute("UPDATE UniquePhotos SET date_score = ?, date_level = ?, date_precision = ? WHERE file_hash = ?",
                     (r.score, r.level, r.precision, up["file_hash"]))
        audit_route.record_changes(ctx, conn, [
            ("photo", s.photo_id, "date_score", up["date_score"], r.score),
            ("photo", s.photo_id, "date_level", up["date_level"], r.level),
            ("photo", s.photo_id, "date_precision", up["date_precision"], r.precision)])
    _write_review(ctx, conn, s)


def _filed_elsewhere(value: str | None, is_limit: bool, filed: str | None) -> bool:
    """The suggestion (to the day) is not the date the archive copy is filed under."""
    if not value or is_limit:
        return False
    n = min(10, len(value))
    return not filed or value[:n] != filed[:n]


def _write_review(ctx: RequestContext, conn: sqlite3.Connection, s: Scored) -> None:
    """The photo's waiting Needs review row takes the new score and suggestion (CC-057), so the queue shows
    what the evidence says now. A suggestion that is not the date the photo is filed under waits at Quick
    review or worse, never at Level 1, which no queue shows."""
    ud = conn.execute("SELECT * FROM UnreliableDates WHERE photo_id = ? ORDER BY id DESC LIMIT 1",
                      (s.photo_id,)).fetchone()
    if ud is None or ud["review_status"] != "Pending":
        return
    r = s.result
    sug = r.suggested
    value, limit = (sug["value"], bool(sug.get("is_limit"))) if sug else (None, False)
    filed = conn.execute("SELECT create_datetime FROM UniquePhotos WHERE photo_id = ? ORDER BY rowid DESC LIMIT 1",
                         (s.photo_id,)).fetchone()
    level = r.level
    if _filed_elsewhere(value, limit, filed[0] if filed else None):
        level = max(level, 2)
    source = (sug or {}).get("source") if sug else None
    new = (r.score, level, value, r.precision if value else None, int(limit), source or ud["date_source"])
    cols = ("date_score", "date_level", "suggested_date", "suggested_precision", "suggested_is_limit", "date_source")
    old = tuple(ud[c] for c in cols)
    if old == new:
        return
    conn.execute(f"UPDATE UnreliableDates SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?", (*new, ud["id"]))
    audit_route.record_change(ctx, conn, "photo", s.photo_id, "date_suggestion", dict(zip(cols, old)),
                              dict(zip(cols, new)))


def _rescore_handler(handle: JobHandle) -> dict[str, Any]:
    db = runtime.db()
    ctx = handle.ctx
    given = handle.params.get("photo_ids")
    targets: list[int] = given if given is not None else open_photo_ids(db, handle.params.get("session_id"))
    cp = handle.checkpoint or {}
    start = int(cp.get("next", 0))
    changed, skipped = int(cp.get("changed", 0)), int(cp.get("skipped", 0))
    failed: list[Failure] = list(cp.get("failed", []))
    loader = Loader(db, _weights.current())
    handle.progress(start, len(targets))
    for i in range(start, len(targets), CHECKPOINT_EVERY):
        batch = targets[i:i + CHECKPOINT_EVERY]
        to_score: list[int] = []
        for pid in batch:
            state = photo_state(db, pid)
            if state == "missing":
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
            elif state != "open":
                skipped += 1
            else:
                to_score.append(pid)
        rows = loader.photo_rows(to_score)
        results: list[Scored] = []
        for pid in to_score:
            before = current_score(db, pid)
            try:
                s = loader.score(pid, rows[pid])
            except Exception as exc:
                failed.append(_failure(exc, pid))
                continue
            sug = s.result.suggested["value"] if s.result.suggested else None
            changed += before != (s.result.score, s.result.level, s.result.precision, sug)
            results.append(s)

        def write(conn: sqlite3.Connection) -> None:
            for s in results:
                _write_rescored(ctx, conn, s)
            write_folders(conn, list(loader.folders.values()))
        db.write(write)
        nxt = i + len(batch)
        handle.save_checkpoint({"next": nxt, "changed": changed, "skipped": skipped, "failed": failed})
        handle.progress(nxt, len(targets))
        if handle.should_stop():
            break
    return {"changed": changed, "failed": failed, "skipped": skipped, "rules_version": _weights.RULES_VERSION}


def rescore_older_rules_at_start() -> JobId | None:
    """At engine start: score again the photos waiting in Needs review that were scored under older rules
    (DateEvidence.rules_version below RULES_VERSION), so a new rule reaches them. The rescore only touches
    photos not yet decided: a date the operator gave or accepted is never changed. Logged; a failure never
    stops the engine."""
    if runtime.uses_standin("dates"):
        return None
    try:
        db = runtime.db()
        ids = [r[0] for r in db.query(
            "SELECT DISTINCT ud.photo_id FROM UnreliableDates ud WHERE ud.review_status = 'Pending' "
            "AND ud.photo_id IS NOT NULL AND (SELECT MAX(d.rules_version) FROM DateEvidence d "
            "WHERE d.photo_id = ud.photo_id) < ? ORDER BY ud.photo_id", (_weights.RULES_VERSION,))]
        ids = [pid for pid in ids if photo_state(db, pid) == "open"]
        if not ids:
            return None
        job = submit_rescore(RequestContext.new("job"), None, ids)
        _log.info("Scoring %d photos in Needs review again under date rules version %d (rescore job %s)",
                  len(ids), _weights.RULES_VERSION, job)
        return job
    except Exception:  # noqa: BLE001 - start-up goes on; the next start tries again
        _log.exception("scoring photos again under the new date rules failed")
        return None


def submit_rescore(ctx: RequestContext, session_id: SessionId | None, photo_ids: list[PhotoId] | None) -> JobId:
    runtime.jobs().register("rescore", _rescore_handler, resumable=True)
    return runtime.jobs().submit(ctx, "rescore", {"session_id": session_id, "photo_ids": photo_ids})


# -- preview -----------------------------------------------------------------------


def preview(ctx: RequestContext, weights: ScoreWeights) -> WeightsPreview:
    db = runtime.db()
    ids = open_photo_ids(db)
    loader = Loader(db, weights)
    moves: dict[tuple[int | None, int], int] = {}
    level1 = 0
    examples: list[Any] = []
    for i in range(0, len(ids), CHECKPOINT_EVERY):
        batch = ids[i:i + CHECKPOINT_EVERY]
        rows = loader.photo_rows(batch)
        for pid in batch:
            if pid not in rows:
                continue
            old_score, old_level, _, _ = current_score(db, pid)
            r = loader.score(pid, rows[pid]).result
            level1 += (r.level == 1) - (old_level == 1)
            if r.level == old_level:
                continue
            moves[(old_level, r.level)] = moves.get((old_level, r.level), 0) + 1
            if len(examples) < 12:
                examples.append({"photo": filters.get_photo(ctx, pid)["summary"], "old_score": old_score,
                                 "new_score": r.score, "old_level": old_level, "new_level": r.level})
    return {"photos_rescored": len(ids),
            "moves": [{"from_level": a, "to_level": b, "count": n}
                      for (a, b), n in sorted(moves.items(), key=lambda kv: (kv[0][0] or 0, kv[0][1]))],
            "more_auto_accepted": level1, "examples": examples}
