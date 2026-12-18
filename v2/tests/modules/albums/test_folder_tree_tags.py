"""Folder-tree album tags (CC-064): folder names become tags, but a folder named for a date never does."""
from __future__ import annotations

import pytest

from core.albums import service as albums
from core.albums._tags import folder_tag_word
from core.shared import runtime

from .test_drafts_and_making import CARD

TOP = "D:/Cards/2019 Tuscany"


@pytest.mark.parametrize("name", ["2015", "06", "12", "2015-06", "2015-06-12", "2015_06_12", "20150612", "2015 06",
                                  "2015 06 12", "June", "jun", "06-Jun", "01 January 2015", "Monday"])
def test_date_folder_names_are_never_tags(name):
    assert folder_tag_word(name) is None


@pytest.mark.parametrize("name,word", [("Tuscany", "Tuscany"), ("2019-06-14 Beach day", "Beach day"),
                                       ("Paris 2015", "Paris"), ("Route 66", "Route 66"),
                                       ("Grandma's 80th", "Grandma's 80th")])
def test_event_and_place_folder_names_are_tags(name, word):
    assert folder_tag_word(name) == word


def test_folder_tree_album_tags_each_photo_with_its_folders_but_not_dates(impl, ctx):
    db = runtime.db()
    ids = [r[0] for r in db.query("SELECT photo_id FROM PhotoFolders WHERE is_original = 1 AND folder_path = ? "
                                  "ORDER BY photo_id", (TOP,))]
    assert len(ids) >= 3
    places = {ids[0]: f"{TOP}/Siena", ids[1]: f"{TOP}/2019/06/12", ids[2]: f"{TOP}/2019-06-14 Beach day/Pienza"}
    db.write(lambda c: c.executemany("UPDATE PhotoFolders SET folder_path = ? WHERE photo_id = ? AND is_original = 1",
                                     [(f, p) for p, f in places.items()]))
    tree = albums.create_folder_tree_album(ctx, CARD, TOP, "Holidays")
    tags = {r[0]: r[1] for r in db.query("SELECT photo_id, tag_path FROM PhotoTags WHERE album_id = ? "
                                         "AND removed_timestamp IS NULL", (tree["album_id"],))}
    assert tags[ids[0]] == "Albums|Holidays|Siena"
    assert tags[ids[1]] == "Albums|Holidays"                      # 2019 › 06 › 12 gives no tag
    assert tags[ids[2]] == "Albums|Holidays|Beach day|Pienza"
    assert all(t == "Albums|Holidays" for p, t in tags.items() if p not in places)
