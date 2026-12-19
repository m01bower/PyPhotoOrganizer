"""Add to album for every kind of album (CC-069).

What: how photos are put into each album, and putting them there:
- a hand-picked album holds them (AlbumMembers, as before);
- a folder-tree album holds them in one of its folders (AlbumFolderPlaces, _folders.move): they get the
  album and the folder's path tags, like a photo that came from that folder; the original folder never
  changes;
- any other smart album is filled by its rules: when its rules can be met by tags alone (a tag rule, or
  tags joined with "and", or one branch of an "or" made of tags), the photos get those tags; otherwise it
  cannot take photos, and the reason says so in plain words.
Why: the operator adds photos to whatever album they see, as in a file manager (Spec 3, Viewer and albums).
Outcome: targets() for the Add to album picker; add_by_tags() for add_to_album on a tag-driven album.
"""
from __future__ import annotations

from typing import Any

from core.albums import _members as mem
from core.albums import _store as st
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode
from core.contracts.shapes import Failure
from core.shared import runtime
from core.shared.features import is_on

RULES_WORDS = ("Photos join it by its rules (such as dates, places or folders), not by being added: "
               "change its rules on the Albums tab instead.")
EVERY_PHOTO = "It holds every photo already."
TAGS_OFF = "Photos join it by their tags, and tags are switched off in Settings › Features."
PROTECTED = "It is protected: switch Protect off on the Albums tab first."


def tag_recipe(node: dict[str, Any]) -> list[str] | None:
    """The tags that make any photo match this part of a smart album's rules, or None when tags alone
    cannot. AND binds tighter than OR (C8): a group is runs joined by "or", each run all "and"."""
    if node.get("type") == "group":
        if node.get("negate"):
            return None
        runs: list[list[dict[str, Any]]] = []
        for i, item in enumerate(node.get("items", [])):
            if i == 0 or item.get("join") == "or":
                runs.append([])
            runs[-1].append(item["node"])
        if not runs:
            return []
        for run in runs:
            parts = [tag_recipe(n) for n in run]
            if all(p is not None for p in parts):
                return list(dict.fromkeys(t for p in parts for t in p))  # type: ignore[union-attr]
        return None
    if node.get("kind") == "tag" and not node.get("negate") and node.get("tag_paths"):
        path = str(node["tag_paths"][0])
        return None if path.split("|")[0].strip() == "Albums" else [path]
    return None


def how(a: dict[str, Any]) -> tuple[str, list[str], str | None]:
    """(add_by, tags, reason) for one album: photos, folder, tags or none."""
    if a["membership"] == "hand_picked":
        return "photos", [], None
    if a["is_folder_tree"]:
        return ("none", [], PROTECTED) if st.protected(a["id"]) else ("folder", [], None)
    rules = st.rules(a)
    if not mem.has_rules(rules):
        return "none", [], EVERY_PHOTO
    tags = tag_recipe(rules["root"])  # type: ignore[index]
    if tags is None:
        return "none", [], RULES_WORDS
    if not tags:
        return "none", [], EVERY_PHOTO
    if not is_on(runtime.db(), "tags"):
        return "none", tags, TAGS_OFF
    return "tags", tags, None


def targets(ctx: RequestContext) -> list[dict[str, Any]]:
    """Every album, in the tree's order (each album's albums after it), with how photos go in."""
    out: list[dict[str, Any]] = []

    def walk(parent: int | None, path: list[str]) -> None:
        for a in st.children(parent):
            here = [*path, a["album_name"]]
            add_by, tags, reason = how(a)
            out.append({"album_id": a["id"], "name": a["album_name"], "parent_id": a["parent_id"], "path": here,
                        "depth": len(path), "membership": a["membership"], "is_folder_tree": bool(a["is_folder_tree"]),
                        "is_protected": bool(a["is_protected"]), "add_by": add_by, "tags": tags, "reason": reason})
            walk(a["id"], here)
    walk(None, [])
    return out


def in_album(ctx: RequestContext, album_id: int, ids: list[int]) -> set[int]:
    """Which of these photos the album holds now (its own photos, those still in review too)."""
    f = mem.own_in_album_filter(album_id)
    f["root"]["items"].append({"join": "and", "node": {"type": "rule", "kind": "photo_ids", "photo_ids": ids}})  # type: ignore[index]
    return set(mem.filter_ids(ctx, f)) if ids else set()


def add_by_tags(ctx: RequestContext, a: dict[str, Any], photo_ids: list[int]) -> dict[str, Any]:
    """Add to a smart album whose rules tags can meet: the photos get those tags (ratings.add_tags, so
    ratings.undo_last_apply takes them back). changed: photos that joined; failed: photos it still does not
    show (unknown, or waiting in review for an album that leaves those out)."""
    import core.ratings.service as ratings
    add_by, tags, reason = how(a)
    if add_by != "tags":
        raise st.conflict(reason or RULES_WORDS, album_id=a["id"])
    ids = list(dict.fromkeys(st.check_ids(photo_ids)))
    known = st.known_photos(ids)
    before = in_album(ctx, a["id"], [p for p in ids if p in known])
    want = [p for p in ids if p in known and p not in before]
    if want:
        ratings.add_tags(ctx, want, tags)
        from core.albums import service
        service.check_filter_albums_for_photos(ctx, want)
    now = in_album(ctx, a["id"], want)
    failed = [Failure(id=p, code=str(ErrorCode.NOT_FOUND), reason="photo not found") for p in ids if p not in known]
    failed += [Failure(id=p, code=str(ErrorCode.CONFLICT),
                       reason="it got the tags but is still waiting in Needs review: it shows in the album once reviewed")
               for p in want if p not in now]
    return {"changed": len(now), "failed": failed}
