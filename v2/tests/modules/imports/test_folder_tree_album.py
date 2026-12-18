"""Folder trees at import, ticked (Spec 3, Imported folder trees become albums; Spec 2, Folder trees at import;
CC-064), every module real: one smart album per tree named after its top folder, no sub-albums, the tree of
folders inside it, path tags from the top folder (dates too), path search, and a second import that adds to
the same album."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.albums import service as albums
from core.contracts.context import RequestContext
from core.filters import service as filters
from core.imports import service as imports
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed for a real import")

TREES = {
    "Xmas": ["xmas.jpg", "2025/a.jpg", "2024/b.jpg", "2023/c.jpg"],
    "My Homes": ["Spain/d.jpg", "NH/e.jpg", "Boston/f.jpg", "Stockholm/Kitchen/g.jpg"],
    "Paintball": ["NH/h.jpg", "NH/i.jpg"],
}


@pytest.fixture
def ctx():
    return RequestContext.new("test")


def _in_album(album_id: int, folder: str | None = None) -> dict:
    items = [{"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": [album_id]}}]
    if folder:
        items.append({"join": "and", "node": {"type": "rule", "kind": "original_folder", "folder": folder}})
    return {"version": filters.FILTER_VERSION, "include_in_review": True,
            "root": {"type": "group", "negate": False, "items": items}}


def _tree(ctx, album_id):  # type: ignore[no-untyped-def]
    return filters.list_photo_groups(ctx, _in_album(album_id), ["folder"], page_size=1000)["groups"]["items"]


def _import(ctx, rid):  # type: ignore[no-untyped-def]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "make_album": True}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"


def _make(tmp: Path) -> dict[str, int]:
    rids = {}
    n = 0
    for top, files in TREES.items():
        for rel in files:
            n += 1
            make_photo(tmp / top / rel, taken=f"2020-01-{n:02d} 10:00:00", seed=f"{top}{rel}")
        rids[top] = imports.add_import_source(RequestContext.new("test"), str(tmp / top))["root_id"]
    return rids


def test_folder_trees_become_one_album_each_with_path_tags_and_a_folder_tree(tmp_path, ctx):
    real_import.start(tmp_path / "real")
    try:
        rids = _make(tmp_path / "drive")
        for rid in rids.values():
            _import(ctx, rid)

        tops = {a["name"]: a for a in albums.list_albums(ctx)["items"]}
        assert sorted(tops) == ["My Homes", "Paintball", "Xmas"]
        assert not any(a["has_children"] for a in tops.values())                  # no sub-albums (D-23)
        assert runtime.db().query_one("SELECT COUNT(*) FROM Albums")[0] == 3

        tags = {r[0]: r[1] for r in runtime.db().query(
            "SELECT s.original_filename, t.tag_path FROM PhotoTags t JOIN ImportStaging s ON s.photo_id = t.photo_id "
            "AND s.is_kept = 1 WHERE t.origin = 'album' AND t.removed_timestamp IS NULL")}
        assert tags == {"xmas.jpg": "Xmas", "a.jpg": "Xmas|2025", "b.jpg": "Xmas|2024", "c.jpg": "Xmas|2023",
                        "d.jpg": "My Homes|Spain", "e.jpg": "My Homes|NH", "f.jpg": "My Homes|Boston",
                        "g.jpg": "My Homes|Stockholm|Kitchen", "h.jpg": "Paintball|NH", "i.jpg": "Paintball|NH"}

        # The album opens as the tree on the drive: each node its own name, nested.
        homes = _tree(ctx, tops["My Homes"]["album_id"])
        assert [(g["level"], g["label"]) for g in homes] == [(1, "Boston"), (1, "NH"), (1, "Spain"), (1, "Stockholm"),
                                                            (2, "Kitchen")]
        xmas = _tree(ctx, tops["Xmas"]["album_id"])
        assert [(g["level"], g["label"], g["count"]) for g in xmas] == [(1, "Xmas", 1), (2, "2023", 1),
                                                                       (2, "2024", 1), (2, "2025", 1)]
        paint = _tree(ctx, tops["Paintball"]["album_id"])
        assert [(g["level"], g["label"], g["count"]) for g in paint] == [(1, "NH", 2)]
        # A folder's photos: that folder and below, only within its album.
        stockholm = next(g for g in homes if g["label"] == "Stockholm")["keys"][0]
        nh = next(g for g in paint if g["label"] == "NH")["keys"][0]
        found = lambda f: sorted(  # noqa: E731
            r[0] for r in runtime.db().query("SELECT original_filename, photo_id FROM ImportStaging WHERE is_kept = 1")
            if r[1] in {p["photo_id"] for p in filters.list_photos(ctx, f, page_size=500)["items"]})
        assert found(_in_album(tops["My Homes"]["album_id"], stockholm)) == ["g.jpg"]
        assert found(_in_album(tops["Paintball"]["album_id"], nh)) == ["h.jpg", "i.jpg"]

        # Tag search: NH is two different places, each suggested with its whole path; a path finds one.
        labels = [s["label"] for s in filters.find_search_suggestions(ctx, "NH", page_size=50)["items"]
                  if s["kind"] == "tag"]
        assert labels == ["Tag: My Homes › NH", "Tag: Paintball › NH"]
        for typed in ("My Homes/NH", "My Homes|NH", "My Homes › NH"):
            got = [s["label"] for s in filters.find_search_suggestions(ctx, typed, page_size=50)["items"]
                   if s["kind"] == "tag"]
            assert got == ["Tag: My Homes › NH"], typed
            assert found(filters.find_photos(ctx, typed)["filter"]) == ["e.jpg"], typed
        assert found(filters.find_photos(ctx, "NH")["filter"]) == ["e.jpg", "h.jpg", "i.jpg"]
        assert [s["label"] for s in filters.find_search_suggestions(ctx, "2025", page_size=50)["items"]
                if s["kind"] == "tag"] == ["Tag: Xmas › 2025"]

        # A second import of a tree adds to the same album: no new album, no repeated node.
        make_photo(tmp_path / "drive" / "Paintball" / "NH" / "j.jpg", taken="2021-01-01 10:00:00", seed="j")
        preview = imports.preview_import(ctx, {"sources": [{"root_id": rids["Paintball"], "make_album": True}]})
        assert preview["sources"][0]["album_clash"] is None and preview["sources"][0]["new_album"] == "Paintball"
        _import(ctx, rids["Paintball"])
        assert runtime.db().query_one("SELECT COUNT(*) FROM Albums")[0] == 3
        assert [(g["level"], g["label"], g["count"]) for g in _tree(ctx, tops["Paintball"]["album_id"])] == \
            [(1, "NH", 3)]
    finally:
        runtime.stop_engine()


def test_ticked_off_makes_no_album_and_no_folder_tags(tmp_path, ctx):
    real_import.start(tmp_path / "real")
    try:
        rids = _make(tmp_path / "drive")
        job = imports.start_import(ctx, {"sources": [{"root_id": rids["My Homes"]}]})
        assert runtime.jobs().wait(job, timeout=120) == "succeeded"
        assert albums.list_albums(ctx)["items"] == []
        assert runtime.db().query_one("SELECT COUNT(*) FROM PhotoTags WHERE origin = 'album'")[0] == 0
    finally:
        runtime.stop_engine()
