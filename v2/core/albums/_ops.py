"""Every change to the album tree and to hand-picked photos, in one write transaction.

What: Op carries one request's changes: each is recorded through the audit route
(target album, field = the Albums column, or "album" for a whole album created
or deleted, "photos" for photos added or removed); every tree change also gets
an AlbumHistory row and a "history" ChangeLog entry listing the ChangeLog IDs
it made, which is what Undo reverses. settle() then brings the albums the
change touched up to date (tags, filter albums' counts) and run() queues the
photos whose album tags changed for the write job (C6).
Why: one route for the public calls and for the album tree editor's drafts,
so a draft's Write follows exactly the rules of the single calls.
Outcome: create, update, move, convert, protect, pin, delete, merge, add,
remove and order, each checking every rule of the contract.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, TypeVar, get_args

import core.filewriter.service as filewriter
from core.albums import _members as mem
from core.albums import _store as st
from core.albums import _sync
from core.albums import _tags as tags
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, invalid, not_found
from core.contracts.shapes import BatchResult, Failure
from core.db.connection import utc_now
from core.filters.service import GroupLevel, SortField
from core.shared import runtime
from core.shared.audit_route import record_change

T = TypeVar("T")

LEVELS = set(get_args(GroupLevel))
SORT_FIELDS = set(get_args(SortField))
MAX_LEVELS = 3
SETTING_COLUMNS = {
    "name": "album_name", "rules": "rules_json", "group_by": "group_by",
    "write_tags": "write_tags", "suggest_filter_id": "suggest_filter_id", "sort": "sort_json",
    "tag_mode": "tag_mode", "tag_path": "tag_path", "export_enabled": "export_enabled",
    "export_shape": "export_shape", "target_type": "target_type", "export_root_id": "storage_root_id",
    "target_ref": "target_ref", "copy_name_mode": "copy_name_mode", "copy_name_template": "copy_name_template",
    "sync_deletions": "sync_deletions"}
UNDO_COLUMNS = set(SETTING_COLUMNS.values()) | {"parent_id", "sort_order", "membership", "is_protected",
                                                "is_pinned", "holiday_key", "is_folder_tree", "shared_with"}
EXPORT_KEYS = {"export_enabled", "export_shape", "target_type", "export_root_id", "target_ref", "copy_name_mode",
               "copy_name_template", "sync_deletions"}
"""Export settings: they may change on a protected album too (CC-004 item 14)."""
JSON_COLUMNS = {"group_by", "sort_json", "rules_json", "shared_with"}
BOOL_KEYS = {"write_tags", "export_enabled", "sync_deletions"}
CHOICES = {"tag_mode": ("album_path", "custom"), "export_shape": ("one_folder", "tree"),
           "target_type": ("folder", "meural", "google_photos", None), "copy_name_mode": ("archive", "template")}
MAX_SHARED_WITH = 100
OPERATOR = 1


def stored(column: str, value: Any) -> Any:
    """A value in the form its Albums column holds."""
    if column == "shared_with":
        return json.dumps(value or [])
    if column in JSON_COLUMNS:
        return json.dumps(value) if value else None
    return int(value) if isinstance(value, bool) else value


def shown(column: str, value: Any) -> Any:
    """A column value as the audit shows it (JSON columns decoded)."""
    return json.loads(value) if column in JSON_COLUMNS and value else value


def recent_stamp() -> str:
    """Microseconds, so albums photos were added to within one second still keep their order."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Op:
    """One request's changes inside its write transaction."""

    def __init__(self, ctx: RequestContext, *, defer_filters: bool = False):
        self.ctx = ctx
        self.defer = defer_filters        # drafts: filter albums are brought up to date by a refresh job
        self.changes: list[int] = []      # ChangeLog IDs of the tree change in progress
        self.dirty: set[int] = set()      # albums to bring fully up to date
        self.reshaped: set[int] = set()   # albums whose photos changed wholesale (their dependents follow)
        self.photos: dict[int, set[int]] = {}   # album -> photos added or removed
        self.write: set[int] = set()      # photos whose album tags changed
        self.refresh: set[int] = set()    # filter albums left for the refresh job

    def start(self) -> None:
        self.changes = []

    def change(self, album_id: int, field: str, old: Any, new: Any, undoes: int | None = None) -> int | None:
        cid = record_change(self.ctx, st.conn(), "album", album_id, field, old, new, undoes)
        if cid is not None:
            self.changes.append(cid)
        return cid

    def set_columns(self, album_id: int, cols: dict[str, Any], undoes: int | None = None) -> set[str]:
        """Set Albums columns (stored form); returns the columns that really changed."""
        a = st.album(album_id)
        diff = {c: v for c, v in cols.items() if a[c] != v}
        for c, v in diff.items():
            self.change(album_id, c, shown(c, a[c]), shown(c, v), undoes)
        if diff:
            sets = ", ".join(f"{c} = ?" for c in diff)
            st.conn().execute(f"UPDATE Albums SET {sets} WHERE id = ?", (*diff.values(), album_id))
        return set(diff)

    def history(self, album_id: int, action: str, *, old_name: str | None = None, new_name: str | None = None,
                old_parent: int | None = None, new_parent: int | None = None, undoes: int | None = None) -> int:
        hid = int(st.conn().execute(
            "INSERT INTO AlbumHistory (album_id, action, old_name, new_name, old_parent, new_parent, request_id, "
            "timestamp) VALUES (?,?,?,?,?,?,?,?)",
            (album_id, action, old_name, new_name, old_parent, new_parent, self.ctx.request_id, utc_now())).lastrowid)
        record_change(self.ctx, st.conn(), "album", album_id, "history", None,
                      {"history_id": hid, "action": action, "changes": self.changes}, undoes)
        self.changes = []
        return hid

    def photos_changed(self, album_id: int, photo_ids: list[int]) -> None:
        if photo_ids:
            self.photos.setdefault(album_id, set()).update(photo_ids)

    def settle(self) -> None:
        """Bring every album the request touched up to date, parents before children."""
        ctx = self.ctx
        if self.reshaped:
            self.dirty |= mem.dependents(ctx, self.reshaped)
        checks: dict[int, set[int]] = {}
        if self.photos:
            changed = set().union(*self.photos.values())
            for aid in mem.dependents(ctx, set(self.photos)):
                checks[aid] = changed
        for aid, pids in self.photos.items():
            a = st.row(aid)
            if a is not None and aid not in self.dirty and a["membership"] == "hand_picked":
                self.write |= tags.sync(ctx, aid, tags.desired(ctx, a, only=pids), only=pids)
        for aid in sorted(self.dirty, key=lambda i: len(st.ancestors(i))):
            a = st.row(aid)
            if a is None:
                continue
            if a["membership"] == "filter" and self.defer:
                self.refresh.add(aid)
            else:
                self.write |= _sync.resync(ctx, a)[2]
        for aid, pids in checks.items():
            a = st.row(aid)
            if a is None or aid in self.dirty or a["membership"] != "filter":
                continue
            if self.defer:
                self.refresh.add(aid)
            else:
                self.write |= _sync.check(ctx, a, pids)[2]
        self.dirty, self.reshaped, self.photos = set(), set(), {}


def run(ctx: RequestContext, fn: Callable[[Op], T]) -> T:
    """Run fn in one write transaction, settle, commit, then queue the tag writes."""
    op = Op(ctx)
    try:
        with runtime.db().transaction():
            result = fn(op)
            op.settle()
    except sqlite3.IntegrityError as exc:       # a name taken by a change made at the same moment
        raise st.conflict(f"the change clashes with another album: {exc}") from None
    flush(op)
    return result


def flush(op: Op) -> None:
    ids = sorted(op.write)
    for start in range(0, len(ids), st.MAX_IDS):
        filewriter.run_queue_writes(op.ctx, ids[start:start + st.MAX_IDS], ["albums"])


# --- Checks ------------------------------------------------------------------------------------

def check_levels(group_by: Any) -> list[str]:
    if group_by is None:
        return []
    if not isinstance(group_by, list) or len(group_by) > MAX_LEVELS or len(set(group_by)) != len(group_by) \
            or any(g not in LEVELS for g in group_by):
        raise invalid("group_by", f"up to {MAX_LEVELS} different grouping levels")
    return group_by


def check_sort(sort: Any) -> list[dict[str, Any]]:
    if sort is None:
        return []
    if not isinstance(sort, list) or len(sort) > MAX_LEVELS or any(
            not isinstance(k, dict) or k.get("field") not in SORT_FIELDS for k in sort):
        raise invalid("sort", f"up to {MAX_LEVELS} sort keys, each a known field")
    return [{"field": k["field"], "descending": bool(k.get("descending", False))} for k in sort]


def check_tag_path(tag_mode: Any, tag_path: Any) -> str | None:
    if tag_mode not in CHOICES["tag_mode"]:
        raise invalid("tag_mode", "album_path or custom")
    if tag_path is None or tag_path == "":
        if tag_mode == "custom":
            raise invalid("tag_path", "a custom tag target needs a tag")
        return None
    if not isinstance(tag_path, str) or any(not level.strip() for level in tag_path.split("|")):
        raise invalid("tag_path", "a tag path such as Selects|Kitchen top 30")
    return "|".join(level.strip() for level in tag_path.split("|"))


def check_parent_kind(parent: dict[str, Any] | None, membership: str) -> None:
    if parent is not None and parent["membership"] == "filter" and membership != "filter":
        raise st.conflict("nothing hand-picked goes inside a smart album, because its photos are worked out")


def check_kind(membership: Any) -> str:
    if membership not in ("hand_picked", "filter"):
        raise invalid("membership", "hand_picked or filter (a smart album)")
    return membership


def self_reference() -> Exception:
    return st.conflict("the album's rules would take photos from the album itself; name an album above it or beside it")


def snapshot(album_id: int) -> dict[str, Any]:
    """The whole album, for Undo of a delete: its row, stored photos and, for a folder-tree album, each photo's
    place in its folders and the folders made in it (CC-067; brought back by _undo, CC-083)."""
    snap = {"row": st.album(album_id), "members": st.member_snapshot(album_id)}
    places = {str(r[0]): r[1] for r in st.q("SELECT photo_id, folder FROM AlbumFolderPlaces WHERE album_id = ? "
                                            "ORDER BY photo_id", (album_id,))}
    folders = [r[0] for r in st.q("SELECT folder FROM AlbumFolders WHERE album_id = ? ORDER BY folder", (album_id,))]
    if places or folders:
        snap["folder_places"], snap["album_folders"] = places, folders
    return snap


# --- Placing albums among their siblings -------------------------------------------------------

def place(op: Op, album_id: int, parent_id: int | None, position: int | None, *, new: bool = False) -> None:
    """Put the album at position among its siblings (None: last) and number them all again."""
    sibs = [s["id"] for s in st.children(parent_id) if s["id"] != album_id]
    if position is not None and (not isinstance(position, int) or isinstance(position, bool)):
        raise invalid("position", "a place among the siblings, from 0")
    at = len(sibs) if position is None else max(0, min(position, len(sibs)))
    sibs.insert(at, album_id)
    for n, sid in enumerate(sibs):
        if new and sid == album_id:
            st.conn().execute("UPDATE Albums SET sort_order = ? WHERE id = ?", (n, sid))
        else:
            op.set_columns(sid, {"sort_order": n})


# --- Creating and changing albums --------------------------------------------------------------

def create(op: Op, spec: Any) -> int:
    if not isinstance(spec, dict):
        raise invalid("album", "an album is needed")
    membership = check_kind(spec.get("membership", "hand_picked"))
    name = st.clean_name(spec.get("name"))
    parent_id = spec.get("parent_id")
    write_tags = spec.get("write_tags")
    if membership == "hand_picked" and write_tags is False:
        raise invalid("write_tags", "hand-picked albums always write tags")
    tag_mode = spec.get("tag_mode", "album_path")
    tag_path = check_tag_path(tag_mode, spec.get("tag_path"))
    group_by = check_levels(spec.get("group_by"))
    if group_by and membership != "filter":
        raise invalid("group_by", "only smart albums group their photos")
    sort = check_sort(spec.get("sort"))
    rules, suggest = spec.get("rules"), spec.get("suggest_filter_id")
    if membership == "filter":
        if rules is None:
            raise invalid("rules", "a smart album needs its rules")
    elif rules is not None:
        raise invalid("rules", "only smart albums have rules; a hand-picked album holds the photos you put in")
    if suggest is not None and membership != "hand_picked":
        raise invalid("suggest_filter_id", "only hand-picked albums have a suggestion filter")
    parent = st.album(parent_id) if parent_id is not None else None
    rules_json = mem.check_rules(op.ctx, rules) if membership == "filter" else None
    if suggest is not None:
        mem.check_filter(suggest)
    check_parent_kind(parent, membership)
    name = st.check_name(name)
    export = st.q1("SELECT new_album_export_default FROM DatabaseMetadata WHERE id = 1")
    aid = int(st.conn().execute(
        "INSERT INTO Albums (album_name, created_timestamp, parent_id, membership, rules_json, group_by, "
        "write_tags, suggest_filter_id, sort_json, tag_mode, tag_path, is_protected, is_pinned, export_enabled, "
        "sort_order) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (name, utc_now(), parent_id, membership, rules_json, stored("group_by", group_by),
         int(membership == "hand_picked" or (membership == "filter" and bool(write_tags))), suggest,
         stored("sort_json", sort), tag_mode, tag_path, int(bool(spec.get("is_protected"))),
         int(bool(spec.get("is_pinned"))), int(bool(export and export[0])), 0)).lastrowid)
    op.start()
    place(op, aid, parent_id, spec.get("position"), new=True)
    op.change(aid, "album", None, snapshot(aid))
    op.history(aid, "create", new_name=name, new_parent=parent_id)
    op.dirty.add(aid)
    return aid


def _check_change(ctx: RequestContext, a: dict[str, Any], changes: Any) -> dict[str, Any]:
    """Every rule of update_album; returns the columns to set, in stored form."""
    if not isinstance(changes, dict) or set(changes) - set(SETTING_COLUMNS):
        raise invalid("changes", "unknown album setting")
    kind = a["membership"]
    if kind != "filter" and {"rules", "group_by"} & set(changes):
        raise invalid("rules", "only smart albums have rules and grouping")
    for key in BOOL_KEYS & set(changes):
        if not isinstance(changes[key], bool):
            raise invalid(key, "true or false")
    if "write_tags" in changes and kind != "filter" and changes["write_tags"] != (kind == "hand_picked"):
        raise invalid("write_tags", "hand-picked albums always write tags")
    for key, allowed in CHOICES.items():
        if key in changes and changes[key] not in allowed:
            raise invalid(key, "one of " + ", ".join(str(v) for v in allowed))
    if changes.get("suggest_filter_id") is not None and kind != "hand_picked":
        raise invalid("suggest_filter_id", "only hand-picked albums have a suggestion filter")
    cols: dict[str, Any] = {}
    if "name" in changes:
        cols["album_name"] = st.clean_name(changes["name"])
    if "group_by" in changes:
        cols["group_by"] = stored("group_by", check_levels(changes["group_by"]))
    if "sort" in changes:
        sort = check_sort(changes["sort"])
        if kind == "filter" and not sort:
            raise invalid("sort", "a smart album sorts by rule only: give one to three keys")
        cols["sort_json"] = stored("sort_json", sort)
    merged = {k: changes.get(k, a[c]) for k, c in SETTING_COLUMNS.items()}
    tag_path = check_tag_path(merged["tag_mode"], merged["tag_path"])
    if {"tag_mode", "tag_path"} & set(changes):
        cols.update(tag_mode=merged["tag_mode"], tag_path=tag_path)
    if merged["target_type"] in ("meural", "google_photos") and not merged["target_ref"]:
        raise invalid("target_ref", "choose the frame or the Google Photos album")
    if merged["copy_name_mode"] == "template" and not merged["copy_name_template"]:
        raise invalid("copy_name_template", "a copy-name template is needed")
    for key in ("write_tags", "export_enabled", "export_shape", "target_type", "target_ref", "copy_name_mode",
                "copy_name_template", "sync_deletions"):
        if key in changes:
            cols[SETTING_COLUMNS[key]] = stored(key, changes[key])
    if "rules" in changes:
        cols["rules_json"] = mem.check_rules(ctx, changes["rules"])
    if "suggest_filter_id" in changes:
        suggest = changes["suggest_filter_id"]
        cols["suggest_filter_id"] = None if suggest is None else mem.check_filter(suggest)
    if changes.get("export_root_id") is not None:
        if st.q1("SELECT 1 FROM StorageRoots WHERE id = ?", (changes["export_root_id"],)) is None:
            raise not_found("storage root", changes["export_root_id"])
    if "export_root_id" in changes:
        cols["storage_root_id"] = changes["export_root_id"]
    if set(changes) - EXPORT_KEYS:
        st.check_not_protected(a["id"])
    if "album_name" in cols:
        st.check_name(cols["album_name"], other_than=a["id"])
    if "rules_json" in cols and cols["rules_json"] != a["rules_json"] and mem.refers_to_itself(
            a["id"], json.loads(cols["rules_json"]), a["parent_id"]):
        raise self_reference()
    return cols


def update(op: Op, album_id: int, changes: Any) -> None:
    a = st.album(album_id)
    cols = _check_change(op.ctx, a, changes)
    op.start()
    done = op.set_columns(album_id, cols)
    if "album_name" in done:
        op.history(album_id, "rename", old_name=a["album_name"], new_name=cols["album_name"],
                   old_parent=a["parent_id"], new_parent=a["parent_id"])
    if {"album_name", "tag_mode", "tag_path"} & done:
        op.dirty |= {album_id, *st.descendants(album_id)}
    if {"rules_json", "group_by", "write_tags"} & done:
        op.dirty.add(album_id)
        op.reshaped.add(album_id)
    if "export_enabled" in done and a["membership"] == "hand_picked":
        _move_rows(album_id, bool(cols["export_enabled"]))


def _move_rows(album_id: int, exporting: bool) -> None:
    """Export on: members move to AlbumPhotos; off: back to AlbumMembers (rows of copies made stay for L1)."""
    c = st.conn()
    if exporting:
        for r in st.q("SELECT photo_id, position, added_timestamp FROM AlbumMembers WHERE album_id = ?", (album_id,)):
            h = st.current_hash(r["photo_id"])
            if h is None:               # still waiting for approval: no archive file to copy yet
                continue
            c.execute("INSERT OR IGNORE INTO AlbumPhotos (album_id, file_hash, added_timestamp, display_order, photo_id) "
                      "VALUES (?,?,?,?,?)", (album_id, h, r["added_timestamp"], r["position"] or 0, r["photo_id"]))
            c.execute("DELETE FROM AlbumMembers WHERE album_id = ? AND photo_id = ?", (album_id, r["photo_id"]))
        return
    for r in st.q("SELECT photo_id, display_order, added_timestamp FROM AlbumPhotos WHERE album_id = ? "
                  "AND photo_id IS NOT NULL", (album_id,)):
        c.execute("INSERT OR IGNORE INTO AlbumMembers (album_id, photo_id, position, added_timestamp) VALUES (?,?,?,?)",
                  (album_id, r["photo_id"], r["display_order"], r["added_timestamp"]))
    c.execute("DELETE FROM AlbumPhotos WHERE album_id = ? AND relative_album_path IS NULL", (album_id,))


def check_move(album_id: int, parent_id: int | None) -> tuple[dict[str, Any], bool]:
    """The rules of a move; returns the album and whether the parent really changes."""
    a = st.album(album_id)
    parent = st.album(parent_id) if parent_id is not None else None
    if parent_id is not None and (parent_id == album_id or parent_id in st.descendants(album_id)):
        raise st.conflict("an album cannot go inside itself or its own branch")
    if parent_id == a["parent_id"]:
        return a, False
    st.check_not_protected(album_id)
    if parent_id is not None and st.protected(parent_id):
        raise st.conflict("the new parent is protected; switch Protect off first", album_id=parent_id)
    check_parent_kind(parent, a["membership"])
    # Every smart album the move could close a loop for: those in the branch, and those naming an
    # album in the branch or on its new way up.
    branch = {album_id, *st.descendants(album_id)}
    touched = branch | (set() if parent_id is None else {parent_id, *st.ancestors(parent_id)})
    for smart in mem.filter_albums():
        aid, rules = smart["id"], st.rules(smart)
        named = {x for r in mem.in_album_rules(rules) for x in r.get("album_ids") or []} if rules else set()
        if (aid in branch or named & touched) and mem.refers_to_itself(
                aid, rules, parent_id if aid == album_id else smart["parent_id"], (album_id, parent_id)):
            raise self_reference()
    return a, True


def move(op: Op, album_id: int, parent_id: int | None, position: int | None) -> None:
    a, moves = check_move(album_id, parent_id)
    op.start()
    if not moves:
        place(op, album_id, parent_id, position)
        return
    branch = {album_id, *st.descendants(album_id)}
    op.dirty |= mem.dependents(op.ctx, branch) - branch      # filter albums that saw the branch where it was
    op.set_columns(album_id, {"parent_id": parent_id})
    place(op, album_id, parent_id, position)
    for n, s in enumerate(st.children(a["parent_id"])):
        op.set_columns(s["id"], {"sort_order": n})
    op.history(album_id, "move", old_name=a["album_name"], new_name=a["album_name"], old_parent=a["parent_id"],
               new_parent=parent_id)
    op.dirty |= branch
    op.reshaped |= branch


def check_convert(ctx: RequestContext, a: dict[str, Any], membership: Any, rules: Any) -> str | None | bool:
    """The rules of a conversion: the stored rules to set (None for hand-picked), or False when there is
    nothing to change."""
    check_kind(membership)
    if membership == "filter":
        if rules is None:
            raise invalid("rules", "a smart album needs its rules")
        rules_json = mem.check_rules(ctx, rules)
    elif rules is not None:
        raise invalid("rules", "only smart albums have rules; a hand-picked album holds the photos you put in")
    else:
        rules_json = None
    st.check_not_protected(a["id"])
    if a["membership"] == membership and (membership != "filter" or a["rules_json"] == rules_json):
        return False
    check_parent_kind(st.row(a["parent_id"]) if a["parent_id"] is not None else None, membership)
    if membership == "filter":
        if any(c["membership"] != "filter" for c in st.children(a["id"])):
            raise st.conflict("the album holds hand-picked albums, which cannot sit inside a smart album")
        if mem.refers_to_itself(a["id"], rules, a["parent_id"]):
            raise self_reference()
    return rules_json


def convert(op: Op, album_id: int, membership: str, rules: Any) -> None:
    a = st.album(album_id)
    rules_json = check_convert(op.ctx, a, membership, rules)
    if rules_json is False:
        return
    op.start()
    if membership == "hand_picked" and a["membership"] == "filter":
        add_rows(op, album_id, mem.members(op.ctx, a), exporting=bool(a["export_enabled"]))
    if a["membership"] == "hand_picked":
        remove_rows(op, album_id, st.stored_members(album_id), keep_copies=True)
    if membership == "filter":         # the rules go in first: a smart album always has them
        op.set_columns(album_id, {"rules_json": rules_json})
    op.set_columns(album_id, {
        "membership": membership, "rules_json": rules_json,
        "write_tags": int(membership == "hand_picked"),
        "group_by": a["group_by"] if membership == "filter" else None,
        "suggest_filter_id": a["suggest_filter_id"] if membership == "hand_picked" else None})
    op.history(album_id, "convert", old_name=a["album_name"], new_name=a["album_name"])
    op.dirty.add(album_id)
    op.reshaped.add(album_id)


def protect(op: Op, album_id: int, on: bool) -> None:
    a = st.album(album_id)
    op.start()
    if op.set_columns(album_id, {"is_protected": int(bool(on))}):
        op.history(album_id, "protect" if on else "unprotect", old_name=a["album_name"], new_name=a["album_name"])


def pin(op: Op, album_id: int, on: bool) -> None:
    st.album(album_id)
    op.set_columns(album_id, {"is_pinned": int(bool(on))})


def set_cover(op: Op, album_id: int, photo_id: Any) -> None:
    """The cover chosen (CC-062): a photo in the album or an album inside it, or None for its first photo."""
    a = st.album(album_id)
    if photo_id is not None:
        if not isinstance(photo_id, int) or isinstance(photo_id, bool):
            raise invalid("photo_id", "a photo ID, or nothing for the album's first photo")
        if photo_id not in mem.members(op.ctx, a) and photo_id not in mem.members_below(op.ctx, album_id):
            raise invalid("photo_id", "that photo is not in this album")
    op.set_columns(album_id, {"cover_photo_id": photo_id})


def get_cover(ctx: RequestContext, album_id: int) -> PhotoSummary | None:
    """The chosen cover while it is still in the album (or an album inside it), else the first photo."""
    a = st.album(album_id)
    own = mem.members(ctx, a)
    chosen = a.get("cover_photo_id")
    if chosen is not None and (chosen in own or chosen in mem.members_below(ctx, album_id)):
        return st.summaries([chosen])[0]
    from core.albums import _read
    below = not own and bool(st.descendants(album_id))
    first = _read.photos(ctx, album_id, below, None, None, 1)["items"]
    return first[0] if first else None


def share(op: Op, album_id: int, person_ids: Any) -> None:
    """Who can see it (CC-019): stored only; the operator is never listed."""
    st.album(album_id)
    if not isinstance(person_ids, list) or any(not isinstance(p, int) or isinstance(p, bool) for p in person_ids):
        raise invalid("person_ids", "a list of people")
    ids = [p for p in dict.fromkeys(person_ids) if p != OPERATOR]
    if len(ids) > MAX_SHARED_WITH:
        raise invalid("person_ids", f"at most {MAX_SHARED_WITH} people")
    if ids:
        known = {r[0] for r in st.q(f"SELECT person_id FROM People WHERE person_id IN ({st.marks(len(ids))})", ids)}
        for p in ids:
            if p not in known:
                raise not_found("person", p)
    op.set_columns(album_id, {"shared_with": stored("shared_with", ids)})


def check_delete(album_id: int) -> list[int]:
    st.album(album_id)
    branch = [album_id, *st.descendants(album_id)]
    for aid in branch:
        if st.protected(aid):
            raise st.conflict("a protected album would be deleted; switch Protect off first", album_id=aid)
    return branch


def drop(op: Op, album_id: int, undoes: int | None = None) -> set[int]:
    """Delete one album row (its children are already gone): tags removed, kept whole for Undo."""
    losing = tags.remove_all(op.ctx, album_id)
    op.change(album_id, "album", snapshot(album_id), None, undoes)
    c = st.conn()
    c.execute("UPDATE AlbumCandidates SET album_id = NULL WHERE album_id = ?", (album_id,))
    c.execute("DELETE FROM AlbumMembers WHERE album_id = ?", (album_id,))
    c.execute("DELETE FROM AlbumPhotos WHERE album_id = ?", (album_id,))
    c.execute("DELETE FROM Albums WHERE id = ?", (album_id,))
    return losing


def delete(op: Op, album_id: int) -> tuple[int, int]:
    branch = check_delete(album_id)
    a = st.album(album_id)
    op.start()
    deps = mem.dependents(op.ctx, set(branch)) - set(branch)
    losing: set[int] = set()
    for aid in reversed(branch):
        losing |= drop(op, aid)
    op.history(album_id, "delete", old_name=a["album_name"], old_parent=a["parent_id"])
    op.write |= losing
    op.dirty |= deps
    return len(branch), len(losing)


def check_merge(ctx: RequestContext, album_id: int, into_id: int) -> tuple[dict[str, Any], dict[str, Any], list[int]]:
    a, b = st.album(album_id), st.album(into_id)
    if album_id == into_id:
        raise invalid("into_album_id", "an album cannot be merged into itself")
    if a["membership"] != "hand_picked" or b["membership"] != "hand_picked":
        raise st.conflict("Merge into is for hand-picked albums only")
    st.check_not_protected(album_id)
    if into_id in st.descendants(album_id):
        raise st.conflict("the target is inside the album being merged")
    have = set(st.stored_members(into_id))
    return a, b, [p for p in st.stored_members(album_id) if p not in have]


def merge(op: Op, album_id: int, into_id: int) -> int:
    a, b, new = check_merge(op.ctx, album_id, into_id)
    op.start()
    deps = mem.dependents(op.ctx, {album_id}) - {album_id}
    add_rows(op, into_id, new, exporting=bool(b["export_enabled"]))
    for c in st.children(album_id):
        op.set_columns(c["id"], {"parent_id": into_id})
        place(op, c["id"], into_id, None)
        op.dirty |= {c["id"], *st.descendants(c["id"])}
    op.write |= drop(op, album_id)
    op.history(album_id, "merge", old_name=a["album_name"], new_name=b["album_name"], old_parent=a["parent_id"],
               new_parent=into_id)
    op.photos_changed(into_id, new)
    op.dirty |= deps
    return len(new)


# --- Photos in hand-picked albums --------------------------------------------------------------

def hand_picked(album_id: int) -> dict[str, Any]:
    a = st.album(album_id)
    if a["membership"] != "hand_picked":
        raise st.conflict("photos are added and removed only in hand-picked albums; a smart album's rules decide its photos")
    return a


def add_rows(op: Op, album_id: int, photo_ids: list[int], *, exporting: bool) -> None:
    if not photo_ids:
        return
    c = st.conn()
    now = utc_now()
    last = st.q1("SELECT MAX(p) FROM (SELECT MAX(position) AS p FROM AlbumMembers WHERE album_id = ? "
                 "UNION ALL SELECT MAX(display_order) FROM AlbumPhotos WHERE album_id = ?)", (album_id, album_id))[0]
    pos = int(last or 0)
    for pid in photo_ids:
        pos += 1
        h = st.current_hash(pid) if exporting else None
        if h is not None:
            c.execute("INSERT OR IGNORE INTO AlbumPhotos (album_id, file_hash, added_timestamp, display_order, photo_id) "
                      "VALUES (?,?,?,?,?)", (album_id, h, now, pos, pid))
        else:
            c.execute("INSERT OR IGNORE INTO AlbumMembers (album_id, photo_id, position, added_timestamp) "
                      "VALUES (?,?,?,?)", (album_id, pid, pos, now))
    op.change(album_id, "photos", None, list(photo_ids))


def remove_rows(op: Op, album_id: int, photo_ids: list[int], *, keep_copies: bool = False,
                undoes: int | None = None) -> None:
    if not photo_ids:
        return
    ids = set(photo_ids)
    gone = [m for m in st.member_snapshot(album_id) if m["photo_id"] in ids
            and not (keep_copies and m["table"] == "AlbumPhotos" and m.get("relative_album_path"))]
    c = st.conn()
    for m in gone:
        c.execute(f"DELETE FROM {m['table']} WHERE album_id = ? AND photo_id = ?", (album_id, m["photo_id"]))
    op.change(album_id, "photos", gone, None, undoes)


def add(op: Op, album_id: int, photo_ids: Any) -> BatchResult:
    a = hand_picked(album_id)
    ids = st.check_ids(photo_ids)
    known = st.known_photos(ids)
    failed = [Failure(id=i, code=str(ErrorCode.NOT_FOUND), reason="photo not found") for i in ids if i not in known]
    have = set(st.stored_members(album_id))
    new = [i for i in ids if i in known and i not in have]
    add_rows(op, album_id, new, exporting=bool(a["export_enabled"]))
    st.conn().execute("UPDATE Albums SET updated_timestamp = ? WHERE id = ?", (recent_stamp(), album_id))
    op.photos_changed(album_id, new)
    return {"changed": len(new), "failed": failed}


def touch_recent(op: Op, album_id: int) -> None:
    """The album goes to the top of the recent albums (photos were added to it)."""
    st.conn().execute("UPDATE Albums SET updated_timestamp = ? WHERE id = ?", (recent_stamp(), album_id))


def remove(op: Op, album_id: int, photo_ids: Any) -> BatchResult:
    hand_picked(album_id)
    st.check_not_protected(album_id)
    ids = st.check_ids(photo_ids)
    known = st.known_photos(ids, vault_too=True)
    failed = [Failure(id=i, code=str(ErrorCode.NOT_FOUND), reason="photo not found") for i in ids if i not in known]
    have = set(st.stored_members(album_id))
    gone = [i for i in ids if i in have]
    remove_rows(op, album_id, gone)
    op.photos_changed(album_id, gone)
    return {"changed": len(gone), "failed": failed}


def order(op: Op, album_id: int, photo_ids: Any) -> BatchResult:
    hand_picked(album_id)
    st.check_not_protected(album_id)
    ids = st.check_ids(photo_ids)
    members = st.stored_members(album_id)
    inside = set(members)
    failed = [Failure(id=i, code=str(ErrorCode.NOT_FOUND), reason="the photo is not in the album")
              for i in ids if i not in inside]
    first = [i for i in ids if i in inside]
    new = first + [p for p in members if p not in set(first)]
    changed = sum(1 for old, now in zip(members, new) if old != now)
    c = st.conn()
    for n, pid in enumerate(new, 1):
        c.execute("UPDATE AlbumMembers SET position = ? WHERE album_id = ? AND photo_id = ?", (n, album_id, pid))
        c.execute("UPDATE AlbumPhotos SET display_order = ? WHERE album_id = ? AND photo_id = ?", (n, album_id, pid))
    if changed:
        op.change(album_id, "order", members, new)
    op.set_columns(album_id, {"sort_json": None})
    return {"changed": changed, "failed": failed}

