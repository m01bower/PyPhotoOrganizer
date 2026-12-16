"""The album tree editor's drafts (AlbumDrafts): changes collected, previewed, then written or discarded.

What: a draft is its rows in AlbumDrafts. Row seq 0 is the draft itself (when
it was started), so an empty draft is kept too; every later row is one change,
applied in seq order. Preview applies the changes in a transaction that is
always rolled back; Write applies them in one transaction that commits only if
every change keeps every rule.
Why: Spec 3 and 7, Album tree editor: changes are visual only until Write.
Outcome: the same rules as the single calls, because each change runs through
the same code (core.albums._ops).
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from core.albums import _members as mem
from core.albums import _ops as ops
from core.albums import _read
from core.albums import _refresh
from core.albums import _store as st
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.db.connection import utc_now
from core.shared import runtime

MAX_CHANGES = 1000
PAYLOAD_NEEDS = {"create": ("name",), "rename": ("name",), "move": (), "delete": (), "convert": ("membership",),
                 "merge": ("into_ref",), "set_settings": (), "add_photos": ("photo_ids",),
                 "remove_photos": ("photo_ids",), "reorder": ("photo_ids",)}


class _Rollback(Exception):
    """Ends a preview's transaction without keeping anything."""


def _rows(draft_id: Any) -> list[Any]:
    rows = st.q("SELECT * FROM AlbumDrafts WHERE draft_id = ? ORDER BY seq", (draft_id,))
    if not rows or rows[0]["seq"] != 0:
        raise not_found("album draft", draft_id)
    return rows


def _shape(rows: list[Any]) -> dict[str, Any]:
    return {"draft_id": rows[0]["draft_id"], "created": rows[0]["created_timestamp"],
            "changes": [{"seq": r["seq"], "change_type": r["change_type"], "album_ref": r["album_ref"],
                         "payload": json.loads(r["payload"]), "created": r["created_timestamp"]} for r in rows[1:]]}


def create(ctx: RequestContext) -> dict[str, Any]:
    draft_id = uuid.uuid4().hex[:16]
    with runtime.db().transaction() as conn:
        conn.execute("INSERT INTO AlbumDrafts (draft_id, seq, change_type, album_ref, payload, created_timestamp) "
                     "VALUES (?, 0, 'set_settings', NULL, '{}', ?)", (draft_id, utc_now()))
    return get(draft_id)


def get(draft_id: Any) -> dict[str, Any]:
    return _shape(_rows(draft_id))


def list_drafts(cursor: str | None, page_size: int | None) -> Any:
    ids = [r[0] for r in st.q("SELECT draft_id FROM AlbumDrafts WHERE seq = 0 ORDER BY id DESC")]
    return _read.page(ids, cursor, page_size, get)


def _ref_ok(changes: list[dict[str, Any]], ref: Any) -> bool:
    if ref is None:
        return True
    if isinstance(ref, str) and ref.startswith("new:"):
        return any(c["change_type"] == "create" and f"new:{c['seq']}" == ref for c in changes)
    return isinstance(ref, str) and ref.isdigit() and st.row(int(ref)) is not None


def add_change(draft_id: Any, change: Any) -> dict[str, Any]:
    d = get(draft_id)
    kind = change.get("change_type") if isinstance(change, dict) else None
    if kind not in PAYLOAD_NEEDS:
        raise invalid("change_type", "unknown change type")
    payload = change.get("payload") or {}
    if not isinstance(payload, dict) or any(k not in payload for k in PAYLOAD_NEEDS[kind]):
        raise invalid("payload", f"a {kind} change needs {', '.join(PAYLOAD_NEEDS[kind]) or 'nothing more'}")
    if len(d["changes"]) >= MAX_CHANGES:
        raise invalid("change", f"at most {MAX_CHANGES:,} changes in a draft")
    ref = change.get("album_ref")
    if kind != "create" and ref is None:
        raise invalid("album_ref", "which album does this change?")
    for r in (ref, payload.get("parent_ref"), payload.get("into_ref")):
        if not _ref_ok(d["changes"], r):
            raise not_found("album", r)
    seq = max((c["seq"] for c in d["changes"]), default=0) + 1
    with runtime.db().transaction() as conn:
        conn.execute("INSERT INTO AlbumDrafts (draft_id, seq, change_type, album_ref, payload, created_timestamp) "
                     "VALUES (?,?,?,?,?,?)", (draft_id, seq, kind, ref, json.dumps(payload), utc_now()))
    return get(draft_id)


def remove_change(draft_id: Any, seq: Any) -> dict[str, Any]:
    d = get(draft_id)
    c = next((c for c in d["changes"] if c["seq"] == seq), None)
    if c is None:
        raise not_found("draft change", seq)
    ref = f"new:{seq}"
    if c["change_type"] == "create" and any(
            ref in (o["album_ref"], o["payload"].get("parent_ref"), o["payload"].get("into_ref"))
            for o in d["changes"] if o["seq"] != seq):
        raise st.conflict("a later change uses the album this change creates")
    with runtime.db().transaction() as conn:
        conn.execute("DELETE FROM AlbumDrafts WHERE draft_id = ? AND seq = ?", (draft_id, seq))
    return get(draft_id)


def delete(draft_id: Any) -> None:
    _rows(draft_id)
    with runtime.db().transaction() as conn:
        conn.execute("DELETE FROM AlbumDrafts WHERE draft_id = ?", (draft_id,))


# --- Applying changes --------------------------------------------------------------------------

def _resolve(ref: Any, made: dict[str, int]) -> int | None:
    if ref is None:
        return None
    if isinstance(ref, str) and ref.startswith("new:"):
        if ref not in made:
            raise not_found("album", ref)
        return made[ref]
    if not (isinstance(ref, str) and ref.isdigit()):
        raise not_found("album", ref)
    return int(ref)


def _name(album_id: int | None) -> str:
    a = st.row(album_id) if album_id is not None else None
    return a["album_name"] if a else f"album {album_id}"


def _apply(op: ops.Op, c: dict[str, Any], made: dict[str, int]) -> tuple[int | None, str]:
    """Apply one change; returns the album it changes (for its effect) and what it does in words."""
    p, kind = c["payload"], c["change_type"]
    if kind == "create":
        spec = {k: v for k, v in p.items() if k != "parent_ref"}
        if "parent_ref" in p:
            spec["parent_id"] = _resolve(p["parent_ref"], made)
        aid = ops.create(op, spec)
        made[f"new:{c['seq']}"] = aid
        return aid, f"Create {_name(aid)}"
    aid = _resolve(c["album_ref"], made)
    name = _name(aid)
    st.album(aid)
    if kind == "rename":
        ops.update(op, aid, {"name": p["name"]})  # type: ignore[arg-type]
        return aid, f"Rename {name} to {p['name']}"
    if kind == "move":
        parent = _resolve(p.get("parent_ref"), made)
        ops.move(op, aid, parent, p.get("position"))  # type: ignore[arg-type]
        return aid, f"Move {name} {'under ' + _name(parent) if parent is not None else 'to the top level'}"
    if kind == "delete":
        ops.delete(op, aid)  # type: ignore[arg-type]
        return aid, f"Delete {name}"
    if kind == "convert":
        ops.convert(op, aid, p["membership"], p.get("filter_id"), p.get("scope"))  # type: ignore[arg-type]
        return aid, f"Make {name} {str(p['membership']).replace('_', '-')}"
    if kind == "merge":
        into = _resolve(p["into_ref"], made)
        ops.merge(op, aid, into)  # type: ignore[arg-type]
        return into, f"Merge {name} into {_name(into)}"
    if kind == "set_settings":
        ops.update(op, aid, p)  # type: ignore[arg-type]
        return aid, f"Change the settings of {name}"
    if kind == "add_photos":
        ops.add(op, aid, p["photo_ids"])  # type: ignore[arg-type]
        return aid, f"Add {len(p['photo_ids'])} photos to {name}"
    if kind == "remove_photos":
        ops.remove(op, aid, p["photo_ids"])  # type: ignore[arg-type]
        return aid, f"Remove {len(p['photo_ids'])} photos from {name}"
    ops.order(op, aid, p["photo_ids"])  # type: ignore[arg-type]
    return aid, f"Reorder {name}"


def _refs(c: dict[str, Any], made: dict[str, int]) -> set[int]:
    out = set()
    for ref in (c["album_ref"], c["payload"].get("parent_ref"), c["payload"].get("into_ref")):
        try:
            aid = _resolve(ref, made)
        except ServiceError:
            continue
        if aid is not None and st.row(aid) is not None:
            out.add(aid)
    return out


def _around(ctx: RequestContext, ids: set[int]) -> set[int]:
    """The albums a change near these albums can affect: their whole top-level trees and their dependents."""
    trees: set[int] = set()
    for aid in ids:
        if st.row(aid) is not None:
            t = st.top(aid)
            trees |= {t, *st.descendants(t)}
    return trees | mem.dependents(ctx, trees)


def _sets(ctx: RequestContext, ids: set[int]) -> dict[int, set[int]]:
    return {i: set(mem.members(ctx, a)) for i in ids if (a := st.row(i)) is not None}


def _effect(before: set[int], after: set[int]) -> str:
    join, leave = len(after - before), len(before - after)
    parts = []
    if join:
        parts.append(f"{join} photo{'s' if join != 1 else ''} join{'s' if join == 1 else ''}")
    if leave:
        parts.append(f"{leave} leave{'s' if leave == 1 else ''}" if parts else
                     f"{leave} photo{'s' if leave != 1 else ''} leave{'s' if leave == 1 else ''}")
    return f"{', '.join(parts)} ({len(before)} to {len(after)})" if parts else ""


def preview(ctx: RequestContext, draft_id: Any, album_ref: Any) -> dict[str, Any]:
    d = get(draft_id)
    if album_ref is not None and not _ref_ok(d["changes"], album_ref):
        raise not_found("album", album_ref)
    out: dict[str, Any] = {"draft_id": draft_id, "changes": [], "photo_count": 0, "photo_ids": []}
    try:
        with runtime.db().transaction() as conn:
            op = ops.Op(ctx, defer_filters=True)
            made: dict[str, int] = {}
            for c in d["changes"]:
                near = _around(ctx, _refs(c, made))
                before = _sets(ctx, near)
                conn.execute("SAVEPOINT draft_change")
                try:
                    target, text = _apply(op, c, made)
                    problem = None
                except (ServiceError, sqlite3.IntegrityError) as e:
                    conn.execute("ROLLBACK TO draft_change")
                    target, text = None, c["change_type"].replace("_", " ").capitalize()
                    problem = e.message if isinstance(e, ServiceError) else str(e)
                conn.execute("RELEASE draft_change")
                after = _sets(ctx, near | _around(ctx, _refs(c, made)) | ({target} if target else set()))
                knock = []
                for i in sorted(set(before) | set(after)):
                    b, a = before.get(i, set()), after.get(i, set())
                    if b != a and i != target:
                        knock.append({"album_id": i, "path": st.path(i) if st.row(i) else [], "join": len(a - b),
                                      "leave": len(b - a), "before": len(b), "after": len(a)})
                out["changes"].append({"seq": c["seq"], "description": text, "problem": problem, "knock_on": knock,
                                       "effect": _effect(before.get(target, set()), after.get(target, set()))
                                       if target is not None else ""})
            if album_ref is not None:
                try:
                    aid = _resolve(album_ref, made)
                    a = st.row(aid) if aid is not None else None
                    if a is not None:
                        ids = mem.members(ctx, a)
                        out["photo_count"], out["photo_ids"] = len(ids), ids[:50]
                except ServiceError:
                    pass
            raise _Rollback
    except _Rollback:
        pass
    out["can_write"] = all(c["problem"] is None for c in out["changes"])
    return out


def write(ctx: RequestContext, draft_id: Any) -> dict[str, Any]:
    d = get(draft_id)
    op = ops.Op(ctx, defer_filters=True)
    made: dict[str, int] = {}
    touched: set[int] = set()
    with runtime.db().transaction() as conn:
        for c in d["changes"]:
            try:
                target, _ = _apply(op, c, made)
            except sqlite3.IntegrityError as e:
                raise ServiceError(ErrorCode.CONFLICT, f"change {c['seq']}: {e}",
                                   {"seq": c["seq"], "problem": str(e), "code": str(ErrorCode.CONFLICT)}) from None
            except ServiceError as e:
                if e.code is ErrorCode.INVALID_INPUT and e.message.endswith(ops.CHOOSE_SCOPE):
                    raise
                raise ServiceError(ErrorCode.CONFLICT, f"change {c['seq']}: {e.message}",
                                   {"seq": c["seq"], "problem": e.message, "code": str(e.code)}) from None
            if target is not None:
                touched.add(target)
        op.settle()
        conn.execute("DELETE FROM AlbumDrafts WHERE draft_id = ?", (draft_id,))
    ops.flush(op)
    job_id = _refresh.submit(ctx, sorted(op.refresh)) if op.refresh else None
    return {"albums_changed": len(touched), "created": made, "job_id": job_id}
