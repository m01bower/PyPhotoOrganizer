"""Undo (Ctrl+Z in the album tree editor): reverse the newest tree change made by this user.

What: every tree change left a "history" ChangeLog entry listing the ChangeLog
IDs it made; undo applies their old values back, newest first, records each
reversal with undoes_change_id, and adds a history entry of its own (which is
never undone itself). A deleted album comes back from the whole-album record
its delete made: its ID, settings, stored photos and sub-albums.
Why: Spec 3, Moving and reusing albums (Undo reverses the last tree change in
one step).
Outcome: the history entry undone; CONFLICT when there is nothing to undo or a
later change stands in the way (a name now taken, a parent gone).
"""
from __future__ import annotations

import json
from typing import Any

from core.albums import _ops as ops
from core.albums import _read
from core.albums import _store as st
from core.contracts.context import RequestContext


def _newest(ctx: RequestContext) -> Any:
    return st.q1("SELECT * FROM ChangeLog c WHERE target_type = 'album' AND field = 'history' AND user_id = ? "
                 "AND undoes_change_id IS NULL AND NOT EXISTS "
                 "(SELECT 1 FROM ChangeLog u WHERE u.undoes_change_id = c.id) ORDER BY id DESC LIMIT 1",
                 (ctx.user_id,))


def _restore(op: ops.Op, snap: dict[str, Any], undoes: int) -> int:
    row = snap["row"]
    aid = row["id"]
    if st.row(aid) is not None:
        raise st.conflict("the album exists again already", album_id=aid)
    if row["parent_id"] is not None and st.row(row["parent_id"]) is None:
        raise st.conflict("the album it was in is gone", album_id=row["parent_id"])
    st.check_name(row["album_name"], other_than=aid)
    cols = list(row)
    st.conn().execute(f"INSERT INTO Albums ({', '.join(cols)}) VALUES ({st.marks(len(cols))})",
                      [row[k] for k in cols])
    _restore_members(aid, snap["members"])
    _restore_folders(aid, snap)
    op.change(aid, "album", None, snap, undoes)
    return aid


def _restore_folders(album_id: int, snap: dict[str, Any]) -> None:
    """A folder-tree album's own folders (CC-067) come back with it (CC-083): each photo's place, for the photos
    still known (in the vault too, as members are), and the folders made in it."""
    places = {int(p): f for p, f in (snap.get("folder_places") or {}).items()}
    known = st.known_photos(list(places), vault_too=True) if places else set()
    c = st.conn()
    c.executemany("INSERT OR IGNORE INTO AlbumFolderPlaces (album_id, photo_id, folder) VALUES (?, ?, ?)",
                  [(album_id, p, f) for p, f in places.items() if p in known])
    c.executemany("INSERT OR IGNORE INTO AlbumFolders (album_id, folder) VALUES (?, ?)",
                  [(album_id, f) for f in snap.get("album_folders") or []])


def _restore_members(album_id: int, rows: list[dict[str, Any]]) -> None:
    """Put stored rows back; photos gone since are left out, and a copy row whose file revision is gone
    becomes a plain member."""
    known = st.known_photos([m["photo_id"] for m in rows if m["photo_id"] is not None], vault_too=True)
    c = st.conn()
    for m in rows:
        if m["photo_id"] not in known:
            continue
        if m["table"] == "AlbumPhotos" and st.q1("SELECT 1 FROM UniquePhotos WHERE file_hash = ?",
                                                 (m["file_hash"],)) is not None:
            c.execute("INSERT OR IGNORE INTO AlbumPhotos (album_id, file_hash, added_timestamp, display_order, "
                      "relative_album_path, photo_id, copied_version) VALUES (?,?,?,?,?,?,?)",
                      (album_id, m["file_hash"], m["added_timestamp"], m["display_order"], m["relative_album_path"],
                       m["photo_id"], m["copied_version"]))
        else:
            c.execute("INSERT OR IGNORE INTO AlbumMembers (album_id, photo_id, position, added_timestamp) "
                      "VALUES (?,?,?,?)", (album_id, m["photo_id"], m.get("position", m.get("display_order")),
                                           m["added_timestamp"]))


def _reverse(op: ops.Op, ch: Any) -> int:
    aid = int(ch["target_id"])
    field = ch["field"]
    old = json.loads(ch["old_value"]) if ch["old_value"] is not None else None
    new = json.loads(ch["new_value"]) if ch["new_value"] is not None else None
    if field == "album" and old is not None:
        return _restore(op, old, ch["id"])
    if st.row(aid) is None:
        raise st.conflict("a later change removed the album", album_id=aid)
    if field == "album":
        if st.has_children(aid):
            raise st.conflict("albums were put inside it since", album_id=aid)
        op.write |= ops.drop(op, aid, undoes=ch["id"])
    elif field == "photos" and new:
        ops.remove_rows(op, aid, new, undoes=ch["id"])
    elif field == "photos" and old:
        _restore_members(aid, old)
        op.change(aid, "photos", None, [m["photo_id"] for m in old], ch["id"])
    elif field in ("folder_places", "album_folders"):     # a folder-tree album's folders (CC-067)
        from core.albums import _folders
        _folders.reverse(op, aid, field, old, ch["id"])
    elif field in ops.UNDO_COLUMNS:
        value = ops.stored(field, old)
        if field == "parent_id" and value is not None:
            if st.row(value) is None or value == aid or value in st.descendants(aid):
                raise st.conflict("the album it was in is gone or now inside it", album_id=value)
        op.set_columns(aid, {field: value}, undoes=ch["id"])
    return aid


def undo(ctx: RequestContext, album_id: int | None = None) -> dict[str, Any]:
    def work(op: ops.Op) -> dict[str, Any]:
        marker = _newest(ctx)
        if marker is None:
            raise st.conflict("there is nothing to undo")
        info = json.loads(marker["new_value"])
        h = st.q1("SELECT * FROM AlbumHistory WHERE id = ?", (info["history_id"],))
        if album_id is not None and h["album_id"] != album_id:
            raise st.conflict("that change can no longer be undone; nothing was changed")
        op.start()
        touched = set()
        for cid in reversed(info["changes"]):
            ch = st.q1("SELECT * FROM ChangeLog WHERE id = ?", (cid,))
            if ch is not None:
                touched.add(_reverse(op, ch))
        if h["action"] == "folders":   # its names say what was done to the folders (CC-067)
            op.history(h["album_id"], "folders", old_name=h["old_name"], new_name=f"took back: {h['new_name']}",
                       undoes=marker["id"])
        else:
            op.history(h["album_id"], h["action"], old_name=h["new_name"], new_name=h["old_name"],
                       old_parent=h["new_parent"], new_parent=h["old_parent"], undoes=marker["id"])
        alive = {a for a in touched if st.row(a) is not None}
        op.dirty |= alive | {d for a in alive for d in st.descendants(a)}
        op.reshaped |= touched
        return _read.history_entry(h)
    return ops.run(ctx, work)
