"""The real C12 instruction functions behind service.py: list, add, change, remove,
Undo, Redo, Back to the original and quarter turns.

Every call is one transaction and one Undo step (_store). After it the changed
photos' thumbnails are made again (C7 raises their version) and the changed
fields are queued for the write job (C6).
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PIL import Image

import core.filewriter.service as filewriter
import core.images.service as images
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import BatchResult, Failure, PhotoId
from core.edits import _draw, _iphone_apply, _rules, _store
from core.shared import runtime, storage

if TYPE_CHECKING:  # service.py imports this module
    from core.edits.service import EditList, NewEdit

INLINE_THUMBNAILS = 50
"""Up to this many changed photos get their thumbnails made at once; more go to a Rebuild thumbnails job."""


def after_change(ctx: RequestContext, changed: dict[int, set[str]]) -> None:
    """Thumbnails made again (raising the version) and the changed fields queued for the files."""
    if not changed:
        return
    ids = sorted(changed)
    if len(ids) <= INLINE_THUMBNAILS:
        images.run_make_thumbnails(ctx, ids)
    else:
        images.start_rebuild_thumbnails(ctx, ids)
    for fields in sorted({tuple(sorted(f)) for f in changed.values()}):
        filewriter.run_queue_writes(ctx, [p for p in ids if tuple(sorted(changed[p])) == fields], list(fields))


def _failure(photo_id: Any, code: ErrorCode, reason: str) -> Failure:
    return {"id": photo_id, "code": str(code), "reason": reason}


def _batch(ctx: RequestContext, photo_ids: Any, change: Callable[[RequestContext, sqlite3.Connection, sqlite3.Row],
           set[str]], *, allow_video: bool = False) -> BatchResult:
    """Run change on each photo in one transaction (one Undo step); bad photos go to failed."""
    ids = _rules.check_ids(photo_ids)
    failed: list[Failure] = []
    changed: dict[int, set[str]] = {}

    def write(conn: sqlite3.Connection) -> None:
        failed.clear()
        changed.clear()
        step = _store.step_context(conn, ctx)
        for pid in ids:
            row = _store.photo(conn, pid)
            if row is None:
                failed.append(_failure(pid, ErrorCode.NOT_FOUND, f"photo {pid} was not found"))
            elif row["media_kind"] == "video" and not allow_video:
                failed.append(_failure(pid, ErrorCode.INVALID_INPUT, "videos cannot be edited"))
            else:
                try:
                    fields = change(step, conn, row)
                except ServiceError as exc:  # raised before the photo was written
                    failed.append(_failure(pid, exc.code, exc.message))
                    continue
                if fields:
                    changed[pid] = fields

    runtime.db().write(write)
    after_change(ctx, changed)
    return {"changed": len(changed), "failed": failed}


def _one(ctx: RequestContext, photo_id: PhotoId, edit_id: Any,
         new_list: Callable[[list[dict[str, Any]], int], list[dict[str, Any]]]) -> EditList:
    """A change to one active instruction of one photo (update or remove)."""
    changed: dict[int, set[str]] = {}

    def write(conn: sqlite3.Connection) -> None:
        if _store.photo(conn, photo_id) is None:
            raise not_found("photo", photo_id)
        now = _store.active(conn, photo_id)
        index = next((i for i, e in enumerate(now) if e["id"] == edit_id and not isinstance(edit_id, bool)), None)
        if index is None:
            raise not_found("edit", edit_id)
        target = new_list(now, index)
        fields = _store.change(_store.step_context(conn, ctx), conn, photo_id, edits=target)
        changed.update({photo_id: fields} if fields else {})

    runtime.db().write(write)
    after_change(ctx, changed)
    return get_edits(ctx, photo_id)


# -- the contract ----------------------------------------------------------

def get_edits(ctx: RequestContext, photo_id: PhotoId) -> EditList:
    conn = runtime.db().connection()
    row = _store.photo(conn, photo_id)
    if row is None:
        raise not_found("photo", photo_id)
    st = _store.stacks(conn, photo_id)
    flag = row["orientation"] or 1
    turns = _store.turns_between(_store.imported_orientation(conn, photo_id, flag), flag)
    edits = [{"edit_id": e["id"], "kind": e["kind"], "name": _rules.name(e["kind"], e["params"]),
              "position": n, "params": e["params"], "from_iphone": _iphone_apply.is_iphone(e)}
             for n, e in enumerate(_store.active(conn, photo_id), 1)]
    return {"photo_id": photo_id, "edits": edits, "quarter_turns": turns,  # type: ignore[typeddict-item]
            "iphone": _iphone_apply.info(conn, photo_id), "can_undo": bool(st.undo), "can_redo": bool(st.redo),
            "undo_steps": len(st.undo)}


def add_edit(ctx: RequestContext, photo_ids: list[PhotoId], edit: NewEdit) -> BatchResult:
    if not isinstance(edit, dict):
        raise invalid("edit", "must be {kind, params}")
    kind = edit.get("kind")
    params = _rules.check_params(kind, edit.get("params", {}))
    new = {"kind": kind, "params": params}

    def change(step: RequestContext, conn: sqlite3.Connection, row: sqlite3.Row) -> set[str]:
        now = _store.active(conn, row["photo_id"])
        if kind in _rules.ONCE and any(e["kind"] == kind for e in now):
            return set()            # on the photo already: pressed again it changes nothing (not counted)
        if _rules.squared(new):     # first in the list, in place of the straighten and crop (CC-049)
            return _store.change(step, conn, row["photo_id"], edits=_rules.squared_first(now, new))
        return _store.change(step, conn, row["photo_id"], edits=[*now, new])
    return _batch(ctx, photo_ids, change)


def update_edit(ctx: RequestContext, photo_id: PhotoId, edit_id: int, params: dict[str, Any]) -> EditList:
    def new_list(now: list[dict[str, Any]], i: int) -> list[dict[str, Any]]:
        if now[i]["kind"] == "underwater":
            raise ServiceError(ErrorCode.CONFLICT, "the underwater fix is changed through core.underwater",
                               {"edit_id": edit_id})
        new = {**now[i], "params": _rules.check_params(now[i]["kind"], params)}
        if _rules.squared(new):     # first in the list, in place of the straighten (CC-049)
            return _rules.squared_first(now[:i] + now[i + 1:], new)
        return [*now[:i], new, *now[i + 1:]]
    return _one(ctx, photo_id, edit_id, new_list)


def remove_edit(ctx: RequestContext, photo_id: PhotoId, edit_id: int) -> EditList:
    return _one(ctx, photo_id, edit_id, lambda now, i: now[:i] + now[i + 1:])


def _move(ctx: RequestContext, photo_id: PhotoId, undo: bool) -> BatchResult:
    """Undo or Redo the newest step on the photo, on every photo where it is still the newest."""
    changed: dict[int, set[str]] = {}

    def write(conn: sqlite3.Connection) -> None:
        if _store.photo(conn, photo_id) is None:
            raise not_found("photo", photo_id)
        st = _store.stacks(conn, photo_id)
        stack = st.undo if undo else st.redo
        if not stack:
            raise ServiceError(ErrorCode.CONFLICT, f"nothing to {'undo' if undo else 'redo'} on this photo",
                               {"photo_id": photo_id})
        request_id = stack[-1].request_id
        step_ctx = _store.step_context(conn, ctx)
        for pid in _store.photos_of_step(conn, request_id):
            other = _store.stacks(conn, pid)
            top = (other.undo if undo else other.redo)[-1:] or [None]
            if top[0] is not None and top[0].request_id == request_id:
                fields = _store.put_back(step_ctx, conn, pid, top[0])
                if fields:
                    changed[pid] = fields

    runtime.db().write(write)
    after_change(ctx, changed)
    return {"changed": len(changed), "failed": []}


def undo_edit(ctx: RequestContext, photo_id: PhotoId) -> BatchResult:
    return _move(ctx, photo_id, undo=True)


def restore_edit(ctx: RequestContext, photo_id: PhotoId) -> BatchResult:
    return _move(ctx, photo_id, undo=False)


def delete_edits(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    def change(step: RequestContext, conn: sqlite3.Connection, row: sqlite3.Row) -> set[str]:
        pid = row["photo_id"]
        flag = row["orientation"]
        original = None if flag is None else _store.imported_orientation(conn, pid, flag)
        return _store.change(step, conn, pid, edits=[], orientation=original)
    return _batch(ctx, photo_ids, change, allow_video=True)


def update_orientation(ctx: RequestContext, photo_ids: list[PhotoId], quarter_turns: int) -> BatchResult:
    if not isinstance(quarter_turns, int) or isinstance(quarter_turns, bool) or quarter_turns not in (1, 2, 3):
        raise invalid("quarter_turns", "must be 1, 2 or 3")

    def change(step: RequestContext, conn: sqlite3.Connection, row: sqlite3.Row) -> set[str]:
        if row["orientation"] is None:
            raise ServiceError(ErrorCode.NOT_FOUND, "the photo has no fields to turn yet", {"id": row["photo_id"]})
        pid, flag = row["photo_id"], row["orientation"]
        now = _store.active(conn, pid)
        aspect = _shown_aspect(conn, pid, flag) if any(e["kind"] == "red_eye" for e in now) else None
        # a crop and red eyes turn with the photo, in the same Undo step, so they stay on the same part of it
        return _store.change(step, conn, pid, edits=_rules.turned(now, quarter_turns, aspect),
                             orientation=_store.turn(flag, quarter_turns))
    return _batch(ctx, photo_ids, change, allow_video=True)


def _shown_aspect(conn: sqlite3.Connection, photo_id: int, flag: int) -> float | None:
    """Width / height of the photo as shown with the orientation flag (the file's header only); None
    when the file cannot be read."""
    try:
        _, root_id, rel = _draw._current_file(conn, photo_id)
        with Image.open(storage.resolve(runtime.db(), root_id, rel)) as img:
            w, h = img.size
    except (ServiceError, OSError, ValueError, SyntaxError):
        return None
    return h / w if flag in (5, 6, 7, 8) else w / h


def set_underwater(ctx: RequestContext, photo_ids: list[PhotoId], params: Any, params_by_photo: Any) -> BatchResult:
    """run_set_underwater: C16's touch-ups become the photo's one 'underwater' instruction (None removes it).
    params_by_photo gives a photo its own params instead of params, in the same Undo step."""
    by_photo = _rules.check_underwater(photo_ids, params, params_by_photo)

    def change(step: RequestContext, conn: sqlite3.Connection, row: sqlite3.Row) -> set[str]:
        wanted = by_photo.get(row["photo_id"], params)
        now = _store.active(conn, row["photo_id"])
        i = next((n for n, e in enumerate(now) if e["kind"] == "underwater"), None)
        if wanted is None:
            target = now if i is None else now[:i] + now[i + 1:]
        elif i is None:
            target = [*now, {"kind": "underwater", "params": dict(wanted)}]
        else:
            target = [*now[:i], {**now[i], "params": dict(wanted)}, *now[i + 1:]]
        return _store.change(step, conn, row["photo_id"], edits=target)
    return _batch(ctx, photo_ids, change)
