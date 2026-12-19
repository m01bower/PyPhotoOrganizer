"""A photo and its notes file (sidecar) disagree: what differs, and settling it field by field (CC-074).

What: the open sidecar_conflict of one photo as plain field rows (the photo's value and the notes file's
value side by side), and settling chosen fields: "the photo's" keeps the photo as it is; "the notes
file's" gives the photo the notes file's value (written into the photo's file later by the write job).
Settling every field that disagrees clears the issue; settling some leaves the rest open.
Why: the Issues box must say which detail disagrees and offer a choice per detail, with one Undo
(Spec 3, Sidecar conflicts at import). Unlike approve_merge it fills nothing else: only what the
operator chose changes.
Outcome: one merge record (its ID is the merge_id) so merge.undo_merge takes the whole step back.
Nothing here reads or writes the photo or the notes file on disk.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import PurePath
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
import core.filewriter.service as filewriter
from core.merge import _apply, _details, _rules, _view
from core.shared import runtime

KEEP = ("photo", "notes_file")


def _issue_fields(conn: sqlite3.Connection, pid: int) -> list[str] | None:
    row = conn.execute("SELECT detail FROM PhotoIssues WHERE photo_id = ? AND issue = 'sidecar_conflict'",
                       (pid,)).fetchone()
    if row is None:
        return None
    detail = json.loads(row[0]) if row[0] else {}
    return list(detail.get("fields") or [])


def _diffs(conn: sqlite3.Connection, pid: int) -> tuple[_view.Target, dict[str, Any], list[dict[str, Any]]]:
    """The target, the view and the differences the issue names (every difference when it names none)."""
    t = _view.target(conn, "sidecar_conflict", pid)
    v = _view.view(conn, t, None, None, _rules.get())
    named = _issue_fields(conn, pid) or []
    diffs = [d for d in v["differences"] if not named or d["field"] in named]
    return t, v, diffs


def _notes_name(conn: sqlite3.Connection, source: str | None) -> str | None:
    if not source or not source.startswith("sidecar:"):
        return None
    row = conn.execute("SELECT source_path FROM Sidecars WHERE id = ?", (int(source.split(":")[1]),)).fetchone()
    return PurePath(str(row[0]).replace("\\", "/")).name if row and row[0] else None


def conflict(pid: int) -> dict[str, Any]:
    conn = runtime.db().connection()
    t, _v, diffs = _diffs(conn, pid)
    rows, notes_source = [], None
    for d in diffs:
        mine = next((o for o in d["options"] if o["source"] == f"photo:{pid}"), None)
        theirs = next((o for o in d["options"] if o["source"].startswith("sidecar:")), None)
        notes_source = notes_source or (theirs or {}).get("source")
        rows.append({"field": d["field"], "label": d["label"], "photo_value": mine["value"] if mine else None,
                     "notes_value": theirs["value"] if theirs else None})
    if notes_source is None and t.sidecars:
        notes_source = t.sidecars[0][0]
    return {"photo_id": pid, "notes_file": _notes_name(conn, notes_source), "fields": rows}


def settle(ctx: RequestContext, pid: int, keep: dict[str, str]) -> dict[str, Any]:
    if not isinstance(keep, dict) or any(v not in KEEP for v in keep.values()):
        raise invalid("keep", "field -> 'photo' or 'notes_file'")
    queue: set[str] = set()

    def write(conn: sqlite3.Connection) -> dict[str, Any]:
        t, v, diffs = _diffs(conn, pid)
        by_field = {d["field"]: d for d in diffs}
        unknown = [f for f in keep if f not in by_field]
        if unknown:
            raise invalid("keep", f"{', '.join(unknown)}: not a detail that disagrees")
        if not keep and diffs:
            raise invalid("keep", "choose the photo's or the notes file's value for at least one detail")
        det = v["_details"][pid]
        archived = _details.current_revision(conn, pid) is not None
        merge_id = _apply.start_record(ctx, conn, pid, {"kind": "sidecar_conflict", "target_id": pid, "kept": [pid],
                                                        "to_vault": [], "keep": keep})
        res_ids: list[int] = []
        for f, which in keep.items():
            d = by_field[f]
            opt = next((o for o in d["options"] if (o["source"] == f"photo:{pid}") == (which == "photo")), None)
            if opt is None:
                raise ServiceError(ErrorCode.CONFLICT, "the photo or its notes file has no value for this detail",
                                   {"field": f})
            res_ids.append(_apply.add_resolution(conn, pid, f, opt["_raw"], "operator", opt["source"]))
            if which == "notes_file" and archived and _apply.set_detail(ctx, conn, pid, f, det.get(f), opt["_raw"]):
                if f in _apply.FILE_WRITE_FIELDS:
                    queue.add(_apply.FILE_WRITE_FIELDS[f])
        _apply.set_detail(ctx, conn, pid, "metadata_resolutions", None, res_ids or None)
        named = _issue_fields(conn, pid) or [d["field"] for d in diffs]
        left = [f for f in named if f not in keep and f in by_field]
        old_flag = {"fields": named}
        _apply.set_detail(ctx, conn, pid, "sidecar_conflict", old_flag, {"fields": left} if left else None)
        return {"merge_id": merge_id, "settled": list(keep), "left": left}

    out = runtime.db().write(write)
    if queue:
        filewriter.run_queue_writes(ctx, [pid], sorted(queue))
    return out
