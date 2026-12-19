"""A photo's date state, as review reads it, changes it and puts it back (Spec 3, Step 9).

What: one snapshot of everything a date decision touches: the approved date in
UniquePhotos (current revision) and PhotoFields, and the review columns of the
photo's newest UnreliableDates row; reading, writing and comparing snapshots.
Why: every decision, and its Undo, is "this snapshot becomes that one", recorded
once in ChangeLog (field date_decision) with the old and new snapshot.
Outcome: decisions that change nothing are seen as such; Undo puts back exactly
what a decision replaced.

Tables written here: UniquePhotos date columns of the current revision and
PhotoFields taken_local/taken_utc_offset after a decision, the review
columns of UnreliableDates (review_status, corrected_date, correction_timestamp),
and the photo's date questions in PhotoIssues (C3's kinds): a decision answers
them, so they are cleared, and Undo puts them back with their details (CC-065).
C5 creates UnreliableDates rows; C3 owns their date_score and date_level.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.review._common import DATE_ISSUES
from core.shared import audit_route, date_unknown

DECISION_FIELD = "date_decision"
"""The ChangeLog field of every review decision; old and new are snapshots."""

_ISSUE_MARKS = ",".join("?" * len(DATE_ISSUES))

PARTIAL_CONFIRMED = (89, 2)    # D-29: a confirmed month-only or year-only date, never Level 1
CONFIRMED = (100, 1)

CURRENT_REVISION = ("SELECT c.file_hash FROM UniquePhotos c WHERE c.photo_id = {pid} AND NOT EXISTS "
                    "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = c.file_hash) ORDER BY c.rowid DESC LIMIT 1")


def current_row(conn: sqlite3.Connection, photo_id: int) -> sqlite3.Row | None:
    return conn.execute(f"SELECT * FROM UniquePhotos WHERE file_hash = ({CURRENT_REVISION.format(pid='?')})",
                        (photo_id,)).fetchone()


def review_row(conn: sqlite3.Connection, photo_id: int) -> sqlite3.Row | None:
    """The photo's newest UnreliableDates row: the review that counts."""
    return conn.execute("SELECT * FROM UnreliableDates WHERE photo_id = ? ORDER BY id DESC LIMIT 1",
                        (photo_id,)).fetchone()


def read(conn: sqlite3.Connection, photo_id: int) -> dict[str, Any] | None:
    """The photo's date snapshot, or None when it has no archive record (missing, or waiting in staging)."""
    u = current_row(conn, photo_id)
    if u is None:
        return None
    f = conn.execute("SELECT taken_local, taken_utc_offset FROM PhotoFields WHERE photo_id = ?",
                     (photo_id,)).fetchone()
    ud = review_row(conn, photo_id)
    issues = {r[0]: [r[1], r[2]] for r in conn.execute(
        f"SELECT issue, detail, created_timestamp FROM PhotoIssues WHERE photo_id = ? AND issue IN ({_ISSUE_MARKS})",
        (photo_id, *DATE_ISSUES))}
    taken = (f["taken_local"] if f is not None else None) or u["create_datetime"] or None
    return {
        "photo_id": photo_id, "taken": taken, "precision": u["date_precision"] if taken else None,
        "offset": f["taken_utc_offset"] if f is not None else None,
        "score": u["date_score"], "level": u["date_level"], "source": u["date_source"],
        "reliable": u["date_reliable"], "issues": issues,
        "review": None if ud is None else {
            "id": ud["id"], "status": ud["review_status"], "corrected": ud["corrected_date"],
            "when": ud["correction_timestamp"], "flag": ud["flag_reason"],
            "suggested": ud["suggested_date"], "suggested_precision": ud["suggested_precision"],
            "suggested_is_limit": bool(ud["suggested_is_limit"])},
    }


def clear_settled_issues(conn: sqlite3.Connection) -> int:
    """Clear the date questions of photos the operator already settled (a date they gave or confirmed, or
    No date) before decisions cleared them (CC-065). Returns how many were cleared."""
    return conn.execute(
        f"DELETE FROM PhotoIssues WHERE issue IN ({_ISSUE_MARKS}) AND photo_id IN ("
        f"SELECT u.photo_id FROM UniquePhotos u WHERE {date_unknown.person_set('u.date_source')} AND u.file_hash = "
        f"({CURRENT_REVISION.format(pid='u.photo_id')}) "
        f"UNION SELECT d.photo_id FROM UnreliableDates d WHERE d.review_status = 'NoDate' "
        f"AND d.id = (SELECT MAX(x.id) FROM UnreliableDates x WHERE x.photo_id = d.photo_id))",
        DATE_ISSUES).rowcount


def in_spot_check(state: dict[str, Any]) -> bool:
    r = state["review"]
    return r is not None and r["flag"] == "spot_check" and r["when"] is None


def same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Two snapshots hold the same decision (the decision's time and kind aside). Date questions count
    only when both snapshots hold them (a decision recorded before CC-065 has none)."""
    both = "issues" in a and "issues" in b

    def key(s: dict[str, Any]) -> tuple:
        r = s["review"]
        rk = None if r is None else (r["id"], r["status"], r["corrected"], r["when"] is not None)
        return (s["taken"], s["precision"], s["offset"], s["score"], s["level"], s["source"], s["reliable"], rk,
                sorted(s["issues"]) if both else None)
    return key(a) == key(b)


def write(conn: sqlite3.Connection, photo_id: int, state: dict[str, Any]) -> None:
    """Put a snapshot into the tables (the current revision and the newest review row)."""
    value = state["taken"]
    parts = (value.split("T")[0].split("-") if value else []) + [None, None, None]
    year, month, day = parts[0] or "0000", parts[1] or "00", parts[2] or "00"
    conn.execute(
        f"UPDATE UniquePhotos SET create_datetime = ?, create_year = ?, create_month = ?, create_day = ?, "
        f"date_precision = ?, date_score = ?, date_level = ?, date_source = ?, date_reliable = ? "
        f"WHERE file_hash = ({CURRENT_REVISION.format(pid='?')})",
        (value, year, month, day, state["precision"], state["score"], state["level"], state["source"],
         state["reliable"], photo_id))
    conn.execute("UPDATE PhotoFields SET taken_local = ?, taken_utc_offset = ? WHERE photo_id = ?",
                 (value, state["offset"], photo_id))
    r = state["review"]
    if r is not None:
        conn.execute("UPDATE UnreliableDates SET review_status = ?, corrected_date = ?, correction_timestamp = ? "
                     "WHERE id = ?", (r["status"], r["corrected"], r["when"], r["id"]))
    if "issues" in state:
        keep = state["issues"]
        conn.execute(f"DELETE FROM PhotoIssues WHERE photo_id = ? AND issue IN ({_ISSUE_MARKS})",
                     (photo_id, *DATE_ISSUES))
        for kind, (detail, since) in keep.items():
            conn.execute("INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) VALUES (?,?,?,?)",
                         (photo_id, kind, detail, since))


def record(ctx: RequestContext, conn: sqlite3.Connection, photo_id: int, old: dict[str, Any],
           new: dict[str, Any], undoes: int | None = None) -> None:
    write(conn, photo_id, new)
    audit_route.record_change(ctx, conn, "photo", photo_id, DECISION_FIELD, old, new, undoes_change_id=undoes)


def dated(old: dict[str, Any], value: str, precision: str, status: str, when: str,
          keep_offset: bool = False) -> dict[str, Any]:
    """The snapshot after the operator gives or confirms a date."""
    score, level = PARTIAL_CONFIRMED if precision in ("year", "month") else CONFIRMED
    new = {**old, "taken": value, "precision": precision, "offset": old["offset"] if keep_offset else None,
           "score": score, "level": level, "source": "operator", "reliable": 1, "issues": {}}
    r = old["review"]
    if r is not None:
        new["review"] = {**r, "status": status, "when": when,
                         "corrected": None if value == r["suggested"] else value}
    return new


def unknown(old: dict[str, Any], kind: str, when: str) -> dict[str, Any]:
    """The snapshot after Date unknown (CC-082): Before 1900 and Old photo keep 1900 at year precision (a 1900
    the operator gave before keeps its own precision); No idea at all keeps no date. Settled at once."""
    if kind == "no_idea":
        value, precision = None, None
    elif old["taken"] and old["taken"][:4] == date_unknown.ERA_YEAR:
        value, precision = old["taken"], old["precision"]
    else:
        value, precision = date_unknown.ERA_YEAR, "year"
    new = {**old, "taken": value, "precision": precision, "offset": None, "score": CONFIRMED[0],
           "level": CONFIRMED[1], "source": date_unknown.SOURCE[kind], "reliable": 1, "issues": {}}
    r = old["review"]
    if r is not None:
        new["review"] = {**r, "status": "NoDate" if value is None else "Corrected", "when": when,
                         "corrected": value}
    return new


def undated(old: dict[str, Any], when: str) -> dict[str, Any]:
    """The snapshot after No date: no date, no source, review NoDate (the scorer's score stays)."""
    new = {**old, "taken": None, "precision": None, "offset": None, "source": None, "reliable": 0, "issues": {}}
    r = old["review"]
    if r is not None:
        new["review"] = {**r, "status": "NoDate", "corrected": None, "when": when}
    return new


def dismissed(old: dict[str, Any], when: str) -> dict[str, Any]:
    """The snapshot after a spot-check dismissal: the date stays, the check is done."""
    r = old["review"]
    return {**old, "review": {**r, "when": when, "status": "Approved" if r["status"] == "Pending" else r["status"]}}
