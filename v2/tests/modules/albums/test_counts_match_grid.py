"""An album's counts agree with the photos its view shows (D-44, CC-021), for every album of the boards'
library (the sample library with every tests/visual/state_*.py added), on the real albums and filters.

The Albums tab lists `photo_count` and `photo_count_with_sub_albums`; its grid asks filters.list_photos
with the filter the screens build (albums/tree.ts albumPhotosFilter): a smart album's own rules, a
hand-picked album's own photos (in_album, review photos included), or for an album with no photos of
its own everything inside it. The two must be the same number."""
from __future__ import annotations

import pytest

from core.albums import service as albums
from core.filters import service as filters
from core.shared import fakes, runtime

STANDINS = {"albumexport", "audit", "checkout", "copies", "dates", "edits", "filewriter", "images", "imports",
            "jobs", "merge", "migration", "places", "ratings", "review", "settings", "similar", "storage",
            "underwater", "utilities", "vault"}


@pytest.fixture
def boards(tmp_path, sample_library_template):
    from tests import sample_library
    from tests.visual import library
    fakes.reset()
    database = sample_library.install(sample_library_template, tmp_path)
    database.write(library.extras)
    runtime.start_engine(database, standins=STANDINS)
    yield
    runtime.stop_engine()


def _hand_picked(album_id: int, below: bool) -> dict:
    return {"version": 1, "include_in_review": True,
            "root": {"type": "group", "negate": False, "items": [
                {"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": [album_id],
                                         "include_sub_albums": below}}]}}


def _total(ctx, f) -> int:
    return filters.list_photos(ctx, f, page_size=1)["total"]


def test_every_album_count_is_what_its_view_shows(boards, ctx):
    every = []
    todo = [None]
    while todo:
        parent = todo.pop()
        for a in albums.list_albums(ctx, parent, include_filter_albums=True, page_size=500)["items"]:
            every.append(a)
            if a["has_children"]:
                todo.append(a["album_id"])
    assert len(every) >= 15
    wrong = []
    for a in every:
        d = albums.get_album(ctx, a["album_id"])
        own = _total(ctx, d["rules"]) if a["membership"] == "filter" else _total(ctx, _hand_picked(a["album_id"], False))
        below = own if not a["has_children"] else _total(ctx, _hand_picked(a["album_id"], True))
        if (a["photo_count"], a["photo_count_with_sub_albums"]) != (own, below):
            wrong.append((a["name"], a["photo_count"], own, a["photo_count_with_sub_albums"], below))
        assert d["photo_count_with_sub_albums"] == a["photo_count_with_sub_albums"]
    assert wrong == []
