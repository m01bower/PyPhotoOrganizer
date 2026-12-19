"""Albums made from something else: a filter, a generated sub-album, groups, a tag, an imported folder tree.

What: each creates the album or albums through the same create rules as New
album, in one transaction; a smart album gets its own copy of its rules (CC-018).
Why: Save as album, Make a separate album from this, Create albums for
selected groups, Make album from this tag, and the folder-tree album an
import makes (Spec 3, Creating albums; Filter albums; Albums and tags; D-44).
Outcome: the album IDs made or found again.
"""
from __future__ import annotations

import calendar
import copy
import re
from typing import Any

import core.filters.service as filters
from core.albums import _members as mem
from core.albums import _ops as ops
from core.albums import _store as st
from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.filters.service import Filter
from core.shared import runtime
from core.shared.features import require_feature


def _filter_of(*rules: dict[str, Any], include_in_review: bool = False) -> Filter:
    return {"version": filters.FILTER_VERSION, "include_in_review": include_in_review,
            "root": {"type": "group", "negate": False,
                     "items": [{"join": "and", "node": r} for r in rules]}}  # type: ignore[typeddict-item]


def _add_all(op: ops.Op, album_id: int, ids: list[int]) -> int:
    changed = 0
    for start in range(0, len(ids), st.MAX_IDS):
        changed += ops.add(op, album_id, ids[start:start + st.MAX_IDS])["changed"]
    return changed


# --- Save as album and generated sub-albums ----------------------------------------------------

def from_filter(ctx: RequestContext, name: Any, f: Filter, parent_id: int | None, group_by: Any) -> int:
    clean = st.clean_name(name)
    levels = ops.check_levels(group_by)
    if parent_id is not None:
        st.album(parent_id)
    st.check_name(clean)
    return ops.run(ctx, lambda op: ops.create(op, {"name": clean, "parent_id": parent_id, "membership": "filter",
                                                   "rules": f, "group_by": levels}))


def _group_rule(level: str, key: str) -> dict[str, Any]:
    """The filter rule that limits photos to one group of a level (the group's key)."""
    r: dict[str, Any] = {"type": "rule"}
    if level == "year" or (level in ("month", "day", "time_cluster") and len(key) == 4):
        r.update(kind="years", years=[int(key)])
    elif level in ("month", "day", "time_cluster"):
        last = calendar.monthrange(int(key[:4]), int(key[5:7]))[1]
        day = len(key) >= 10
        r.update(kind="date_window", ranges=[{"start": key[:10] if day else f"{key[:7]}-01",
                                              "end": key[:10] if day else f"{key[:7]}-{last:02d}"}])
    elif level in ("country", "region", "city"):
        r.update(kind="gps_area", area={"shape": "place", "place_level": level, "place_name": key})
    elif level == "tag":
        r.update(kind="tag", tag_paths=[key], include_below=False)
    elif level == "rating":
        r.update(kind="rating", number_ranges=[{"min": int(key), "max": int(key)}])
    elif level == "colour_label":
        r.update(kind="colour_label", labels=[key])
    elif level == "date_level":
        r.update(kind="date_level", levels=[int(key)])
    elif level == "issue":
        r.update(kind="issue", issues=[key])
    elif level == "review_status":
        r.update(kind="review_status", statuses=[key])
    elif level == "original_folder":
        r.update(kind="original_folder", folder=key)
    elif level == "camera":
        r.update(kind="camera", cameras=[key])
    elif level == "import_session":
        r.update(kind="import_session", session_ids=[key])
    elif level == "album":
        r.update(kind="in_album", album_ids=[int(key)])
    elif level == "holiday":
        hid, year = key.split("-")
        r.update(kind="holidays", holiday_ids=[int(hid)], years=[int(year)])
    else:
        raise invalid("keys", f"a {level} group cannot be its own album")
    return r


def from_generated(ctx: RequestContext, album_id: int, keys: Any, name: Any) -> int:
    a = st.album(album_id)
    levels = st.group_by(a)
    if a["membership"] != "filter" or not levels:
        raise st.conflict("only a grouped smart album has generated sub-albums")
    if not isinstance(keys, list) or not keys or len(keys) > len(levels) or any(not isinstance(k, str) for k in keys):
        raise invalid("keys", "one key per grouping level, at most")
    group = next((g for g in mem.all_groups(ctx, mem.in_album_filter(album_id), levels) if g["keys"] == keys), None)
    if group is None:
        raise not_found("generated sub-album", "/".join(keys))
    if "none" in keys:
        raise invalid("keys", "the group of photos with nothing to group by cannot be its own album")
    base: Filter = mem.own_filter(ctx, a)     # no rules yet: All photos (D-47)
    new: Filter = copy.deepcopy(base)
    new["root"] = _filter_of(base["root"], *[_group_rule(levels[i], k) for i, k in enumerate(keys)])["root"]  # type: ignore[arg-type]
    label = name.strip() if isinstance(name, str) and name.strip() else f"{a['album_name']}, {group['label']}"
    label = st.check_name(label)

    return ops.run(ctx, lambda op: ops.create(op, {"name": label, "parent_id": a["parent_id"], "membership": "filter",
                                                   "rules": new, "group_by": levels[len(keys):]}))


# --- Create albums for selected groups ---------------------------------------------------------

def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def from_groups(ctx: RequestContext, f: Filter | None, group_by: Any, groups: Any, parent_id: int | None) -> dict[str, Any]:
    if not isinstance(groups, list) or not groups or any(not isinstance(g, list) or not g for g in groups):
        raise invalid("groups", "choose at least one group")
    parent = st.album(parent_id) if parent_id is not None else None
    ops.check_parent_kind(parent, "hand_picked")
    labels = {tuple(g["keys"]): g["label"] for g in mem.all_groups(ctx, f, group_by)}
    for keys in groups:
        if tuple(keys) not in labels:
            raise not_found("group", "/".join(map(str, keys)))
    made: dict[str, Any] = {"created": [], "updated": [], "photos_added": 0}

    def make(op: ops.Op) -> None:
        for keys in groups:
            label = labels[tuple(keys)]
            key = slug(label)
            existing = next((c for c in st.children(parent_id) if c["holiday_key"] == key), None)
            if existing is None:
                target = ops.create(op, {"name": label, "parent_id": parent_id})
                op.set_columns(target, {"holiday_key": key})
                made["created"].append(target)
            else:
                target = existing["id"]
                if existing["membership"] != "hand_picked":
                    raise st.conflict(f"the album {existing['album_name']} is not hand-picked", album_id=target)
                made["updated"].append(target)
            made["photos_added"] += _add_all(op, target, mem.group_photo_ids(ctx, f, group_by, keys))
    ops.run(ctx, make)
    return made


# --- Make album from this tag ------------------------------------------------------------------

def tag_branch(tag_path: Any) -> list[str]:
    """The tag and every tag below it that a photo has, parents before children."""
    require_feature(runtime.db(), "tags")
    if not isinstance(tag_path, str) or not tag_path.strip("| "):
        raise not_found("tag", tag_path)
    like = tag_path.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "|%"
    found: set[str] = set()
    for (p,) in st.q("SELECT DISTINCT tag_path FROM PhotoTags WHERE removed_timestamp IS NULL "
                     "AND (tag_path = ? OR tag_path LIKE ? ESCAPE '\\')", (tag_path, like)):
        parts = p.split("|")
        for n in range(len(tag_path.split("|")), len(parts) + 1):
            found.add("|".join(parts[:n]))
    if tag_path not in found:
        raise not_found("tag", tag_path)
    return sorted(found, key=lambda p: (p.count("|"), p.lower()))


def preview_from_tag(tag_path: Any, mirror_branch: bool) -> dict[str, Any]:
    branch = tag_branch(tag_path) if mirror_branch else tag_branch(tag_path)[:1]
    return {"albums_to_create": len(branch), "names": [p.replace("|", " > ") for p in branch[:50]]}


def _tagged_photos(path: str, below: bool) -> list[int]:
    like = path.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "|%"
    rows = st.q("SELECT DISTINCT t.photo_id FROM PhotoTags t WHERE t.removed_timestamp IS NULL "
                "AND (t.tag_path = ? OR (? AND t.tag_path LIKE ? ESCAPE '\\')) "
                f"AND t.photo_id NOT IN ({st.IN_VAULT}) ORDER BY t.photo_id", (path, int(below), like))
    return [r[0] for r in rows]


def from_tag(ctx: RequestContext, tag_path: Any, membership: Any, parent_id: int | None,
             mirror_branch: bool) -> dict[str, Any]:
    if membership not in ("hand_picked", "filter"):
        raise invalid("membership", "hand_picked or filter")
    branch = tag_branch(tag_path) if mirror_branch else [tag_path]
    parent = st.album(parent_id) if parent_id is not None else None
    ops.check_parent_kind(parent, membership)
    made: dict[str, Any] = {"created": [], "updated": [], "photos_added": 0}
    depth0 = len(tag_path.split("|"))

    def make(op: ops.Op) -> None:
        ids_for: dict[str, int | None] = {}
        for path in branch:
            parts = path.split("|")
            under = parent_id if len(parts) == depth0 else ids_for["|".join(parts[:-1])]
            name = st.clean_name(parts[-1])
            same = st.q1("SELECT * FROM Albums WHERE casefold(album_name) = casefold(?)", (name,))
            if same is not None and same["parent_id"] != under:
                raise st.conflict(f"another album is already named {name}", album_id=same["id"])
            if same is not None:
                target = same["id"]
                made["updated"].append(target)
            else:
                rule = {"type": "rule", "kind": "tag", "tag_paths": [path], "include_below": not mirror_branch}
                if membership == "filter":
                    target = ops.create(op, {"name": name, "parent_id": under, "membership": "filter",
                                             "rules": _filter_of(rule)})
                else:
                    target = ops.create(op, {"name": name, "parent_id": under})
                made["created"].append(target)
            if st.album(target)["membership"] == "hand_picked":
                made["photos_added"] += _add_all(op, target, _tagged_photos(path, not mirror_branch))
            ids_for[path] = target
    ops.run(ctx, make)
    return made


# --- The folder-tree album of an import --------------------------------------------------------

def _folder_rules_of(a: dict[str, Any]) -> list[str]:
    """Every "original folder under" folder an album's rules name, at any depth (CC-064)."""
    out: list[str] = []

    def walk(node: dict[str, Any]) -> None:
        if node.get("type") == "group":
            for item in node.get("items", []):
                walk(item["node"])
        elif node.get("kind") == "original_folder" and node.get("folder"):
            out.append(node["folder"])
    walk((st.rules(a) or {"root": {"type": "group", "items": []}})["root"])
    return out


def folder_tree(ctx: RequestContext, session_id: Any, original_folder: Any, name: Any, add_to: Any = None) -> int:
    if st.q1("SELECT 1 FROM ImportSession WHERE session_id = ?", (session_id,)) is None:
        raise not_found("import session", session_id)
    folder = original_folder.replace("\\", "/").rstrip("/") if isinstance(original_folder, str) else ""
    if not folder:
        raise invalid("original_folder", "the imported top folder is needed")
    like = folder.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"
    if st.q1("SELECT 1 FROM PhotoFolders WHERE import_session_id = ? AND (casefold(folder_path) = casefold(?) "
             "OR casefold(folder_path) LIKE casefold(?) ESCAPE '\\')", (session_id, folder, like)) is None:
        raise not_found("original folder", folder)
    for r in st.q("SELECT * FROM Albums WHERE membership = 'filter' AND is_folder_tree = 1 ORDER BY id"):
        if any(f.lower() == folder.lower() for f in _folder_rules_of(dict(r))):
            # the same tree again: the album it made before (by its folder); its new photos get their tags,
            # and the photos moved to other folders of the album keep their places (CC-067)
            ops.run(ctx, lambda op: op.dirty.add(r["id"]))
            return r["id"]
    rule = {"type": "rule", "kind": "original_folder", "folder": folder}
    if add_to is not None:                 # the operator chose to add these photos to an album of that name
        a = st.album(add_to)
        if a["membership"] == "filter":
            if any(f.lower() == folder.lower() for f in _folder_rules_of(a)):
                return a["id"]
            old = st.rules(a) or _filter_of()
            both = {**old, "root": {"type": "group", "negate": False, "items": [
                {"join": "and", "node": old["root"]}, {"join": "or", "node": rule}]}}

            def widen(op: ops.Op) -> int:
                ops.update(op, a["id"], {"rules": both})
                return int(a["id"])
            return ops.run(ctx, widen)
        ids = [r[0] for r in st.q("SELECT DISTINCT photo_id FROM PhotoFolders WHERE import_session_id = ? AND "
                                  "(casefold(folder_path) = casefold(?) OR casefold(folder_path) LIKE casefold(?) ESCAPE '\\')",
                                  (session_id, folder, like))]

        def add(op: ops.Op) -> int:
            _add_all(op, a["id"], ids)
            return int(a["id"])
        return ops.run(ctx, add)
    album_name = st.check_name(name if isinstance(name, str) and name.strip() else folder.split("/")[-1])
    f = _filter_of(rule, include_in_review=True)

    def make(op: ops.Op) -> int:
        aid = ops.create(op, {"name": album_name, "membership": "filter", "rules": f, "group_by": ["folder"],
                              "write_tags": True, "tag_mode": "custom", "tag_path": album_name})
        op.set_columns(aid, {"is_folder_tree": 1})
        return aid
    return ops.run(ctx, make)
