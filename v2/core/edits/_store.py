"""A photo's edit state in the database, its changes, and the Undo and Redo steps.

What: the state is the active PhotoEdits rows in order plus PhotoFields.orientation
(D-06). Every change is recorded through the audit route as whole before and
after values: field 'edits' holds the active list [{id, kind, params}], field
'orientation' the EXIF flag. One call is one step: its ChangeLog request ID.
Why: update, remove, Back to the original and quarter turns all have to be
undone exactly, which a list of rows alone cannot say.
Outcome: Undo puts a change's before values back and marks instructions it
takes off 'undone'; Redo takes that Undo back the same way (its before values
are the change's after values). Both are recorded with undoes_change_id
pointing at the rows they take back, so a photo's Undo and Redo stacks are
read back from its ChangeLog rows. A new change deletes the
undone rows (Redo is dropped), and so does the stack it reads.

Writes only PhotoEdits and PhotoFields.orientation (the module's own).
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass, field, replace
from typing import Any

from core.contracts.context import RequestContext
from core.db.connection import utc_now
from core.shared import audit_route

FIELDS = ("edits", "orientation")

# EXIF orientation flag -> its display turn as a 2x2 matrix on (x, y), y down (as core.images draws it).
_MATRIX: dict[int, tuple[int, int, int, int]] = {
    1: (1, 0, 0, 1), 2: (-1, 0, 0, 1), 3: (-1, 0, 0, -1), 4: (1, 0, 0, -1),
    5: (0, 1, 1, 0), 6: (0, -1, 1, 0), 7: (0, -1, -1, 0), 8: (0, 1, -1, 0)}
_CLOCKWISE = _MATRIX[6]


def _mul(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3])


def _flag(matrix: tuple[int, int, int, int]) -> int:
    return next(o for o, m in _MATRIX.items() if m == matrix)


def turn(flag: int, quarter_turns: int) -> int:
    """The flag after turning the shown photo quarter_turns times clockwise."""
    m = _MATRIX.get(flag, _MATRIX[1])
    for _ in range(quarter_turns % 4):
        m = _mul(_CLOCKWISE, m)
    return _flag(m)


def turns_between(imported: int, current: int) -> int:
    """Clockwise quarter turns from the flag as imported to the flag now (0 when only a mirror differs)."""
    return next((k for k in range(4) if turn(imported, k) == current), 0)


# -- reading ---------------------------------------------------------------

def photo(conn: sqlite3.Connection, photo_id: Any) -> sqlite3.Row | None:
    """photo_id, media_kind and orientation (NULL without a PhotoFields row); None for an unknown photo."""
    if not isinstance(photo_id, int) or isinstance(photo_id, bool):
        return None
    return conn.execute("SELECT i.photo_id, f.media_kind, f.orientation FROM PhotoIds i "
                        "LEFT JOIN PhotoFields f ON f.photo_id = i.photo_id WHERE i.photo_id = ?",
                        (photo_id,)).fetchone()


def active(conn: sqlite3.Connection, photo_id: int) -> list[dict[str, Any]]:
    """The active instructions in order, as recorded: [{id, kind, params}]."""
    return [{"id": r[0], "kind": r[1], "params": json.loads(r[2] or "{}")} for r in conn.execute(
        "SELECT id, kind, params FROM PhotoEdits WHERE photo_id = ? AND state = 'active' ORDER BY position",
        (photo_id,))]


CORRECTED = "heic-orientation:"
"""Request ID prefix of a HEIC orientation correction (core/edits/_heif_fix.py): "heic-orientation:<flag>:<id>",
<flag> being the photo's flag as imported, read from its container. It is a fresh start for the photo's
turns: the flag as imported from then on, and no Undo past it (the steps before it hold flags read the
old way)."""


def imported_orientation(conn: sqlite3.Connection, photo_id: int, current: int) -> int:
    """The flag before the first recorded turn (the file as imported); after a HEIC correction, the flag
    of the HEIC's container."""
    fix = conn.execute("SELECT request_id FROM ChangeLog WHERE target_type = 'photo' AND target_id = ? "
                       "AND field = 'orientation' AND request_id LIKE ? ORDER BY id DESC LIMIT 1",
                       (str(photo_id), CORRECTED + "%")).fetchone()
    if fix is not None:
        return int(fix[0].split(":")[1])
    row = conn.execute("SELECT old_value FROM ChangeLog WHERE target_type = 'photo' AND target_id = ? "
                       "AND field = 'orientation' ORDER BY id LIMIT 1", (str(photo_id),)).fetchone()
    return int(json.loads(row[0])) if row and row[0] else current


@dataclass
class Step:
    request_id: str
    rows: list[sqlite3.Row] = field(default_factory=list)


@dataclass
class Stacks:
    undo: list[Step]
    redo: list[Step]


def stacks(conn: sqlite3.Connection, photo_id: int) -> Stacks:
    """The photo's Undo and Redo stacks, read back from its ChangeLog rows (newest last)."""
    kind: dict[int, str] = {}
    out = Stacks([], [])
    rows = conn.execute("SELECT id, request_id, field, old_value, new_value, undoes_change_id FROM ChangeLog "
                        "WHERE target_type = 'photo' AND target_id = ? AND field IN ('edits', 'orientation') "
                        "ORDER BY id", (str(photo_id),)).fetchall()
    steps: list[Step] = []
    for r in rows:
        if not steps or steps[-1].request_id != r["request_id"]:
            steps.append(Step(r["request_id"]))
        steps[-1].rows.append(r)
    for step in steps:
        if step.request_id.startswith(CORRECTED):      # a fresh start: nothing before it is undone
            out.undo.clear()
            out.redo.clear()
            continue
        first = step.rows[0]["undoes_change_id"]
        what = "do" if first is None else ("redo" if kind.get(first) == "undo" else "undo")
        for r in step.rows:
            kind[r["id"]] = what
        if what == "do":
            out.undo.append(step)
            out.redo.clear()
        elif what == "undo" and out.undo:      # Redo is this Undo taken back
            out.undo.pop()
            out.redo.append(step)
        elif what == "redo" and out.redo:      # Undo is this Redo taken back
            out.redo.pop()
            out.undo.append(step)
    return out


def photos_of_step(conn: sqlite3.Connection, request_id: str) -> list[int]:
    return [int(r[0]) for r in conn.execute(
        "SELECT DISTINCT target_id FROM ChangeLog WHERE request_id = ? AND target_type = 'photo' "
        "AND field IN ('edits', 'orientation') ORDER BY id", (request_id,))]


def step_context(conn: sqlite3.Connection, ctx: RequestContext) -> RequestContext:
    """The context a call's change is recorded under: one call is one Undo step, so a request ID
    that already holds an edit step (several calls on one context) gets a suffix."""
    used = conn.execute("SELECT 1 FROM ChangeLog WHERE request_id = ? AND field IN ('edits', 'orientation') "
                        "LIMIT 1", (ctx.request_id,)).fetchone()
    return ctx if used is None else replace(ctx, request_id=f"{ctx.request_id}.{uuid.uuid4().hex[:12]}")


# -- writing ---------------------------------------------------------------

def _set_edits(conn: sqlite3.Connection, photo_id: int, target: list[dict[str, Any]], request_id: str,
               keep_undone: bool) -> list[dict[str, Any]]:
    """Make the active list exactly target (entries without an id are new rows). Rows taken off are
    marked undone (keep_undone, an Undo) or deleted with every undone row (a new change)."""
    existing = {r[0]: r[1] for r in conn.execute("SELECT id, state FROM PhotoEdits WHERE photo_id = ?", (photo_id,))}
    conn.execute("UPDATE PhotoEdits SET position = -id WHERE photo_id = ?", (photo_id,))
    now, final = utc_now(), []
    for pos, e in enumerate(target, 1):
        params = json.dumps(e["params"], sort_keys=True)
        if e.get("id") in existing:
            conn.execute("UPDATE PhotoEdits SET kind = ?, params = ?, state = 'active', position = ? WHERE id = ?",
                         (e["kind"], params, pos, e["id"]))
            edit_id = e["id"]
        else:
            edit_id = conn.execute(
                "INSERT INTO PhotoEdits (id, photo_id, position, kind, params, state, request_id, created_timestamp) "
                "VALUES (?, ?, ?, ?, ?, 'active', ?, ?)",
                (e.get("id"), photo_id, pos, e["kind"], params, request_id, now)).lastrowid
        final.append({"id": edit_id, "kind": e["kind"], "params": e["params"]})
    kept = {e["id"] for e in final}
    rest = [i for i in sorted(existing) if i not in kept]
    if keep_undone:
        for n, i in enumerate(rest, len(final) + 1):
            conn.execute("UPDATE PhotoEdits SET state = 'undone', position = ? WHERE id = ?", (n, i))
    elif rest:
        conn.executemany("DELETE FROM PhotoEdits WHERE id = ?", [(i,) for i in rest])
    return final


def change(ctx: RequestContext, conn: sqlite3.Connection, photo_id: int, *,
           edits: list[dict[str, Any]] | None = None, orientation: int | None = None) -> set[str]:
    """A new change to one photo (one part of the call's Undo step). Returns the fields that changed."""
    changed: set[str] = set()
    if edits is not None:
        before = active(conn, photo_id)
        if [(e.get("id"), e["kind"], e["params"]) for e in edits] != \
                [(e["id"], e["kind"], e["params"]) for e in before]:
            after = _set_edits(conn, photo_id, edits, ctx.request_id, keep_undone=False)
            audit_route.record_change(ctx, conn, "photo", photo_id, "edits", before, after)
            changed.add("edits")
    if orientation is not None:
        now = conn.execute("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (photo_id,)).fetchone()
        if now is not None and now[0] != orientation:
            conn.execute("UPDATE PhotoFields SET orientation = ? WHERE photo_id = ?", (orientation, photo_id))
            audit_route.record_change(ctx, conn, "photo", photo_id, "orientation", now[0], orientation)
            changed.add("orientation")
    if changed:  # a new change drops what could be redone
        conn.execute("DELETE FROM PhotoEdits WHERE photo_id = ? AND state = 'undone'", (photo_id,))
    return changed


def put_back(ctx: RequestContext, conn: sqlite3.Connection, photo_id: int, step: Step) -> set[str]:
    """Take back one photo's part of a step: its before values return. Undo takes back a change (or a
    Redo); Redo takes back an Undo. Returns the fields."""
    changed: set[str] = set()
    for r in step.rows:
        value = json.loads(r["old_value"])
        if r["field"] == "edits":
            now = active(conn, photo_id)
            after = _set_edits(conn, photo_id, value or [], ctx.request_id, keep_undone=True)
            audit_route.record_change(ctx, conn, "photo", photo_id, "edits", now, after, undoes_change_id=r["id"])
        else:
            now = conn.execute("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (photo_id,)).fetchone()
            if now is None:
                continue
            conn.execute("UPDATE PhotoFields SET orientation = ? WHERE photo_id = ?", (value, photo_id))
            audit_route.record_change(ctx, conn, "photo", photo_id, "orientation", now[0], value,
                                      undoes_change_id=r["id"])
        changed.add(r["field"])
    return changed
