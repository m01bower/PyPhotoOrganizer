"""CC-069, every module real, on a real import of made-up files:
- a folder's count is what opening it shows, in the Albums tab and in the Photos sidebar, also for photos
  still waiting in review (an undated photo: the operator's folder showing (2) that opened empty);
- a photo from elsewhere put in a folder of a folder-tree album joins the album there, gets the folder's
  tag, keeps its original folder, and Undo takes it out again;
- an album's count in the album list follows changes made outside the albums (a tag added)."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.albums import service as albums
from core.contracts.context import RequestContext
from core.filters import service as filters
from core.imports import service as imports
from core.ratings import service as ratings
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed for a real import")

TOP = "Homes"


def _import(ctx, path: Path, make_album: bool) -> None:  # type: ignore[no-untyped-def]
    rid = imports.add_import_source(ctx, str(path))["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "make_album": make_album}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"


def _ids() -> dict[str, int]:
    return {r[0]: r[1] for r in runtime.db().query(
        "SELECT original_filename, photo_id FROM ImportStaging WHERE is_kept = 1 AND photo_id IS NOT NULL")}


def _filter(*nodes, in_review: bool) -> dict:  # type: ignore[no-untyped-def]
    return {"version": filters.FILTER_VERSION, "include_in_review": in_review, "root": {
        "type": "group", "negate": False, "items": [{"join": "and", "node": n} for n in nodes]}}


def _shown(ctx, f) -> set[int]:  # type: ignore[no-untyped-def]
    return {p["photo_id"] for p in filters.list_photos(ctx, f, page_size=500)["items"]}


def _check_every_folder(ctx, aid: int) -> None:  # type: ignore[no-untyped-def]
    """Every folder's counts are what the Albums tab and the Photos sidebar show when it is opened."""
    in_album = {"type": "rule", "kind": "in_album", "album_ids": [aid], "include_sub_albums": False}
    for f in albums.list_album_folders(ctx, aid):
        for below, count in ((False, f["photo_count"]), (True, f["total_count"])):
            rule = {"type": "rule", "kind": "album_folder", "album_ids": [aid], "folder": f["folder"], "include_below": below}
            # the Albums tab and the Photos sidebar (albums/FolderTree.tsx albumFolderFilter, Sidebar.tsx): the
            # folder's rule, photos in review shown as the count counts them
            assert len(_shown(ctx, _filter(rule, in_review=True))) == count, (f["name"], below)
            assert len(_shown(ctx, _filter(in_album, rule, in_review=True))) == count, (f["name"], below)
            assert len(albums.list_album_folder_photos(ctx, aid, f["folder"], below, page_size=500)["items"]) == count


def test_folder_counts_match_and_photos_go_into_folders(tmp_path: Path):
    ctx = RequestContext.new("test")
    real_import.start(tmp_path / "real")
    try:
        drive = tmp_path / "drive"
        make_photo(drive / TOP / "Lake house" / "Porch" / "porch1.jpg", taken="2015-06-01 10:00:00", seed="d1")
        make_photo(drive / TOP / "Lake house" / "Porch" / "porch2.jpg", taken=None, seed="d2")
        make_photo(drive / TOP / "Italy" / "Scans" / "s1.jpg", taken=None, seed="s1")
        make_photo(drive / TOP / "top.jpg", taken="2010-01-05 10:00:00", seed="t")
        make_photo(drive / "Loose" / "loose.jpg", taken="2018-03-03 10:00:00", seed="l")
        _import(ctx, drive / TOP, True)
        _import(ctx, drive / "Loose", False)
        aid = albums.list_albums(ctx)["items"][0]["album_id"]
        ids = _ids()
        porch2, loose = ids["porch2.jpg"], ids["loose.jpg"]

        # The undated photos wait in review: a grid that leaves those out shows the porch folder with 1 photo, not 2.
        porch = next(f for f in albums.list_album_folders(ctx, aid) if f["name"] == "Porch")
        assert porch["photo_count"] == 2
        porch_rule = {"type": "rule", "kind": "album_folder", "album_ids": [aid], "folder": porch["folder"]}
        assert porch2 not in _shown(ctx, _filter(porch_rule, in_review=False))
        _check_every_folder(ctx, aid)

        # A photo from elsewhere put in Porch: it joins the album there, with Porch's tag; its original folder stays.
        original = runtime.db().query("SELECT folder_path FROM PhotoFolders WHERE photo_id = ?", (loose,))
        before = albums.get_album(ctx, aid)["photo_count"]
        put = albums.set_album_folder(ctx, aid, [loose], porch["folder"])
        assert put["added"] == 1 and put["changed"] == 1
        assert f"{TOP}|Lake house|Porch" in {t["tag_path"] for t in ratings.list_photo_tags(ctx, loose)}
        assert runtime.db().query("SELECT folder_path FROM PhotoFolders WHERE photo_id = ?", (loose,)) == original
        assert albums.get_album(ctx, aid)["photo_count"] == before + 1
        assert next(a for a in albums.list_albums(ctx)["items"] if a["album_id"] == aid)["photo_count"] == before + 1
        _check_every_folder(ctx, aid)
        albums.undo_album_change(ctx)
        assert f"{TOP}|Lake house|Porch" not in {t["tag_path"] for t in ratings.list_photo_tags(ctx, loose)}
        assert albums.get_album(ctx, aid)["photo_count"] == before
        _check_every_folder(ctx, aid)

        # A count in the album list follows a change made outside the albums.
        fam = albums.create_album(ctx, {"name": "Family", "membership": "filter", "rules": _filter(
            {"type": "rule", "kind": "tag", "tag_paths": ["Family"], "include_below": True}, in_review=True)})
        listed = lambda: next(a for a in albums.list_albums(ctx)["items"] if a["album_id"] == fam["album_id"])  # noqa: E731
        assert listed()["photo_count"] == 0
        ratings.add_tags(ctx, [loose, porch2], ["Family"])
        assert listed()["photo_count"] == 2
        # Add to album on it: the photo gets the tag its rules look for
        assert albums.add_to_album(ctx, fam["album_id"], [ids["top.jpg"]])["changed"] == 1
        assert listed()["photo_count"] == 3
    finally:
        runtime.stop_engine()
