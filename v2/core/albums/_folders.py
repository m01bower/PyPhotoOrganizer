"""A folder-tree album's own folders (CC-067): the tree, Move to folder, New folder, Rename and Remove.

What: the album's folders are the places of its photos (_places) plus the empty folders the operator
made (AlbumFolders). Moving photos writes AlbumFolderPlaces only (a photo moved back to its original
folder's place loses its row); renaming a folder moves everything in it; an empty folder can be removed.
Each change is one album history step ("folders"), audited, and Undo album change takes it back. The
album's tags follow through the album's own tag route (_sync.check), so the write job updates the files.
Why: the operator reorganises an imported tree inside the album without touching where photos were
found at import (PhotoFolders) or the files' places in the archive.
Outcome: the functions behind albums.list_album_folders, list_album_folder_photos, set_album_folder,
create_album_folder, update_album_folder and delete_album_folder.
"""
from __future__ import annotations

from typing import Any

from core.albums import _members as mem
from core.albums import _ops as ops
from core.albums import _places
from core.albums import _store as st
from core.albums import _sync
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, invalid, not_found
from core.contracts.shapes import Failure
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor

MAX_NAME = 100


def tree_album(album_id: Any) -> dict[str, Any]:
    a = st.album(album_id)
    if not a["is_folder_tree"] or a["membership"] != "filter":
        raise invalid("album_id", "an album made from an imported folder tree")
    return a


def clean(folder: Any, field: str = "folder") -> str:
    """A folder below the top: names joined with '/', no empty names; '' is the top itself."""
    if not isinstance(folder, str):
        raise invalid(field, "a folder of the album, its names joined with /")
    names = [x.strip() for x in folder.replace("\\", "/").split("/") if x.strip()]
    if any("|" in x for x in names):
        raise invalid(field, "a folder name cannot hold |")
    return "/".join(names)


def clean_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "a folder name")
    n = name.strip()
    if "/" in n or "\\" in n or "|" in n or len(n) > MAX_NAME:
        raise invalid("name", f"a folder name without / \\ or |, at most {MAX_NAME} characters")
    return n


def _key(folder: str) -> str:
    return folder.casefold()


def _under(folder: str, top: str) -> bool:
    return not top or _key(folder) == _key(top) or _key(folder).startswith(_key(top) + "/")


def _name_of(folder: str, a: dict[str, Any]) -> str:
    return folder.split("/")[-1] if folder else a["album_name"]


class Tree:
    """The album's photos with their folders, and every folder (spelled as first found)."""

    def __init__(self, ctx: RequestContext, a: dict[str, Any]):
        self.a = a
        self.ids = mem.members(ctx, a)
        self.where = {p: f or "" for p, f in _places.places(a, self.ids).items()}
        self.made = _places.made(a["id"])
        self.folders: dict[str, str] = {"": ""}     # key -> spelling
        for f in [*(self.where[p] for p in sorted(self.where)), *self.made]:
            names = f.split("/") if f else []
            for depth in range(1, len(names) + 1):
                path = "/".join(names[:depth])
                self.folders.setdefault(_key(path), path)

    def find(self, folder: str) -> str:
        """The folder as the tree spells it; NOT_FOUND when the album has no such folder."""
        found = self.folders.get(_key(folder))
        if found is None:
            raise not_found("folder", folder)
        return found

    def photos_in(self, folder: str, below: bool) -> list[int]:
        k = _key(folder)
        return [p for p in self.ids if _key(self.where[p]) == k or (below and _under(self.where[p], folder))]


def list_folders(ctx: RequestContext, album_id: Any) -> list[dict[str, Any]]:
    a = tree_album(album_id)
    t = Tree(ctx, a)
    direct: dict[str, list[int]] = {}
    for p in t.ids:
        direct.setdefault(_key(t.where[p]), []).append(p)
    made = {_key(f) for f in t.made}
    keys = sorted(t.folders, key=lambda k: [x.casefold() for x in t.folders[k].split("/")] if k else [])
    out = []
    for k in keys:
        folder = t.folders[k]
        inside = [p for kk, ps in direct.items() if kk == k or not k or kk.startswith(k + "/") for p in ps]
        out.append({"folder": folder, "name": _name_of(folder, a), "path": folder.split("/") if folder else [],
                    "depth": len(folder.split("/")) if folder else 0, "photo_count": len(direct.get(k, [])),
                    "total_count": len(inside), "cover_photo_id": min(inside) if inside else None,
                    "has_children": any(kk != k and (not k or kk.startswith(k + "/")) for kk in t.folders),
                    "made_here": k in made})
    return out


def folder_photos(ctx: RequestContext, album_id: Any, folder: Any, include_below: Any, cursor: str | None,
                  page_size: int | None) -> dict[str, Any]:
    size = check_page_size(page_size)
    a = tree_album(album_id)
    t = Tree(ctx, a)
    found = t.find(clean(folder))
    ids = t.photos_in(found, bool(include_below))
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = ids[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(ids) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(ids)}


# --- Changes --------------------------------------------------------------------------------------

def _set_places(op: ops.Op, a: dict[str, Any], want: dict[int, str]) -> list[int]:
    """Put photos in folders: a row where it differs from the original folder's place, none where it is the
    same. Audited as one change of folder_places (old and new rows, None for none). Returns the photos moved."""
    aid = a["id"]
    ids = sorted(want)
    rows = _places.moved(aid, ids)
    orig = _places.originals(a, ids)
    old: dict[str, str | None] = {}
    new: dict[str, str | None] = {}
    c = st.conn()
    for p in ids:
        row = None if _key(want[p]) == _key(orig.get(p) or "") and orig.get(p) is not None else want[p]
        if row == rows.get(p):
            continue
        old[str(p)], new[str(p)] = rows.get(p), row
        if row is None:
            c.execute("DELETE FROM AlbumFolderPlaces WHERE album_id = ? AND photo_id = ?", (aid, p))
        else:
            c.execute("INSERT INTO AlbumFolderPlaces (album_id, photo_id, folder) VALUES (?, ?, ?) "
                      "ON CONFLICT (album_id, photo_id) DO UPDATE SET folder = excluded.folder", (aid, p, row))
    if new:
        op.change(aid, "folder_places", old, new)
    return [int(p) for p in new]


def _set_made(op: ops.Op, aid: int, folders: list[str]) -> None:
    before = _places.made(aid)
    after = sorted(set(folders))
    if before == after:
        return
    c = st.conn()
    c.execute("DELETE FROM AlbumFolders WHERE album_id = ?", (aid,))
    c.executemany("INSERT INTO AlbumFolders (album_id, folder) VALUES (?, ?)", [(aid, f) for f in after])
    op.change(aid, "album_folders", before, after)


def _tags_follow(op: ops.Op, a: dict[str, Any], photos: list[int]) -> None:
    if photos:
        op.write |= _sync.check(op.ctx, st.album(a["id"]), set(photos))[2]


def _photos(n: int) -> str:
    return f"{n} photo" + ("" if n == 1 else "s")


def move(op: ops.Op, album_id: Any, photo_ids: Any, folder: Any, only_new: bool = False) -> dict[str, Any]:
    """Put photos in a folder of the album, as in a file manager (CC-067, CC-069): a photo of the album moves
    there; a photo not yet in the album joins it there (its place makes it a member) and gets the folder's
    tags, like the photos that came from that folder. Original folders never change. only_new: photos already
    in the album stay where they are (Add to album)."""
    a = tree_album(album_id)
    st.check_not_protected(a["id"])
    ids = list(dict.fromkeys(st.check_ids(photo_ids)))
    t = Tree(op.ctx, a)
    target = t.find(clean(folder))
    inside = set(t.ids)
    known = st.known_photos(ids)
    failed = [Failure(id=p, code=str(ErrorCode.NOT_FOUND), reason="photo not found") for p in ids if p not in known]
    joining = [p for p in ids if p in known and p not in inside]
    op.start()
    for p in joining:                     # a place row is what makes a photo put in by hand a member
        st.conn().execute("INSERT INTO AlbumFolderPlaces (album_id, photo_id, folder) VALUES (?, ?, ?) "
                          "ON CONFLICT (album_id, photo_id) DO UPDATE SET folder = excluded.folder",
                          (a["id"], p, target))
    if joining:
        op.change(a["id"], "folder_places", {str(p): None for p in joining}, {str(p): target for p in joining})
    moved = [] if only_new else _set_places(op, a, {p: target for p in ids if p in inside})
    # a folder the move empties stays, as in a file manager, until Remove empty folder takes it away
    gone = set(moved)
    left = {_key(t.where[p]) for p in t.ids if p not in gone} | {_key(target)}
    emptied = {t.where[p] for p in moved if t.where[p] and _key(t.where[p]) not in left}
    keep = [f for f in emptied if not any(w and _under(w, f) for w in left)]
    if keep:
        _set_made(op, a["id"], [*t.made, *keep])
    if moved or joining:
        what = " and ".join(x for x in (f"moved {_photos(len(moved))}" if moved else "",
                                        f"added {_photos(len(joining))}" if joining else "") if x)
        op.history(a["id"], "folders", old_name=a["album_name"], new_name=f"{what} to {_name_of(target, a)}")
    _tags_follow(op, a, [*moved, *joining])
    op.photos_changed(a["id"], joining)
    return {"changed": len(moved) + len(joining), "added": len(joining), "failed": failed, "folder": target,
            "name": _name_of(target, a)}


def take_out(op: ops.Op, a: dict[str, Any], photo_ids: Any) -> dict[str, Any]:
    """Remove from album on a folder-tree album (CC-069): photos put in by hand leave it (their place goes);
    a photo that came from the album's folders on the drive stays, as its rules hold it (CONFLICT in failed).
    A photo not in the album counts as neither."""
    st.check_not_protected(a["id"])
    ids = list(dict.fromkeys(st.check_ids(photo_ids)))
    known = st.known_photos(ids, vault_too=True)
    failed = [Failure(id=p, code=str(ErrorCode.NOT_FOUND), reason="photo not found") for p in ids if p not in known]
    asked = [p for p in ids if p in known]
    rows = _places.moved(a["id"], asked)
    by_rules = set(mem.filter_ids(op.ctx, _rules_with(a, asked))) if asked else set()
    out = [p for p in asked if p in rows and p not in by_rules]
    failed += [Failure(id=p, code=str(ErrorCode.CONFLICT),
                       reason="it came from the album's folders on the drive: move it to another folder instead")
               for p in asked if p in by_rules]
    if not out:
        return {"changed": 0, "failed": failed}
    op.start()
    for p in out:
        st.conn().execute("DELETE FROM AlbumFolderPlaces WHERE album_id = ? AND photo_id = ?", (a["id"], p))
    op.change(a["id"], "folder_places", {str(p): rows[p] for p in out}, {str(p): None for p in out})
    op.history(a["id"], "folders", old_name=a["album_name"], new_name=f"took {_photos(len(out))} out")
    _tags_follow(op, a, out)
    op.photos_changed(a["id"], out)
    return {"changed": len(out), "failed": failed}


def _rules_with(a: dict[str, Any], ids: list[int]) -> dict[str, Any]:
    """The album's own rules, narrowed to these photos (photos still in review too)."""
    rules = st.rules(a) or {"root": {"type": "group", "negate": False, "items": []}}
    return {"version": 1, "include_in_review": True, "root": {"type": "group", "negate": False, "items": [
        {"join": "and", "node": rules["root"]},
        {"join": "and", "node": {"type": "rule", "kind": "photo_ids", "photo_ids": ids}}]}}


def create(op: ops.Op, album_id: Any, parent: Any, name: Any) -> str:
    a = tree_album(album_id)
    st.check_not_protected(a["id"])
    t = Tree(op.ctx, a)
    under = t.find(clean(parent, "parent"))
    folder = f"{under}/{clean_name(name)}" if under else clean_name(name)
    if _key(folder) in t.folders:
        raise st.conflict(f"{_name_of(under, a)} already has a folder named {clean_name(name)}",
                          folder=t.folders[_key(folder)])
    op.start()
    _set_made(op, a["id"], [*t.made, folder])
    op.history(a["id"], "folders", old_name=a["album_name"], new_name=f"made the folder {folder.replace('/', ' › ')}")
    return folder


def rename(op: ops.Op, album_id: Any, folder: Any, name: Any) -> str:
    a = tree_album(album_id)
    st.check_not_protected(a["id"])
    t = Tree(op.ctx, a)
    old = t.find(clean(folder))
    if not old:
        raise invalid("folder", "the album's top folder is named by the album: rename the album instead")
    parent = old.rsplit("/", 1)[0] if "/" in old else ""
    new = f"{parent}/{clean_name(name)}" if parent else clean_name(name)
    if _key(new) in t.folders and _key(new) != _key(old):
        raise st.conflict(f"{_name_of(parent, a)} already has a folder named {clean_name(name)}",
                          folder=t.folders[_key(new)])

    def moved_to(f: str) -> str:
        return new + f[len(old):] if _under(f, old) else f
    op.start()
    photos = _set_places(op, a, {p: moved_to(t.where[p]) for p in t.photos_in(old, True)})
    _set_made(op, a["id"], [moved_to(f) for f in t.made])
    op.history(a["id"], "folders", old_name=a["album_name"],
               new_name=f"renamed the folder {old.replace('/', ' › ')} to {clean_name(name)}")
    _tags_follow(op, a, photos)
    return new


def remove(op: ops.Op, album_id: Any, folder: Any) -> None:
    a = tree_album(album_id)
    st.check_not_protected(a["id"])
    t = Tree(op.ctx, a)
    gone = t.find(clean(folder))
    if not gone:
        raise invalid("folder", "the album's top folder cannot be removed")
    held = t.photos_in(gone, True)
    if held:
        raise st.conflict(f"{_name_of(gone, a)} still holds {_photos(len(held))}: move them to another folder first",
                          folder=gone, photos=len(held))
    op.start()
    _set_made(op, a["id"], [f for f in t.made if not _under(f, gone)])
    op.history(a["id"], "folders", old_name=a["album_name"], new_name=f"removed the folder {gone.replace('/', ' › ')}")


def reverse(op: ops.Op, aid: int, field: str, old: Any, undoes: int) -> None:
    """Undo album change: put the places or the made folders back as they were (_undo)."""
    c = st.conn()
    if field == "folder_places":
        before = _places.moved(aid, [int(p) for p in old])
        for p, row in old.items():
            if row is None:
                c.execute("DELETE FROM AlbumFolderPlaces WHERE album_id = ? AND photo_id = ?", (aid, int(p)))
            else:
                c.execute("INSERT INTO AlbumFolderPlaces (album_id, photo_id, folder) VALUES (?, ?, ?) "
                          "ON CONFLICT (album_id, photo_id) DO UPDATE SET folder = excluded.folder", (aid, int(p), row))
        op.change(aid, field, {str(p): before.get(p) for p in map(int, old)}, old, undoes)
    else:
        before = _places.made(aid)
        c.execute("DELETE FROM AlbumFolders WHERE album_id = ?", (aid,))
        c.executemany("INSERT INTO AlbumFolders (album_id, folder) VALUES (?, ?)", [(aid, f) for f in old or []])
        op.change(aid, field, before, old, undoes)
