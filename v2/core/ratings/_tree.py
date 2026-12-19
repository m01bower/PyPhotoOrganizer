"""The tag tree: one level at a time, finding tags, and one photo's tags.

Counts are photos (not in the delete vault) with the tag or any tag below it. The tree is
built from the tag paths themselves ('|' between levels): "Trips|Italy" makes the nodes
"Trips" and "Trips|Italy" even when no photo has the tag "Trips" alone.
"""
from __future__ import annotations

from typing import Any

from core.contracts.errors import invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page, PhotoId
from core.ratings import _common
from core.shared import live, runtime

_ACTIVE = (f"t.removed_timestamp IS NULL AND NOT {_common.IN_VAULT.format(col='t.photo_id')} "
           f"AND {live.not_paired_clip('t.photo_id')}")   # a Live Photo counts once (CC-075)
MATCHES = ("name", "path", "branch")


def _page(rows: list[dict[str, Any]], key: str, cursor: str | None, page_size: int | None) -> Page[Any]:
    """Page rows already in order by their unique sort key `key`."""
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    start = 0
    if pos is not None:
        after = pos.get("k")
        start = next((i + 1 for i, r in enumerate(rows) if r[key] == after), len(rows))
    chunk = rows[start:start + size]
    nxt = encode_cursor({"k": chunk[-1][key]}) if start + size < len(rows) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(rows)}


def list_level(parent_path: str | None, cursor: str | None, page_size: int | None) -> Page[Any]:
    check_page_size(page_size)
    if parent_path is not None and (not isinstance(parent_path, str) or not parent_path.strip()):
        raise invalid("parent_path", "a tag path, or nothing for the top level")
    parent = "|".join(p.strip() for p in parent_path.split("|")) if parent_path else ""
    prefix = parent + "|" if parent else ""
    where, args = ("AND substr(t.tag_path, 1, ?) = ?", [len(prefix), prefix]) if prefix else ("", [])
    rows = runtime.db().query(
        "SELECT name, COUNT(DISTINCT photo_id) AS n, MAX(more) AS kids FROM ("
        "  SELECT photo_id, substr(rest, 1, instr(rest || '|', '|') - 1) AS name, instr(rest, '|') > 0 AS more"
        f"  FROM (SELECT t.photo_id, substr(t.tag_path, ?) AS rest FROM PhotoTags t WHERE {_ACTIVE} {where})"
        ") GROUP BY name ORDER BY casefold(name), name", [len(prefix) + 1, *args])
    items = [{"tag_path": prefix + r["name"], "name": r["name"], "count": r["n"], "has_children": bool(r["kids"])}
             for r in rows]
    return _page(items, "tag_path", cursor, page_size)


def _count(path: str) -> int:
    row = runtime.db().query_one(
        f"SELECT COUNT(DISTINCT t.photo_id) FROM PhotoTags t WHERE {_ACTIVE} "
        "AND (t.tag_path = ? OR substr(t.tag_path, 1, ?) = ?)", (path, len(path) + 1, path + "|"))
    return int(row[0])


def find(text: str, match: str, cursor: str | None, page_size: int | None) -> Page[Any]:
    if not isinstance(text, str) or not text.strip():
        raise invalid("text", "type something to search for")
    if match not in MATCHES:
        raise invalid("match", "must be name, path or branch")
    check_page_size(page_size)
    t = text.strip().lower()
    nodes: set[str] = set()
    for r in runtime.db().query(f"SELECT DISTINCT t.tag_path FROM PhotoTags t WHERE {_ACTIVE}"):
        parts = r[0].split("|")
        nodes |= {"|".join(parts[:i]) for i in range(1, len(parts) + 1)}
    parents = {n.rpartition("|")[0] for n in nodes if "|" in n}

    def hit(path: str) -> bool:
        low = path.lower()
        if match == "name":
            return t in low.rsplit("|", 1)[-1]
        if match == "path":
            return t in low
        return low == t or low.startswith(t + "|")

    found = [{"tag_path": n, "name": n.rsplit("|", 1)[-1], "count": 0, "has_children": n in parents}
             for n in sorted(nodes) if hit(n)]
    page = _page(found, "tag_path", cursor, page_size)
    for item in page["items"]:
        item["count"] = _count(item["tag_path"])
    return page


def photo_tags(photo_id: PhotoId) -> list[dict[str, Any]]:
    db = runtime.db()
    if photo_id not in _common.live_photos(db.connection(), [photo_id]):
        raise not_found("photo", photo_id)
    return [{"tag_path": r["tag_path"], "origin": r["origin"], "album_id": r["album_id"]}
            for r in db.query("SELECT tag_path, origin, album_id FROM PhotoTags WHERE photo_id = ? "
                              "AND removed_timestamp IS NULL ORDER BY tag_path", (photo_id,))]
