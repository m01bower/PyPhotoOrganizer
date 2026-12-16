"""Albums made from something else: a filter, a generated sub-album, groups, a tag, an imported folder tree.

What: each saves what it needs (a saved filter through C8) and creates the
album or albums through the same create rules as + Album, in one transaction.
Why: Save as album, Make a separate album from this, Create albums for
selected groups, Make album from this tag, and the folder-tree album an
import makes (Spec 3, Creating albums; Filter albums; Albums and tags).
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


def free_filter_name(name: str) -> str:
    """The name, or "<name> (2)" and so on when a saved filter already has it (case ignored)."""
    taken = {r[0].lower() for r in st.q("SELECT name FROM SavedQueries")}
    out, n = name, 2
    while out.lower() in taken:
        out, n = f"{name} ({n})", n + 1
    return out


def _add_all(op: ops.Op, album_id: int, ids: list[int]) -> int:
    changed = 0
    for start in range(0, len(ids), st.MAX_IDS):
        changed += ops.add(op, album_id, ids[start:start + st.MAX_IDS])["changed"]
    return changed


# --- Save as album and generated sub-albums ----------------------------------------------------

def from_filter(ctx: RequestContext, name: Any, f: Filter, parent_id: int | None, scope: Any,
                group_by: Any) -> int:
    if scope is None:
        raise invalid("scope", ops.CHOOSE_SCOPE)
    clean = st.clean_name(name)
    levels = ops.check_levels(group_by)
    if parent_id is not None:
        st.album(parent_id)
    mem.check_scope(scope, parent_id)
    st.check_name(clean)

    def make(op: ops.Op) -> int:
        saved = filters.create_saved_filter(ctx, clean, f)
        return ops.create(op, {"name": clean, "parent_id": parent_id, "membership": "filter",
                               "filter_id": saved["filter_id"], "scope": scope, "group_by": levels})
    return ops.run(ctx, make)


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
        raise st.conflict("only a grouped filter album has generated sub-albums")
    if not isinstance(keys, list) or not keys or len(keys) > len(levels) or any(not isinstance(k, str) for k in keys):
        raise invalid("keys", "one key per grouping level, at most")
    group = next((g for g in mem.all_groups(ctx, mem.in_album_filter(album_id), levels) if g["keys"] == keys), None)
    if group is None:
        raise not_found("generated sub-album", "/".join(keys))
    if "none" in keys:
        raise invalid("keys", "the group of photos with nothing to group by cannot be its own album")
    base = mem.saved_filter(ctx, a["filter_id"])
    new: Filter = copy.deepcopy(base)
    new["root"] = _filter_of(base["root"], *[_group_rule(levels[i], k) for i, k in enumerate(keys)])["root"]  # type: ignore[arg-type]
    label = name.strip() if isinstance(name, str) and name.strip() else f"{a['album_name']}, {group['label']}"
    label = st.check_name(label)

    def make(op: ops.Op) -> int:
        saved = filters.create_saved_filter(ctx, free_filter_name(label), new)
        return ops.create(op, {"name": label, "parent_id": a["parent_id"], "membership": "filter",
                               "filter_id": saved["filter_id"], "scope": a["scope"],
                               "group_by": levels[len(keys):]})
    return ops.run(ctx, make)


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
            same = st.q1("SELECT * FROM Albums WHERE album_name = ? COLLATE NOCASE", (name,))
            if same is not None and same["parent_id"] != under:
                raise st.conflict(f"another album is already named {name}", album_id=same["id"])
            if same is not None:
                target = same["id"]
                made["updated"].append(target)
            else:
                rule = {"type": "rule", "kind": "tag", "tag_paths": [path], "include_below": not mirror_branch}
                if membership == "filter":
                    saved = filters.create_saved_filter(
                        ctx, free_filter_name(f"Tagged {path.replace('|', ' > ')}"), _filter_of(rule))
                    target = ops.create(op, {"name": name, "parent_id": under, "membership": "filter",
                                             "filter_id": saved["filter_id"], "scope": "archive"})
                else:
                    target = ops.create(op, {"name": name, "parent_id": under})
                made["created"].append(target)
            if st.album(target)["membership"] == "hand_picked":
                made["photos_added"] += _add_all(op, target, _tagged_photos(path, not mirror_branch))
            ids_for[path] = target
    ops.run(ctx, make)
    return made


# --- The folder-tree album of an import --------------------------------------------------------

def _folder_rule_of(ctx: RequestContext, a: dict[str, Any]) -> str | None:
    rules = [n for item in mem.saved_filter(ctx, a["filter_id"])["root"]["items"]
             if (n := item["node"]).get("kind") == "original_folder"]
    return rules[0].get("folder") if rules else None


def folder_tree(ctx: RequestContext, session_id: Any, original_folder: Any, name: Any) -> int:
    if st.q1("SELECT 1 FROM ImportSession WHERE session_id = ?", (session_id,)) is None:
        raise not_found("import session", session_id)
    folder = original_folder.replace("\\", "/").rstrip("/") if isinstance(original_folder, str) else ""
    if not folder:
        raise invalid("original_folder", "the imported top folder is needed")
    for r in st.q("SELECT * FROM Albums WHERE is_folder_tree = 1 AND membership = 'filter' ORDER BY id"):
        if (_folder_rule_of(ctx, dict(r)) or "").lower() == folder.lower():
            return r["id"]
    like = folder.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"
    if st.q1("SELECT 1 FROM PhotoFolders WHERE import_session_id = ? AND (folder_path = ? COLLATE NOCASE "
             "OR folder_path LIKE ? ESCAPE '\\')", (session_id, folder, like)) is None:
        raise not_found("original folder", folder)
    album_name = st.check_name(name if isinstance(name, str) and name.strip() else folder.split("/")[-1])
    f = _filter_of({"type": "rule", "kind": "original_folder", "folder": folder}, include_in_review=True)

    def make(op: ops.Op) -> int:
        saved = filters.create_saved_filter(ctx, free_filter_name(f"Original folder under {folder}"), f)
        aid = ops.create(op, {"name": album_name, "membership": "filter", "filter_id": saved["filter_id"],
                              "scope": "archive", "group_by": ["original_folder"], "write_tags": True})
        op.set_columns(aid, {"is_folder_tree": 1})
        return aid
    return ops.run(ctx, make)
