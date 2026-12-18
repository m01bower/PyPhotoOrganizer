"""Folder-tree album tags (Spec 3, Imported folder trees; CC-064): the folder path from the top folder, every
level, dates included ("Xmas|2025"); a photo in the top folder gets the top folder's name."""
from __future__ import annotations

from core.albums import service as albums
from core.shared import runtime

from .test_drafts_and_making import CARD

TOP = "D:/Cards/2019 Tuscany"


def test_folder_tree_album_tags_each_photo_with_its_folder_path(impl, ctx):
    db = runtime.db()
    ids = [r[0] for r in db.query("SELECT photo_id FROM PhotoFolders WHERE is_original = 1 AND folder_path = ? "
                                  "ORDER BY photo_id", (TOP,))]
    assert len(ids) >= 3
    places = {ids[0]: f"{TOP}/Siena", ids[1]: f"{TOP}/2019/06/12", ids[2]: f"{TOP}/2019-06-14 Beach day/Pienza"}
    db.write(lambda c: c.executemany("UPDATE PhotoFolders SET folder_path = ? WHERE photo_id = ? AND is_original = 1",
                                     [(f, p) for p, f in places.items()]))
    tree = albums.create_folder_tree_album(ctx, CARD, TOP, "Holidays")
    assert tree["tag_mode"] == "custom" and tree["tag_path"] == "Holidays" and tree["group_by"] == ["folder"]
    tags = {r[0]: r[1] for r in db.query("SELECT photo_id, tag_path FROM PhotoTags WHERE album_id = ? "
                                         "AND removed_timestamp IS NULL", (tree["album_id"],))}
    assert tags[ids[0]] == "Holidays|Siena"
    assert tags[ids[1]] == "Holidays|2019|06|12"                   # dates are folder names like any other
    assert tags[ids[2]] == "Holidays|2019-06-14 Beach day|Pienza"
    assert all(t == "Holidays" for p, t in tags.items() if p not in places)
    assert albums.list_albums(ctx, tree["album_id"])["items"] == []   # never a sub-album
