"""Undo of deleting a folder-tree album brings back its own folders (CC-083): each photo's place from Move to
folder or put in by hand (AlbumFolderPlaces), and the folders made in it (AlbumFolders), which the delete took
with the album (ON DELETE CASCADE). The real albums and filters over a copy of the sample library."""
from __future__ import annotations

import pytest

from core.albums import service as albums
from core.filters import service as filters
from core.shared import fakes, runtime

STANDINS = {"albumexport", "audit", "checkout", "copies", "dates", "edits", "filewriter", "images", "imports",
            "jobs", "merge", "migration", "places", "ratings", "review", "settings", "similar", "storage",
            "underwater", "utilities", "vault"}
TREE = {"version": 1, "include_in_review": True, "root": {"type": "group", "negate": False, "items": [
    {"join": "and", "node": {"type": "rule", "kind": "original_folder", "folder": "X:/Nowhere/Gamla bilder"}}]}}


@pytest.fixture
def engine(tmp_path, sample_library_template):
    from tests import sample_library
    fakes.reset()
    database = sample_library.install(sample_library_template, tmp_path)
    runtime.start_engine(database, standins=STANDINS)
    yield runtime.db()
    runtime.stop_engine()


def _state(aid: int):
    db = runtime.db()
    return (sorted(tuple(r) for r in db.query("SELECT photo_id, folder FROM AlbumFolderPlaces WHERE album_id = ?", (aid,))),
            sorted(r[0] for r in db.query("SELECT folder FROM AlbumFolders WHERE album_id = ?", (aid,))))


def test_undo_of_a_delete_brings_back_the_albums_folders_and_places(engine, ctx):
    aid = albums.create_album(ctx, {"name": "Gamla bilder", "parent_id": None, "membership": "filter", "rules": TREE,
                                    "group_by": ["folder"]})["album_id"]
    engine.write(lambda c: c.execute("UPDATE Albums SET is_folder_tree = 1 WHERE id = ?", (aid,)))
    for name in ("Åre", "Östersund", "Tomt"):
        albums.create_album_folder(ctx, aid, "", name)
    some = sorted(p["photo_id"] for p in filters.list_photos(ctx, None, page_size=5)["items"])[:3]
    albums.set_album_folder(ctx, aid, some[:2], "Åre")
    albums.set_album_folder(ctx, aid, some[2:], "Östersund")
    before = _state(aid)
    assert len(before[0]) == 3 and "Tomt" in before[1]
    shown = {f["folder"]: f["total_count"] for f in albums.list_album_folders(ctx, aid)}

    albums.delete_album(ctx, aid)
    assert _state(aid) == ([], [])
    albums.undo_album_change(ctx)
    assert _state(aid) == before
    assert {f["folder"]: f["total_count"] for f in albums.list_album_folders(ctx, aid)} == shown
    assert set(albums.list_album_folder_photos(ctx, aid, "Åre")["items"]) == set(some[:2])
