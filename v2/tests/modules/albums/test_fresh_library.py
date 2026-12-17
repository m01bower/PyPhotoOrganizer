"""A filter album from scratch on a fresh library, every module real: an empty database, a real
import of a camera card (no albums, no saved filters of the operator's own), then what the album
editor does when the operator builds a filter for a new album: the saved filter is made, a draft
creates the filter album with it (and where it looks), and Write fills the album."""
from __future__ import annotations

import pytest

from core.albums import service as albums
from core.filters import service as filters
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")


def _years(*years: int) -> dict:
    return {"version": filters.FILTER_VERSION, "include_in_review": False,
            "root": {"type": "group", "negate": False,
                     "items": [{"join": "and", "node": {"type": "rule", "kind": "years", "years": list(years)}}]}}


def test_a_filter_album_from_scratch_on_a_fresh_import(tmp_path, ctx):
    real_import.start(tmp_path / "real")
    try:
        card = tmp_path / "card"
        taken = {"IMG_0001.JPG": "2018-05-02 10:00:00", "IMG_0002.JPG": "2019-07-14 11:00:00",
                 "IMG_0003.JPG": "2019-08-01 09:30:00", "IMG_0004.JPG": "2021-06-20 18:00:00",
                 "IMG_0005.JPG": "2023-01-03 12:00:00"}
        for name, when in taken.items():
            make_photo(card / name, taken=when, seed=name)
        ids = real_import.run(ctx, card)
        assert len(ids) == 5

        # The operator's start: no albums, and only the saved filters that come with the app.
        assert albums.list_albums(ctx)["items"] == []
        assert all(f["is_system"] for f in filters.list_saved_filters(ctx, page_size=1000)["items"])

        # + Album, Filter, + Build a new filter here…: the filter is saved under the album's name...
        made = filters.create_saved_filter(ctx, "Summer trips", _years(2019, 2021))
        # ...and chosen for the new album with where it looks, all in one draft.
        d = albums.create_album_draft(ctx)["draft_id"]
        albums.add_album_draft_change(ctx, d, {"change_type": "create", "album_ref": None, "payload": {
            "name": "Summer trips", "parent_ref": None, "membership": "filter",
            "filter_id": made["filter_id"], "scope": "archive"}})
        preview = albums.preview_album_draft(ctx, d, "new:1")
        assert preview["can_write"] and preview["photo_count"] == 3

        written = albums.update_albums_from_draft(ctx, d)
        if written["job_id"] is not None:
            assert runtime.jobs().wait(written["job_id"], timeout=60) == "succeeded"
        album = albums.get_album(ctx, written["created"]["new:1"])
        assert (album["name"], album["membership"], album["filter_id"], album["scope"]) == \
            ("Summer trips", "filter", made["filter_id"], "archive")
        assert album["photo_count"] == 3
        page = filters.list_photos(ctx, _years(2019, 2021), page_size=10)
        assert {p["photo_id"] for p in page["items"]} == {ids["IMG_0002.JPG"], ids["IMG_0003.JPG"], ids["IMG_0004.JPG"]}
        info = {f["filter_id"]: f for f in filters.list_saved_filters(ctx, page_size=1000)["items"]}
        assert info[made["filter_id"]]["used_in_count"] == 1
    finally:
        runtime.stop_engine()
