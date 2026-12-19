"""Merging duplicates carries a photo's place in a folder-tree album's folders to the kept photo (CC-083).

A photo put into a folder of a folder-tree album (CC-067, CC-069) is in that album by its AlbumFolderPlaces row.
When it goes to the delete vault as the other copy of a duplicate, the kept photo takes its place, so the album
still holds the photo, once and in that folder; Undo of the merge takes the place away again. A kept photo that
is in the album already stays where it is. The real merge, albums and filters on a fresh database."""
from __future__ import annotations

import pytest

from core.albums import service as albums
from core.merge import service as merge
from tests.modules.merge import _data

TREE = {"version": 1, "include_in_review": True, "root": {"type": "group", "negate": False, "items": [
    {"join": "and", "node": {"type": "rule", "kind": "original_folder", "folder": "X:/Somewhere else/Trips"}}]}}


def _tree_album(ctx, name: str) -> int:
    aid = albums.create_album(ctx, {"name": name, "parent_id": None, "membership": "filter", "rules": TREE,
                                    "group_by": ["folder"]})["album_id"]
    _data._db().write(lambda c: c.execute("UPDATE Albums SET is_folder_tree = 1 WHERE id = ?", (aid,)))
    for folder in ("Venice", "Rome"):
        albums.create_album_folder(ctx, aid, "", folder)
    return aid


def _places(pid: int) -> dict[int, str]:
    return {r[0]: r[1] for r in _data.rows("SELECT album_id, folder FROM AlbumFolderPlaces WHERE photo_id = ?", (pid,))}


@pytest.fixture
def pair(engine, tmp_path):
    archive, _ = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg", size=(1200, 900))
    b = _data.archived(tmp_path, archive, "B.jpg", size=(600, 450))
    return a, b, _data.duplicate_group([a, b], bits=1)


def test_the_kept_photo_takes_the_other_copys_folder_and_undo_takes_it_back(pair, ctx):
    a, b, gid = pair
    italy = _tree_album(ctx, "Italia")
    albums.set_album_folder(ctx, italy, [b], "Venice")
    assert _places(b) == {italy: "Venice"} and _places(a) == {}

    r = merge.approve_merge(ctx, "duplicate_group", gid, [a], {})
    assert r["sent_to_vault"] == [b]
    assert _places(a) == {italy: "Venice"}
    assert set(albums.list_album_folder_photos(ctx, italy, "Venice")["items"]) == {a}   # once, in its folder
    assert albums.list_album_folder_photos(ctx, italy, "Rome")["items"] == []

    merge.undo_merge(ctx, r["merge_id"])
    assert _places(a) == {} and _places(b) == {italy: "Venice"}


def test_a_kept_photo_already_in_the_album_stays_in_its_own_folder(pair, ctx):
    a, b, gid = pair
    italy, other = _tree_album(ctx, "Italia"), _tree_album(ctx, "Résumé")
    albums.set_album_folder(ctx, italy, [a], "Rome")
    albums.set_album_folder(ctx, italy, [b], "Venice")
    albums.set_album_folder(ctx, other, [b], "Venice")

    merge.approve_merge(ctx, "duplicate_group", gid, [a], {})
    assert _places(a) == {italy: "Rome", other: "Venice"}        # its own place kept; the other album carried
    assert set(albums.list_album_folder_photos(ctx, italy, "Venice")["items"]) == set()
