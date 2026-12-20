"""Import steps 6 and 7: choose the kept copy of each group, then merge every copy's details into it.

What: run_choose_step sets is_kept and keep_reason ('scored' -> 'chosen'; the other copies
NotKept); run_merge_step compares the kept copy with its sidecars and with every other copy,
records each gap it fills in MetadataResolutions, and flags real differences
('scored' groups -> 'chosen' -> 'merged').
Why: keeping one copy must never quietly lose what the others held, and the operator decides
only the real differences (Spec 3, Step 6; Sidecar conflicts at import; Metadata merge).
Outcome: the archive files the kept copy with the merged values (its latest
MetadataResolutions row per field); its stars, colour label, tags and favourite become the photo's own
at once (_imported.py, origin imported); differences wait in PhotoIssues (sidecar_conflict,
metadata_conflict) and are never chosen here.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, not_found
from core.contracts.shapes import Failure, StepProgress
from core.db.connection import utc_now
from core.merge import _apply, _details, _fields, _imported
from core.shared import runtime

MERGED_FIELDS = (*_fields.CHOICE_FIELDS, "tags", "favourite")


def _check_session(session_id: str) -> None:
    if runtime.db().query_one("SELECT 1 FROM ImportSession WHERE session_id = ?", (session_id,)) is None:
        raise not_found("import session", session_id)


def _take_groups(session_id: str, step: str, limit: int) -> list[list[sqlite3.Row]]:
    """Whole groups of files at `step`, about `limit` files in all (a group is never split)."""
    db = runtime.db()
    groups: list[list[sqlite3.Row]] = []
    files = 0
    for row in db.query("SELECT COALESCE(group_key, 'file:' || id) AS g, MIN(id) AS first FROM ImportStaging "
                        "WHERE session_id = ? AND step = ? GROUP BY g ORDER BY first", (session_id, step)):
        key = row["g"]
        if key.startswith("file:"):
            rows = db.query("SELECT * FROM ImportStaging WHERE id = ?", (int(key[5:]),))
        else:
            rows = db.query("SELECT * FROM ImportStaging WHERE session_id = ? AND step = ? AND group_key = ? "
                            "ORDER BY id", (session_id, step, key))
        groups.append(rows)
        files += len(rows)
        if files >= limit:
            break
    return groups


def _progress(session_id: str, step: str, done: int, failed: list[Failure]) -> StepProgress:
    left = runtime.db().query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND step = ?",
                                  (session_id, step))[0]
    return {"done": done, "remaining": left, "failed": failed}


def _fail(conn: sqlite3.Connection, rows: list[sqlite3.Row], why: str, failed: list[Failure]) -> None:
    for r in rows:
        conn.execute("UPDATE ImportStaging SET step = 'failed', problem = ? WHERE id = ?", (why, r["id"]))
        failed.append(Failure(id=r["id"], code=str(ErrorCode.INVALID_INPUT), reason=why))


# -- step 6 ------------------------------------------------------------------------
def _kept_elsewhere(conn: sqlite3.Connection, photo_id: int, session_id: str) -> bool:
    """The photo is already in the archive, or a copy from an earlier import is kept for it."""
    return conn.execute("SELECT 1 FROM UniquePhotos WHERE photo_id = ? LIMIT 1", (photo_id,)).fetchone() is not None \
        or conn.execute("SELECT 1 FROM ImportStaging WHERE photo_id = ? AND is_kept = 1 AND session_id <> ? "
                        "AND status NOT IN ('NotKept', 'Rejected') LIMIT 1", (photo_id, session_id)).fetchone() is not None


def choose_kept(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> tuple[int, str]:
    """(staging id, keep reason): an operator's choice stays; else the best own date, then the most metadata."""
    chosen = next((r for r in rows if r["is_kept"] and r["keep_reason"] == "operator"), None)
    if chosen is not None:
        return chosen["id"], "operator"
    if len(rows) == 1:
        return rows[0]["id"], "only_copy"
    best = max(r["own_date_score"] or 0 for r in rows)
    top = [r for r in rows if (r["own_date_score"] or 0) == best]
    if len(top) == 1:
        return top[0]["id"], "best_own_date"
    counts = {r["id"]: conn.execute("SELECT COUNT(*) FROM MetadataEvidence WHERE staging_id = ? AND origin = 'file'",
                                    (r["id"],)).fetchone()[0] for r in top}
    return max(top, key=lambda r: (counts[r["id"]], -r["id"]))["id"], "most_metadata"


def run_choose_step(ctx: RequestContext, session_id: str, limit: int) -> StepProgress:
    _check_session(session_id)
    done, failed = 0, []

    def write(conn: sqlite3.Connection) -> int:
        n = 0
        now = utc_now()
        for rows in _take_groups(session_id, "scored", limit):
            if any(r["photo_id"] is None for r in rows):
                _fail(conn, rows, "the copy has no photo ID (step 4 did not group it)", failed)
                continue
            kept_id, reason = (None, None) if _kept_elsewhere(conn, rows[0]["photo_id"], session_id) \
                else choose_kept(conn, rows)
            for r in rows:
                keep = r["id"] == kept_id
                conn.execute("UPDATE ImportStaging SET is_kept = ?, keep_reason = ?, status = ?, status_timestamp = ?, "
                             "step = 'chosen' WHERE id = ?",
                             (int(keep), reason if keep else None, r["status"] if keep else "NotKept",
                              now if not keep else r["status_timestamp"], r["id"]))
                n += 1
        return n

    done = runtime.db().write(write)
    return _progress(session_id, "scored", done, failed)


# -- step 7 ------------------------------------------------------------------------
def _sources(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[tuple[str, dict[str, Any]]]:
    """Every other copy and each of its sidecars, as (source key, details)."""
    out = []
    for r in rows:
        out.append((f"copy:{r['id']}", _details.copy_details(conn, r["id"])))
        out += [(f"sidecar:{s['id']}", _details.sidecar_details(conn, s["id"]))
                for s in _details.sidecars_of_copy(conn, r["id"])]
    return out


def _settle(conn: sqlite3.Connection, pid: int, base: dict[str, Any], others: list[tuple[str, dict[str, Any]]],
            fields: tuple[str, ...], fills: dict[str, tuple[Any, str, str]]) -> list[str]:
    """Settle fields of `base` against `others`; fills go into `fills` (field -> value, source, rule) and
    into base. Returns the fields that really differ (left for the operator)."""
    differ = []
    for f in fields:
        out = _fields.resolve(f, ("kept", base.get(f)), [(s, d.get(f)) for s, d in others])
        if out.kind == "fill":
            fills[f] = (out.value, out.source, out.rule)
            base[f] = out.value
        elif out.kind == "diff":
            differ.append(f)
    names = sorted({n for _, d in others for n in d.get("other", {})})
    for n in names:
        mine = base.setdefault("other", {}).get(n)
        out = _fields.resolve(n, ("kept", mine), [(s, d.get("other", {}).get(n)) for s, d in others])
        if out.kind == "fill":
            fills[f"other:{n}"] = (out.value, out.source, out.rule)
            base["other"][n] = out.value
        elif out.kind in ("diff", "kept_wins") and mine is not None:
            src = next(s for s, d in others if d.get("other", {}).get(n) not in (None, mine))
            fills[f"other:{n}"] = (mine, src, "kept_photo_wins")
    return differ


def _flag(ctx: RequestContext, conn: sqlite3.Connection, pid: int, issue: str, detail: dict[str, Any] | None,
          archived: bool) -> None:
    old = conn.execute("SELECT detail FROM PhotoIssues WHERE photo_id = ? AND issue = ?", (pid, issue)).fetchone()
    old_v = json.loads(old[0]) if old and old[0] else None
    if detail is None or old_v == detail:
        return
    if archived:
        _apply.set_detail(ctx, conn, pid, issue, old_v, detail)
    else:
        _apply.WRITERS[issue](conn, pid, old_v, detail)


def merge_group(ctx: RequestContext, conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> None:
    pid = rows[0]["photo_id"]
    kept = next((r for r in rows if r["is_kept"]), None)
    if kept is not None:          # the kept copy is in this import: settle its sidecars first
        base = _details.copy_details(conn, kept["id"])
        fills: dict[str, tuple[Any, str, str]] = {}
        sidecars = [(f"sidecar:{s['id']}", _details.sidecar_details(conn, s["id"]))
                    for s in _details.sidecars_of_copy(conn, kept["id"])]
        side_diff = _settle(conn, pid, base, sidecars, MERGED_FIELDS, fills) if sidecars else []
        copy_diff = _settle(conn, pid, base, _sources(conn, [r for r in rows if r is not kept]),
                            tuple(f for f in MERGED_FIELDS if f != "taken"), fills)
        for f, (value, source, rule) in fills.items():
            _apply.add_resolution(conn, pid, f, value, rule, source)
        _imported.record(conn, pid, _details.copy_details(conn, kept["id"]), base)
        if side_diff:
            _flag(ctx, conn, pid, "sidecar_conflict", {"fields": side_diff}, False)
        if copy_diff:
            _flag(ctx, conn, pid, "metadata_conflict", {"fields": copy_diff}, False)
        return
    # a new copy of a photo kept earlier: its gaps fill the photo, its differences are flagged
    archived = _details.current_revision(conn, pid) is not None
    base = _details.photo_details(conn, pid)
    before = {k: (list(v) if isinstance(v, list) else v) for k, v in base.items()}
    fills = {}
    differ = _settle(conn, pid, base, _sources(conn, rows), tuple(f for f in MERGED_FIELDS if f != "taken"), fills)
    for f, (value, source, rule) in fills.items():
        if rule == "kept_photo_wins":
            continue
        _apply.add_resolution(conn, pid, f, value, rule, source)
        if archived:
            _apply.set_detail(ctx, conn, pid, f, before.get(f), value)
    if archived:
        folders = sorted({_details.folder_of(r["source_path"]) for r in rows} - {base.get("folder")}
                         - set(base.get("also_found_in") or []))
        if folders:
            _apply.set_detail(ctx, conn, pid, "also_found_in", base.get("also_found_in") or [],
                              sorted(set(base.get("also_found_in") or []) | set(folders)))
    if differ:
        _flag(ctx, conn, pid, "metadata_conflict", {"fields": differ}, archived)


def run_merge_step(ctx: RequestContext, session_id: str, limit: int) -> StepProgress:
    _check_session(session_id)
    db = runtime.db()
    done, failed = 0, []
    for rows in _take_groups(session_id, "chosen", limit):
        try:
            def write(conn: sqlite3.Connection, rows: list[sqlite3.Row] = rows) -> None:
                merge_group(ctx, conn, rows)
                conn.executemany("UPDATE ImportStaging SET step = 'merged' WHERE id = ?", [(r["id"],) for r in rows])
            db.write(write)
            done += len(rows)
        except Exception as exc:  # one bad group never stops the import
            db.write(lambda conn, rows=rows, why=f"metadata merge failed: {exc}": _fail(conn, rows, why, failed))
    return _progress(session_id, "chosen", done, failed)
