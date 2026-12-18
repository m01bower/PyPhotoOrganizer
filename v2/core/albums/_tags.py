"""The tags albums write (PhotoTags rows with origin album, C9's own rows).

What: each album that writes tags (every hand-picked album; a filter album with
Write as tags on) gives each of its photos one hierarchical tag: its path under
the Albums branch ("Albums|Italy|Rome"), or its custom tag target; a grouped
filter album adds the generated sub-album levels ("Albums|Spain 2025|Nerja|July").
Why: membership travels with the files (Spec 3, Albums and tags).
Outcome: sync() makes the album's rows match what it should write, marking
removed rows (kept until the write job has written the removal) and adding new
ones; the photos changed are returned for the write job (C6).

Plain keywords: the write job writes every level of every tag path as a plain
keyword (C6 _keywords), so "Italy" and "Rome" reach the file from the one path
row, and a keyword stays while any other tag path still has that level. The
album keeps exactly one row per photo and path.
"""
from __future__ import annotations

import re
from typing import Any

from core.albums import _members as mem
from core.albums import _store as st
from core.contracts.context import RequestContext
from core.db.connection import utc_now
from core.shared.audit_route import record_change

ALBUM_ROOT = "Albums"

_MONTHS = {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov",
           "dec", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "mon", "tue",
           "wed", "thu", "fri", "sat", "sun"}
_PARTS = re.compile(r"[\s._,-]+")
_YEAR = re.compile(r"(?:18|19|20)\d\d")
_DATE = re.compile(r"(?:18|19|20)\d\d(?:[-_.]\d{1,2}){0,2}|(?:18|19|20)\d{6}")


def _date_token(t: str) -> bool:
    """A word of a folder name that is a date part: a number (2015, 06, 12, 20150612), a month or a weekday."""
    return t.isdigit() and (len(t) <= 4 or len(t) == 8) or t.lower() in _MONTHS


def folder_tag_word(name: str) -> str | None:
    """The tag a folder-tree album gives a folder (CC-064): its name without a date at either end, or
    None when the name is only a date ("2015", "06", "2015-06-12", "2015 06", "June", "06-Jun").
    "2019-06-14 Beach day" gives "Beach day"; "Paris 2015" gives "Paris"; "Route 66" stays."""
    words = [w for w in _PARTS.split(name.strip()) if w]
    if not words or all(_date_token(w) for w in words):
        return None
    text = name.strip()
    lead = re.match(r"^(?:" + _DATE.pattern + r")[\s._,-]+", text)
    if lead:
        text = text[lead.end():]
    trail = re.search(r"[\s._,-]+(?:" + _YEAR.pattern + r")$", text)
    if trail:
        text = text[:trail.start()]
    return text.strip() or None


def _folder_tree_tags(ctx: RequestContext, a: dict[str, Any], base: str, only: set[int] | None,
                      ids: list[int] | None) -> dict[int, set[str]]:
    """A folder-tree album's tags (CC-064): each photo gets the album's path and then the names of the
    folders between the album's top folder and its own, leaving out folder names that are dates."""
    items = (st.rules(a) or {"root": {"items": []}})["root"]["items"]
    tops = [n.get("folder") for item in items if (n := item["node"]).get("kind") == "original_folder"]
    top = (tops[0] or "").replace("\\", "/").rstrip("/").lower() if tops else ""
    photos = [p for p in (ids if ids is not None else mem.members(ctx, a)) if only is None or p in only]
    folders: dict[int, str] = {}
    for start in range(0, len(photos), 500):
        chunk = photos[start:start + 500]
        marks = ",".join("?" * len(chunk))
        for r in st.q(f"SELECT photo_id, folder_path FROM PhotoFolders WHERE is_original = 1 "
                      f"AND photo_id IN ({marks})", chunk):
            folders.setdefault(r[0], (r[1] or "").replace("\\", "/").rstrip("/"))
    out: dict[int, set[str]] = {}
    for p in photos:
        folder = folders.get(p, "")
        rel = folder[len(top):].strip("/") if top and folder.lower().startswith(top) else ""
        words = [w for part in rel.split("/") if part and (w := folder_tag_word(part))]
        out[p] = {"|".join([base, *(_label(w) for w in words)])}
    return out


def writes_tags(a: dict[str, Any]) -> bool:
    return a["membership"] == "hand_picked" or (a["membership"] == "filter" and bool(a["write_tags"]))


def base_path(a: dict[str, Any]) -> str:
    if a["tag_mode"] == "custom" and a.get("tag_path"):
        return a["tag_path"]
    return "|".join([ALBUM_ROOT, *st.path(a["id"])])


def _label(text: str) -> str:
    return text.replace("|", "/").strip() or "?"


def desired(ctx: RequestContext, a: dict[str, Any], only: set[int] | None = None,
            ids: list[int] | None = None) -> dict[int, set[str]]:
    """Photo -> the tag paths the album should have on it (limited to `only` when given).
    ids: the album's members when the caller has already worked them out."""
    if not writes_tags(a):
        return {}
    base = base_path(a)
    if a.get("is_folder_tree") and a["membership"] == "filter":
        return _folder_tree_tags(ctx, a, base, only, ids)
    levels = st.group_by(a) if a["membership"] == "filter" else []
    if not levels:
        photos = ids if ids is not None else mem.members(ctx, a)
        return {p: {base} for p in photos if only is None or p in only}
    f = mem.in_album_filter(a["id"])
    groups = mem.all_groups(ctx, f, levels)
    labels = {tuple(g["keys"]): g["label"] for g in groups}
    out: dict[int, set[str]] = {}
    for g in groups:
        keys = g["keys"]
        if not (g["level"] == len(levels) or keys[-1] == "none"):
            continue
        parts = [base] + [_label(labels.get(tuple(keys[:n]), keys[n - 1])) for n in range(1, len(keys) + 1)
                          if keys[n - 1] != "none"]
        for p in mem.group_photo_ids(ctx, f, levels, keys):
            if only is None or p in only:
                out.setdefault(p, set()).add("|".join(parts))
    return out


def tagged(album_id: int, only: set[int] | None = None) -> set[int]:
    """Photos holding a tag this album wrote."""
    rows = st.q("SELECT DISTINCT photo_id FROM PhotoTags WHERE origin = 'album' AND album_id = ? "
                "AND removed_timestamp IS NULL", (album_id,))
    return {r[0] for r in rows if only is None or r[0] in only}


def sync(ctx: RequestContext, album_id: int, want: dict[int, set[str]], only: set[int] | None = None) -> set[int]:
    """Make the album's tag rows match want (for the photos in `only`, or all). Returns the photos changed."""
    conn = st.conn()
    now = utc_now()
    rows = st.q("SELECT id, photo_id, tag_path FROM PhotoTags WHERE origin = 'album' AND album_id = ? "
                "AND removed_timestamp IS NULL", (album_id,))
    have: dict[int, dict[str, int]] = {}
    for r in rows:
        if only is None or r["photo_id"] in only:
            have.setdefault(r["photo_id"], {})[r["tag_path"]] = r["id"]
    removed, added = set(), set()
    for pid, paths in have.items():
        for tag_path, row_id in paths.items():
            if tag_path not in want.get(pid, set()):
                conn.execute("UPDATE PhotoTags SET removed_timestamp = ?, written_to_file = 0 WHERE id = ?",
                             (now, row_id))
                removed.add(pid)
    for pid, paths in want.items():
        for tag_path in sorted(paths - set(have.get(pid, {}))):
            exists = conn.execute("SELECT 1 FROM PhotoTags WHERE photo_id = ? AND tag_path = ? "
                                  "AND removed_timestamp IS NULL", (pid, tag_path)).fetchone()
            if exists is None:          # the operator's own tag of that path already says it
                conn.execute("INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, album_id, added_timestamp) "
                             "VALUES (?, ?, ?, 'album', ?, ?)", (pid, tag_path.split("|")[-1], tag_path, album_id, now))
                added.add(pid)
    record_change(ctx, conn, "album", album_id, "tags", {"removed_from": sorted(removed)} if removed else None,
                  {"added_to": sorted(added)} if added else None)
    return removed | added


def remove_all(ctx: RequestContext, album_id: int) -> set[int]:
    return sync(ctx, album_id, {})
