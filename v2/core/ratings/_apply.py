"""Applying ratings, colour labels and tags to a selection, and undoing the last Apply.

What: one apply() that plans each photo's changes, writes them and records them in one
transaction, then hands the changed photos to the write job (C6).
Why: an Apply on a large selection is one action with one Undo (Spec 3, Saving and
writing ratings, colours and tags).
Outcome: every call that changes something leaves in the ChangeLog an 'apply' row (the
Undo step) followed by one row per value changed:
- field 'rating' (0..5) and 'colour_label' (a colour or null) in PhotoMarks;
- field 'tag': old null and new the tag path for a tag added, the reverse for one removed;
- field 'favourite' and 'red_x' (true or false) in TriageActions (_flags.toggle, CC-090);
- field 'title' and 'caption' (text or null) in PhotoFields (set_photo_text, CC-004 item 17).
undo_last() reverses the rows after the user's newest 'apply' row that is not undone yet,
up to the next 'apply' or 'merge' row of the same request. A request ID may carry several
calls (a screen may reuse one), so the 'apply' row, not the request, marks the step.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any

import core.albums.service as albums
import core.ratings._flags as _flags
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.shapes import BatchResult, Failure
from core.db.connection import utc_now
from core.shared import live as live_photo
from core.ratings import _common
from core.shared import audit_route, file_values, runtime

Change = tuple[str, Any, Any]          # (field, old, new)
Plan = Callable[[sqlite3.Connection, int], list[Change]]
WRITE_FIELD = {"rating": "rating", "colour_label": "colour_label", "tag": "tags", "title": "title",
               "caption": "caption", "favourite": "favourite"}      # the red X is never in a file
TEXT_FIELDS = {"title": 200, "caption": 2000}           # PhotoFields text and its longest length


# -- writing one value ---------------------------------------------------------------------
def _set_mark(conn: sqlite3.Connection, pid: int, column: str, value: Any, now: str) -> None:
    conn.execute("INSERT INTO PhotoMarks (photo_id, changed_timestamp) VALUES (?, ?) "
                 "ON CONFLICT (photo_id) DO NOTHING", (pid, now))
    conn.execute(f"UPDATE PhotoMarks SET {column} = ?, origin = 'operator', changed_timestamp = ?, "
                 "written_to_file = 0 WHERE photo_id = ?", (value, now, pid))


def _add_tag(conn: sqlite3.Connection, pid: int, path: str, now: str, revive: bool) -> None:
    """Add an operator tag; with revive (undo of a removal), bring back the removed row instead,
    so it keeps its origin and album."""
    if revive:
        row = conn.execute("SELECT id FROM PhotoTags WHERE photo_id = ? AND tag_path = ? AND removed_timestamp "
                           "IS NOT NULL ORDER BY id DESC LIMIT 1", (pid, path)).fetchone()
        if row is not None:
            conn.execute("UPDATE PhotoTags SET removed_timestamp = NULL, written_to_file = 0 WHERE id = ?", (row[0],))
            return
    conn.execute("INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, added_timestamp) "
                 "VALUES (?, ?, ?, 'operator', ?)", (pid, path.split("|")[-1], path, now))


def _write(conn: sqlite3.Connection, pid: int, field: str, new: Any, old: Any, now: str,
           revive: bool = False) -> None:
    if field == "rating":
        _set_mark(conn, pid, "rating", new, now)
    elif field == "colour_label":
        _set_mark(conn, pid, "color_label", new, now)
    elif field in _flags.ACTION:
        _flags.put_flag(conn, pid, field, bool(new), now)
    elif field in TEXT_FIELDS:
        conn.execute(f"UPDATE PhotoFields SET {field} = ? WHERE photo_id = ?", (new, pid))
    elif new is not None:
        _add_tag(conn, pid, new, now, revive)
    else:                                  # removal keeps the row until the file is written
        conn.execute("UPDATE PhotoTags SET removed_timestamp = ?, written_to_file = 0 "
                     "WHERE photo_id = ? AND tag_path = ? AND removed_timestamp IS NULL", (now, pid, old))


def _current(conn: sqlite3.Connection, pid: int, field: str, tag: str | None = None) -> Any:
    if field == "tag":
        return conn.execute("SELECT 1 FROM PhotoTags WHERE photo_id = ? AND tag_path = ? "
                            "AND removed_timestamp IS NULL", (pid, tag)).fetchone() is not None
    if field in _flags.ACTION:
        return _flags.has_flag(conn, pid, field)
    if field in TEXT_FIELDS:
        row = conn.execute(f"SELECT {field} FROM PhotoFields WHERE photo_id = ?", (pid,)).fetchone()
        return row[0] if row else None
    row = conn.execute("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (pid,)).fetchone()
    if field == "rating":
        return row["rating"] if row else 0
    return row["color_label"] if row else None


# -- apply ---------------------------------------------------------------------------------
def apply(ctx: RequestContext, kind: str, photo_ids: list[Any], plan: Plan) -> BatchResult:
    ids = _common.check_ids(photo_ids)
    clips: set[int] = set()

    def tx(conn: sqlite3.Connection) -> tuple[dict[int, list[Change]], list[Failure]]:
        nonlocal ids, clips
        ids, clips = live_photo.with_motion(conn, ids)   # a Live Photo's motion clip changes with it (CC-075)
        live = _common.live_photos(conn, ids)
        plans: dict[int, list[Change]] = {}
        failed: list[Failure] = []
        for pid in ids:
            if pid not in live:
                failed.append(_common.not_found(pid))
                continue
            try:
                changes = plan(conn, pid)
            except ServiceError as e:
                failed.append(_common.from_error(pid, e))
                continue
            if changes:
                plans[pid] = changes
        if plans:
            audit_route.record_change(ctx, conn, "photo", next(iter(plans)), "apply", None,
                                      {"kind": kind, "photos": len(plans)})
            now = utc_now()
            for pid, changes in plans.items():
                for field, old, new in changes:
                    _write(conn, pid, field, new, old, now)
                    audit_route.record_change(ctx, conn, "photo", pid, field, old, new)
        return plans, failed

    plans, failed = runtime.db().write(tx)
    if plans:
        _common.queue_writes(ctx, list(plans), sorted({WRITE_FIELD[c[0]] for cs in plans.values() for c in cs}))
    return {"changed": len([p for p in plans if p not in clips]),
            "failed": [f for f in failed if f.get("id") not in clips]}


def mark_plan(field: str, value: Any) -> Plan:
    def plan(conn: sqlite3.Connection, pid: int) -> list[Change]:
        old = _current(conn, pid, field)
        return [] if old == value else [(field, old, value)]
    return plan


def text_plan(values: dict[str, str | None]) -> Plan:
    """Title and caption: values maps field to its new text (None clears it)."""
    def plan(conn: sqlite3.Connection, pid: int) -> list[Change]:
        row = conn.execute("SELECT title, caption FROM PhotoFields WHERE photo_id = ?", (pid,)).fetchone()
        if row is None:        # archive makes the row when it files the photo; its text comes from the file
            raise ServiceError(ErrorCode.CONFLICT, "the photo's details are not recorded yet; try again after "
                               "the import has filed it")
        return [(f, row[f], v) for f, v in values.items() if row[f] != v]
    return plan


def check_tag(path: Any, adding: bool = True) -> str:
    """A tag path with each level trimmed. INVALID_INPUT for an empty tag or level, or (adding) the Albums root."""
    if not isinstance(path, str):
        raise invalid("tag_paths", "a tag is text")
    levels = [part.strip() for part in path.split("|")]
    if not all(levels):
        raise invalid("tag_paths", "a tag and each of its levels must have text")
    if adding and levels[0] == "Albums":
        raise invalid("tag_paths", "tags under Albums are written by albums")
    return "|".join(levels)


def add_plan(tags: list[str]) -> Plan:
    def plan(conn: sqlite3.Connection, pid: int) -> list[Change]:
        return [("tag", None, t) for t in tags if not _current(conn, pid, "tag", t)]
    return plan


def remove_plan(ctx: RequestContext, tags: list[str]) -> Plan:
    protected: dict[int, bool] = {}

    def is_protected(album_id: int) -> bool:
        """The album or any album above it is protected (asked of C9)."""
        if album_id not in protected:
            a = albums.get_album(ctx, album_id)
            protected[album_id] = bool(a["is_protected"]) or (
                a["parent_id"] is not None and is_protected(a["parent_id"]))
        return protected[album_id]

    def plan(conn: sqlite3.Connection, pid: int) -> list[Change]:
        rows = conn.execute(
            f"SELECT tag_path, origin, album_id FROM PhotoTags WHERE photo_id = ? AND removed_timestamp IS NULL "
            f"AND tag_path IN ({','.join('?' * len(tags))})", (pid, *tags)).fetchall()
        for r in rows:
            if r["origin"] == "album" and r["album_id"] is not None and is_protected(r["album_id"]):
                raise ServiceError(ErrorCode.CONFLICT, f"the tag {r['tag_path']} was written by a protected album; "
                                   "remove the photo from the album instead", {"album_id": r["album_id"]})
        return [("tag", r["tag_path"], None) for r in rows]
    return plan


# -- undo ----------------------------------------------------------------------------------
_VALUE_FIELDS = ("rating", "colour_label", "tag", *TEXT_FIELDS, *_flags.ACTION)


def _own_mark(conn: sqlite3.Connection, pid: int, field: str, undoing: int) -> Any:
    """Undoing the only change of a photo's stars or label gives back what its file had at import, also when an
    earlier version recorded them as empty before the change (CC-089)."""
    if field not in ("rating", "colour_label") or file_values.history_purged(conn, pid) \
            or file_values.decision(conn, pid, field, undoing=undoing) == "decided":
        return None
    return file_values.own_marks(conn, pid)[field]


def undo_last(ctx: RequestContext, photo_ids: list[int] | None = None) -> BatchResult:
    def tx(conn: sqlite3.Connection) -> tuple[list[int], list[str]]:
        mark = conn.execute(
            "SELECT * FROM ChangeLog c WHERE c.user_id = ? AND c.target_type = 'photo' AND c.field = 'apply' "
            "AND c.undoes_change_id IS NULL AND NOT EXISTS (SELECT 1 FROM ChangeLog u WHERE u.undoes_change_id = c.id) "
            "ORDER BY c.id DESC LIMIT 1", (ctx.user_id,)).fetchone()
        if mark is None:
            raise ServiceError(ErrorCode.CONFLICT, "there is nothing to undo")
        end = conn.execute("SELECT MIN(id) FROM ChangeLog WHERE request_id = ? AND id > ? AND field IN ('apply', 'merge') "
                           "AND undoes_change_id IS NULL", (mark["request_id"], mark["id"])).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM ChangeLog WHERE request_id = ? AND id > ? AND id < ? AND target_type = 'photo' "
            f"AND field IN ({','.join('?' * len(_VALUE_FIELDS))}) AND undoes_change_id IS NULL ORDER BY id DESC",
            (mark["request_id"], mark["id"], end or 2 ** 62, *_VALUE_FIELDS)).fetchall()
        if photo_ids is not None and not {int(r["target_id"]) for r in rows} & set(photo_ids):
            raise ServiceError(ErrorCode.CONFLICT, "that change can no longer be undone; nothing was changed")
        steps = []
        for r in rows:
            pid, field = int(r["target_id"]), r["field"]
            kind = json.loads(mark["new_value"]).get("kind")
            if field != kind and (field in _flags.ACTION or kind in _flags.ACTION):
                continue                     # a favourite or red X step holds nothing else, and no other step holds one
            old = None if r["old_value"] is None else json.loads(r["old_value"])
            new = None if r["new_value"] is None else json.loads(r["new_value"])
            now_value = _current(conn, pid, field, old or new) if field == "tag" else _current(conn, pid, field)
            if field in _flags.ACTION and now_value == old:
                continue                     # back as it was already (a red X a restore from Trash took off)
            if now_value != (new is not None if field == "tag" else new):
                raise ServiceError(ErrorCode.CONFLICT, "a later change has touched the same photos; "
                                   "the last Apply can no longer be undone", {"photo_id": pid})
            steps.append((r["id"], pid, field, old, new))
        now = utc_now()
        for change_id, pid, field, old, new in steps:
            old = old or _own_mark(conn, pid, field, change_id) or old
            _write(conn, pid, field, old, new, now, revive=True)
            audit_route.record_change(ctx, conn, "photo", pid, field, new, old, undoes_change_id=change_id)
        audit_route.record_change(ctx, conn, "photo", mark["target_id"], "apply", json.loads(mark["new_value"]), None,
                                  undoes_change_id=mark["id"])
        return list(dict.fromkeys(s[1] for s in steps)), sorted({WRITE_FIELD[s[2]] for s in steps if s[2] in WRITE_FIELD})

    photos, fields = runtime.db().write(tx)
    if photos and fields:
        _common.queue_writes(ctx, photos, fields)
    return {"changed": len(photos), "failed": []}
