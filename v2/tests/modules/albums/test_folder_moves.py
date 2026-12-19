"""A folder-tree album's own folders (CC-067), every module real: a 3-level tree from a real import, Move to
folder (the album only: tags follow, the original folder never changes), Undo, New folder (kept while empty),
Rename, Remove empty folder, and a second import of the same tree that keeps the moves."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.albums import service as albums
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.filters import service as filters
from core.imports import service as imports
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed for a real import")

TOP = "Old Bower Pictures"
FILES = ["top.jpg", "1957/(07) July/a.jpg", "1957/(07) July/b.jpg", "1957/(08) August/c.jpg", "1961/d.jpg"]


def code_of(call):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        call()
    return e.value.code


def _import(ctx, rid):  # type: ignore[no-untyped-def]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "make_album": True}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"


def _ids() -> dict[str, int]:
    return {r[0]: r[1] for r in runtime.db().query(
        "SELECT original_filename, photo_id FROM ImportStaging WHERE is_kept = 1 AND photo_id IS NOT NULL")}


def _tags(album_id: int) -> dict[int, str]:
    return {r[0]: r[1] for r in runtime.db().query(
        "SELECT photo_id, tag_path FROM PhotoTags WHERE album_id = ? AND removed_timestamp IS NULL", (album_id,))}


def _originals() -> dict[int, str]:
    return {r[0]: r[1] for r in runtime.db().query("SELECT photo_id, folder_path FROM PhotoFolders WHERE is_original = 1")}


def _tree(ctx, album_id):  # type: ignore[no-untyped-def]
    return [(f["depth"], f["name"], f["photo_count"], f["total_count"]) for f in albums.list_album_folders(ctx, album_id)]


def _in(album_id: int, folder: str, below: bool = False) -> dict:
    return {"version": filters.FILTER_VERSION, "include_in_review": True, "root": {"type": "group", "negate": False, "items": [
        {"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": [album_id]}},
        {"join": "and", "node": {"type": "rule", "kind": "album_folder", "album_ids": [album_id], "folder": folder,
                                 "include_below": below}}]}}


def _grid(ctx, f) -> set[int]:  # type: ignore[no-untyped-def]
    return {p["photo_id"] for p in filters.list_photos(ctx, f, page_size=500)["items"]}


def test_folders_moves_undo_new_rename_remove_and_reimport(tmp_path: Path):
    ctx = RequestContext.new("test")
    real_import.start(tmp_path / "real")
    try:
        drive = tmp_path / "drive"
        for n, rel in enumerate(FILES):
            make_photo(drive / TOP / rel, taken=f"1957-07-{n + 1:02d} 10:00:00", seed=rel)
        rid = imports.add_import_source(ctx, str(drive / TOP))["root_id"]
        _import(ctx, rid)
        album = albums.list_albums(ctx)["items"][0]
        aid = album["album_id"]
        ids = _ids()
        a, b, c, d, top = ids["a.jpg"], ids["b.jpg"], ids["c.jpg"], ids["d.jpg"], ids["top.jpg"]
        before = _originals()

        # Three levels, nested: the top, the years, the months inside 1957.
        assert _tree(ctx, aid) == [(0, TOP, 1, 5), (1, "1957", 0, 3), (2, "(07) July", 2, 2), (2, "(08) August", 1, 1),
                                   (1, "1961", 1, 1)]
        assert _tags(aid)[a] == f"{TOP}|1957|(07) July"

        # Move two photos to 1961: the album's place and the tag change; the original folder does not.
        moved = albums.set_album_folder(ctx, aid, [a, b], "1961")
        assert moved["changed"] == 2 and moved["name"] == "1961" and moved["failed"] == []
        assert _tree(ctx, aid) == [(0, TOP, 1, 5), (1, "1957", 0, 1), (2, "(07) July", 0, 0), (2, "(08) August", 1, 1),
                                   (1, "1961", 3, 3)]
        assert _tags(aid)[a] == f"{TOP}|1961" and _tags(aid)[b] == f"{TOP}|1961"
        assert _originals() == before
        assert runtime.db().query_one("SELECT COUNT(*) FROM PendingFileWrites WHERE photo_id IN (?, ?)", (a, b))[0] >= 1
        # The grid and the List view's headings follow the album's places.
        assert _grid(ctx, _in(aid, "1961")) == {a, b, d}
        assert _grid(ctx, _in(aid, "1957", below=True)) == {c}
        heads = filters.list_photo_groups(ctx, _in(aid, "", below=True), ["folder"], page_size=100)["groups"]["items"]
        assert [(g["level"], g["label"], g["count"]) for g in heads] == [
            (1, TOP, 1), (1, "1957", 0), (2, "(08) August", 1), (1, "1961", 3)]
        july = next(g for g in heads if g["label"] == "1961")
        assert {p["photo_id"] for p in filters.list_photos(ctx, _in(aid, "", True), ["folder"], july["keys"],
                                                            page_size=50)["items"]} == {a, b, d}
        assert set(albums.list_album_folder_photos(ctx, aid, "1961")["items"]) == {a, b, d}
        # The same folder again changes nothing; a photo not in the album fails alone.
        assert albums.set_album_folder(ctx, aid, [a], "1961")["changed"] == 0
        assert code_of(lambda: albums.set_album_folder(ctx, aid, [a], "1999")) is ErrorCode.NOT_FOUND

        # Undo takes the whole move back in one step.
        albums.undo_album_change(ctx)
        assert _tags(aid)[a] == f"{TOP}|1957|(07) July" and _tags(aid)[b] == f"{TOP}|1957|(07) July"
        assert _tree(ctx, aid)[2] == (2, "(07) July", 2, 2)

        # A new empty folder is kept; photos go into it; once moved back home the row goes too.
        made = albums.create_album_folder(ctx, aid, "", "1958")
        assert made["made_here"] and made["photo_count"] == 0 and made["folder"] == "1958"
        assert code_of(lambda: albums.create_album_folder(ctx, aid, "", "1958")) is ErrorCode.CONFLICT
        assert code_of(lambda: albums.create_album_folder(ctx, aid, "", "a/b")) is ErrorCode.INVALID_INPUT
        assert (1, "1958", 0, 0) in _tree(ctx, aid)
        albums.set_album_folder(ctx, aid, [a], "1958")
        assert _tags(aid)[a] == f"{TOP}|1958"
        assert runtime.db().query_one("SELECT folder FROM AlbumFolderPlaces WHERE photo_id = ?", (a,))[0] == "1958"
        albums.set_album_folder(ctx, aid, [b], "")
        assert _tags(aid)[b] == TOP

        # Rename moves everything in the folder with it; originals stay.
        albums.update_album_folder(ctx, aid, "1957", "1957 Summer")
        assert _tags(aid)[c] == f"{TOP}|1957 Summer|(08) August"
        # (07) July, emptied by the moves, stays as an empty folder (as in a file manager) and moved with 1957
        assert [n for _, n, _, _ in _tree(ctx, aid)] == [TOP, "1957 Summer", "(07) July", "(08) August", "1958", "1961"]
        assert _originals() == before

        # Remove empty folder: refused while it holds photos.
        assert code_of(lambda: albums.delete_album_folder(ctx, aid, "1958")) is ErrorCode.CONFLICT
        albums.create_album_folder(ctx, aid, "1958", "Spare")
        albums.delete_album_folder(ctx, aid, "1958/Spare")
        albums.delete_album_folder(ctx, aid, "1957 Summer/(07) July")
        assert [n for _, n, _, _ in _tree(ctx, aid)] == [TOP, "1957 Summer", "(08) August", "1958", "1961"]

        # A second import of the same tree keeps every move and adds the new photo in its own folder.
        make_photo(drive / TOP / "1961" / "e.jpg", taken="1961-05-05 10:00:00", seed="e")
        _import(ctx, rid)
        assert runtime.db().query_one("SELECT COUNT(*) FROM Albums")[0] == 1
        tags = _tags(aid)
        assert tags[a] == f"{TOP}|1958" and tags[b] == TOP and tags[c] == f"{TOP}|1957 Summer|(08) August"
        assert tags[_ids()["e.jpg"]] == f"{TOP}|1961"
        assert _originals()[a] == before[a]
        assert top in tags
    finally:
        runtime.stop_engine()
