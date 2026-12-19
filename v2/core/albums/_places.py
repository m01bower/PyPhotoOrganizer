"""Where each photo sits in a folder-tree album (CC-067).

What: a photo's folder in the album, below the album's top folder ('' the top itself): the place the
operator moved it to (AlbumFolderPlaces), else where its original folder (PhotoFolders, never changed
here) sits below one of the album's top folders; None when neither.
Why: moving a photo to another folder changes the album only; the import's record of where the photo
was found stays as it was.
Outcome: places() for the tags (_tags) and the album's folders (_folders); the filter engine follows the
same rule in SQL (core.filters._query.album_place).
"""
from __future__ import annotations

from typing import Any

from core.albums import _store as st


def tops(a: dict[str, Any]) -> list[str]:
    """The album's top folders: every "original folder under" folder its rules name, deepest first, with
    forward slashes (the filter engine's core.filters._foldertree.folder_rules reads them the same way)."""
    from core.albums._make import _folder_rules_of
    return sorted((f.strip().replace("\\", "/").rstrip("/") for f in _folder_rules_of(a) if f.strip()),
                  key=len, reverse=True)


def relative(tops: list[str], folder: str | None) -> str | None:
    """An original folder below one of the tops: '' for a top itself, None when under none of them."""
    f = (folder or "").replace("\\", "/").rstrip("/")
    for t in tops:
        if f[:len(t)].casefold() != t.casefold():
            continue
        if len(f) == len(t):
            return ""
        if f[len(t)] == "/":
            return "/".join(x for x in f[len(t) + 1:].split("/") if x)
    return None


def originals(a: dict[str, Any], ids: list[int]) -> dict[int, str | None]:
    """Each photo's original folder below the album's top folder (None: under none of them)."""
    ts = tops(a)
    out: dict[int, str | None] = dict.fromkeys(ids)
    for chunk in st.chunks(ids):
        for r in st.q(f"SELECT photo_id, folder_path FROM PhotoFolders WHERE is_original = 1 "
                      f"AND photo_id IN ({st.marks(len(chunk))})", chunk):
            if out.get(r[0]) is None:
                out[r[0]] = relative(ts, r[1])
    return out


def moved(album_id: int, ids: list[int] | None = None) -> dict[int, str]:
    """The places Move to folder gave (all of the album's, or these photos' only)."""
    if ids is None:
        return {r[0]: r[1] for r in st.q("SELECT photo_id, folder FROM AlbumFolderPlaces WHERE album_id = ?",
                                         (album_id,))}
    out: dict[int, str] = {}
    for chunk in st.chunks(ids):
        out.update({r[0]: r[1] for r in st.q(
            f"SELECT photo_id, folder FROM AlbumFolderPlaces WHERE album_id = ? AND photo_id IN "
            f"({st.marks(len(chunk))})", [album_id, *chunk])})
    return out


def places(a: dict[str, Any], ids: list[int]) -> dict[int, str | None]:
    """Each photo's folder in the album: where it was moved to, else its original folder's place."""
    out = originals(a, ids)
    out.update(moved(a["id"], ids))
    return out


def made(album_id: int) -> list[str]:
    """The folders the operator made (New folder here), kept while empty."""
    return [r[0] for r in st.q("SELECT folder FROM AlbumFolders WHERE album_id = ? ORDER BY folder", (album_id,))]
