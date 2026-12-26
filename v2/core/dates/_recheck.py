"""Photos accepted without a person under older date rules are checked again, once (CC-094).

What: at engine start, the photos in the archive whose date was accepted on its score alone (nobody decided
it, it never went to Needs review) and that were scored under older rules (DateEvidence.rules_version below
RULES_VERSION) are scored again by a resumable job. The new reading is kept as evidence (DateEvidence, the
issues, the score). When it now needs a look (Quick review or worse: a 1 January stand-in, the same clock
time on 12 or more files, a doubt), the photo goes to Needs review with the new suggestion.
Why: new rules (CC-063's 1 January rule, CC-094's stamped times on one day) must reach photos imported before
them, not only photos still waiting (CC-066's rescore).
Outcome: nothing a person decided is touched (a person's date, Date unknown, any Needs review row, a spot
check), the date a photo is filed under stays as it is, and no file is written or queued: a new date reaches
the file only after a person accepts it, through the usual write (Run now, the schedule, or a small write).
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.shapes import Failure, JobId
from core.db.connection import utc_now
from core.dates import _weights
from core.dates._data import Loader, Scored, write_folders, write_scored
from core.shared import audit_route, date_unknown, runtime
from core.shared.jobs import JobHandle

_log = logging.getLogger(__name__)

JOB_TYPE = "rescore"
"""The rescore job type, with params {"photo_ids": [...], "accepted": true} (no new job type)."""
CHECKPOINT_EVERY = 100

_CURRENT = ("SELECT c.file_hash FROM UniquePhotos c WHERE c.photo_id = u.photo_id AND NOT EXISTS "
            "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = c.file_hash) ORDER BY c.rowid DESC LIMIT 1")


def accepted_older(db: Any, photo_ids: list[int] | None = None) -> list[int]:
    """Archived photos accepted on their score alone and scored under older rules. Left out: a date a person
    set or decided (date_source operator or Date unknown, or score 100), any photo that ever had a Needs review
    or spot-check row, photos in the delete vault and photos with no scored evidence."""
    persons = ", ".join("?" * len(date_unknown.PERSON_SOURCES))
    sql = (f"SELECT DISTINCT u.photo_id FROM UniquePhotos u WHERE u.photo_id IS NOT NULL AND u.file_hash = ({_CURRENT}) "
           f"AND COALESCE(u.date_source, '') NOT IN ({persons}) AND COALESCE(u.date_score, 0) < 100 "
           "AND NOT EXISTS (SELECT 1 FROM UnreliableDates d WHERE d.photo_id = u.photo_id) "
           "AND NOT EXISTS (SELECT 1 FROM DeletedFiles x WHERE x.photo_id = u.photo_id "
           "AND COALESCE(x.is_restored, 0) = 0) "
           "AND (SELECT MAX(e.rules_version) FROM DateEvidence e WHERE e.photo_id = u.photo_id) < ?")
    params: list[Any] = [*date_unknown.PERSON_SOURCES, _weights.RULES_VERSION]
    if photo_ids is not None:
        if not photo_ids:
            return []
        sql += f" AND u.photo_id IN ({', '.join('?' * len(photo_ids))})"
        params += photo_ids
    return sorted(r[0] for r in db.query(sql + " ORDER BY u.photo_id", params))


def _flag_reason(s: Scored, level: int) -> str:
    sug = s.result.suggested
    if sug and sug["value"][:4] < "1900":
        return "before_1900"
    return f"date_level_{level}" if sug else "date_level_5"


def _write(ctx: RequestContext, conn: sqlite3.Connection, s: Scored) -> bool:
    """Keep the new reading; send the photo to Needs review when it now needs a look. True when it was sent."""
    old, new = write_scored(conn, s)
    if old != new:
        audit_route.record_change(ctx, conn, "photo", s.photo_id, "date_issues", sorted(old), sorted(new))
    r = s.result
    u = conn.execute(f"SELECT u.* FROM UniquePhotos u WHERE u.photo_id = ? AND u.file_hash = ({_CURRENT})",
                     (s.photo_id,)).fetchone()
    if u is None:
        return False
    level = r.level if r.level is not None else 5
    if (u["date_score"], u["date_level"]) != (r.score, level):
        conn.execute("UPDATE UniquePhotos SET date_score = ?, date_level = ? WHERE file_hash = ?",
                     (r.score, level, u["file_hash"]))
        audit_route.record_changes(ctx, conn, [("photo", s.photo_id, "date_score", u["date_score"], r.score),
                                               ("photo", s.photo_id, "date_level", u["date_level"], level)])
    sug = r.suggested
    # The date it is filed under stays until a person says so: a new date or precision (a stamped time dropped,
    # a 1 January stand-in) is asked in Quick review at least, never applied here.
    same = sug is not None and not sug.get("is_limit") and (sug["value"], r.precision) == \
        (u["create_datetime"], u["date_precision"])
    if level < 2 and same:
        return False
    level = max(level, 2)
    # The same columns as the archive's own Needs review row (core.archive._records.add_review_row); the
    # photo stays filed under its date until a person decides.
    conn.execute(
        "INSERT INTO UnreliableDates (file_hash, source_path, original_archive_path, original_date, date_source, "
        "flag_reason, relative_archive_path, photo_id, root_id, date_score, date_level, suggested_date, "
        "suggested_precision, suggested_is_limit, review_status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'Pending')",
        (u["file_hash"], u["source_path"], u["relative_path"], u["create_datetime"], u["date_source"],
         _flag_reason(s, level), u["relative_path"], s.photo_id, u["root_id"], r.score, level,
         sug["value"] if sug else None, r.precision if sug else None, int(bool(sug and sug.get("is_limit")))))
    audit_route.record_change(ctx, conn, "photo", s.photo_id, "date_rechecked", None,
                              {"rules_version": _weights.RULES_VERSION, "level": level,
                               "suggested": sug["value"] if sug else None, "when": utc_now()})
    return True


def _failures(saved: Any) -> list[Failure]:
    """A checkpoint from before 26 Dec 2026 kept only a count; it becomes an empty list (the count is lost, the
    photos are checked again at the next start)."""
    return [f for f in saved if isinstance(f, dict)] if isinstance(saved, list) else []


def handler(handle: JobHandle) -> dict[str, Any]:
    db = runtime.db()
    ctx = handle.ctx
    targets: list[int] = list(handle.params.get("photo_ids") or [])
    cp = handle.checkpoint or {}
    start = int(cp.get("next", 0))
    sent, kept = int(cp.get("sent", 0)), int(cp.get("kept", 0))
    failed: list[Failure] = _failures(cp.get("failed"))
    loader = Loader(db, _weights.current())
    handle.progress(start, len(targets))
    for i in range(start, len(targets), CHECKPOINT_EVERY):
        batch = accepted_older(db, targets[i:i + CHECKPOINT_EVERY])   # a person may have decided meanwhile
        rows = loader.photo_rows(batch)
        results: list[Scored] = []
        for pid in batch:
            try:
                results.append(loader.score(pid, rows.get(pid, [])))
            except Exception as exc:  # noqa: BLE001 - one photo's evidence never stops the check
                failed.append(Failure(id=pid, code="INTERNAL", reason=str(exc) or type(exc).__name__))

        def write(conn: sqlite3.Connection) -> list[bool]:
            out = [_write(ctx, conn, s) for s in results]
            write_folders(conn, list(loader.folders.values()))
            return out
        done = db.write(write)
        sent += sum(done)
        kept += len(done) - sum(done)
        nxt = i + CHECKPOINT_EVERY
        handle.save_checkpoint({"next": nxt, "sent": sent, "kept": kept, "failed": failed})
        handle.progress(min(nxt, len(targets)), len(targets))
        if handle.should_stop():
            break
    return {"sent_to_review": sent, "kept": kept, "failed": failed, "rules_version": _weights.RULES_VERSION}


def recheck_at_start() -> JobId | None:
    """At engine start: check again, once, the photos accepted without a person under older rules. Logged; a
    failure never stops the engine (the next start tries again)."""
    if runtime.uses_standin("dates"):
        return None
    try:
        ids = accepted_older(runtime.db())
        if not ids:
            return None
        from core.dates import _run
        _run.register_rescore()
        job = runtime.jobs().submit(RequestContext.new("job"), JOB_TYPE, {"photo_ids": ids, "accepted": True})
        _log.info("Checking %d accepted photos again under date rules version %d (job %s)",
                  len(ids), _weights.RULES_VERSION, job)
        return job
    except Exception:  # noqa: BLE001 - start-up goes on
        _log.exception("checking accepted photos again under the new date rules failed")
        return None
