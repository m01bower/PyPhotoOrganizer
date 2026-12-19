"""CC-077, every module real: watched folders are chosen one by one; a folder-tree watched folder that waits
for approval takes a folder dropped into it into its album only once approved; Move deletes only verified
originals; a scheduled run skips the folders set to run only when run; a paused folder, one that cannot be
reached and one that waits while Waiting for approval is off bring nothing in and say why."""
from __future__ import annotations

import json
import shutil

import pytest

from core.albums import service as albums
from core.archive import service as archive
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.imports import service as imports
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed for a real import")


@pytest.fixture
def ctx():
    return RequestContext.new("test")


def _features(*on: str) -> None:
    from core.shared import features
    now = set(features.enabled_features(runtime.db()))
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = ? WHERE id = 1",
                                           (json.dumps(sorted(now | set(on))),)))


def _features_off(*off: str) -> None:
    from core.shared import features
    now = set(features.enabled_features(runtime.db())) - set(off)
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = ? WHERE id = 1",
                                           (json.dumps(sorted(now)),)))


def _run(ctx, scheduled=False):  # type: ignore[no-untyped-def]
    job = imports.start_watched_folders(ctx, scheduled=scheduled)
    assert runtime.jobs().wait(job, timeout=120) == "succeeded", runtime.jobs().get_job(ctx, job)
    return runtime.jobs().get_job(ctx, job)


def _status(name: str) -> list[str]:
    return [r[0] for r in runtime.db().query(
        "SELECT status FROM ImportStaging WHERE original_filename = ? AND is_kept = 1 ORDER BY id", (name,))]


def _album_tags() -> dict[str, str]:
    return {r[0]: r[1] for r in runtime.db().query(
        "SELECT s.original_filename, t.tag_path FROM PhotoTags t JOIN ImportStaging s ON s.photo_id = t.photo_id "
        "AND s.is_kept = 1 WHERE t.origin = 'album' AND t.removed_timestamp IS NULL")}


def test_a_folder_dropped_into_a_watched_tree_waits_for_approval_then_joins_the_album(tmp_path, ctx):
    real_import.start(tmp_path / "real")
    try:
        _features("review_before_archive")
        top = tmp_path / "drive" / "Old Bower Pictures"
        make_photo(top / "garden.jpg", taken="2020-05-01 10:00:00", seed="garden")
        w = imports.add_watched_folder(ctx, str(top), {"album_mode": "folder_tree"})
        assert w["review_first"] is True and w["album_name"] == "Old Bower Pictures" and w["new_photo_count"] == 1
        first = _run(ctx)
        assert _status("garden.jpg") == ["Queued"]                           # waits: not in the archive
        assert "waiting for approval" in first["result"]["words"][0]

        # Someone drops a folder Xmas/2026 into the watched folder.
        for n in range(3):
            make_photo(top / "Xmas" / "2026" / f"x{n}.jpg", taken=f"2026-12-2{n} 10:00:00", seed=f"x{n}")
        second = _run(ctx)
        [sid] = second["result"]["session_ids"]
        words = second["result"]["words"][0]
        assert words == ("3 new photos from 'Xmas/2026' are waiting for approval (Waiting for approval); once "
                         "approved they go to Old Bower Pictures › Xmas › 2026.")
        assert imports.list_watched_folders(ctx)["folders"][0]["last_run_words"] == words
        assert [_status(f"x{n}.jpg") for n in range(3)] == [["Queued"]] * 3
        assert imports.get_import_session(ctx, sid)["state"] == "waiting_for_approval"

        ids = [r[0] for r in runtime.db().query("SELECT photo_id FROM ImportStaging WHERE status = 'Queued' "
                                                "AND is_kept = 1 ORDER BY photo_id")]
        assert runtime.jobs().wait(archive.approve_waiting_photos(ctx, ids), timeout=60) == "succeeded"
        assert [_status(f"x{n}.jpg") for n in range(3)] == [["Archived"]] * 3

        made = runtime.db().query("SELECT id, album_name, is_folder_tree FROM Albums")
        assert [(a[1], a[2]) for a in made] == [("Old Bower Pictures", 1)]          # one album, its folders
        tags = _album_tags()
        assert tags == {"garden.jpg": "Old Bower Pictures", "x0.jpg": "Old Bower Pictures|Xmas|2026",
                        "x1.jpg": "Old Bower Pictures|Xmas|2026", "x2.jpg": "Old Bower Pictures|Xmas|2026"}
        third = _run(ctx)                                                     # nothing new now
        assert third["result"]["session_ids"] == [] and third["result"]["words"] == ["Nothing new in 'Old Bower Pictures'."]
    finally:
        runtime.stop_engine()


def test_move_straight_in_to_a_picked_album_and_who_is_looked_at(tmp_path, ctx):
    real_import.start(tmp_path / "real")
    try:
        _features("review_before_archive")
        album = albums.create_album(ctx, {"name": "Scans"})["album_id"]
        drop = tmp_path / "Drop here"
        make_photo(drop / "scan1.jpg", taken="2001-01-01 10:00:00", seed="s1")
        make_photo(drop / "Box 2" / "scan2.jpg", taken="2001-01-02 10:00:00", seed="s2")
        anna = runtime.db().write(lambda c: c.execute(
            "INSERT INTO People (name, created_timestamp) VALUES ('Anna', '2026')").lastrowid)
        w = imports.add_watched_folder(ctx, str(drop), {"originals": "move", "review_first": False,
                                                        "album_mode": "album", "album_id": album, "owner_id": anna})
        assert (w["album_name"], w["owner_id"]) == ("Scans", anna)
        manual = tmp_path / "Manual"
        make_photo(manual / "m.jpg", seed="m")
        m = imports.add_watched_folder(ctx, str(manual), {"run_when": "manual", "review_first": False})
        paused = tmp_path / "Paused"
        make_photo(paused / "p.jpg", seed="p")
        p = imports.add_watched_folder(ctx, str(paused), {"review_first": False})
        imports.update_watched_folder(ctx, p["watch_id"], {"enabled": False})
        gone = tmp_path / "Gone"
        make_photo(gone / "g.jpg", seed="g")
        imports.add_watched_folder(ctx, str(gone), {"review_first": False})
        shutil.rmtree(gone)
        old_source = tmp_path / "Imported once"                                # an Import source, not watched
        make_photo(old_source / "o.jpg", seed="o")
        imports.add_import_source(ctx, str(old_source))

        job = _run(ctx, scheduled=True)
        roots = {imports.get_import_session(ctx, s)["source_root_id"] for s in job["result"]["session_ids"]}
        assert roots == {w["root_id"]}                       # not manual, paused, gone or the Import source
        assert [f["reason"] for f in job["result"]["failed"]] == ["Gone is not connected to this machine"]
        assert _status("scan1.jpg") == ["Archived"] and _status("scan2.jpg") == ["Archived"]
        assert not (drop / "scan1.jpg").exists() and not (drop / "Box 2" / "scan2.jpg").exists()   # moved, verified
        in_album = runtime.db().query_one("SELECT COUNT(*) FROM AlbumMembers WHERE album_id = ?", (album,))[0]
        assert in_album == 2
        owners = {r[0] for r in runtime.db().query(
            "SELECT u.owner_id FROM PhotoIds u JOIN ImportStaging s ON s.photo_id = u.photo_id "
            "WHERE s.original_filename IN ('scan1.jpg', 'scan2.jpg')")}
        assert owners == {anna}
        assert "2 new photos from 2 folders of 'Drop here' added to Scans." in job["result"]["words"]
        assert any("'Gone' can't be reached" in x for x in job["result"]["words"])

        now = _run(ctx)                                       # Run now: the manual one too
        roots = {imports.get_import_session(ctx, s)["source_root_id"] for s in now["result"]["session_ids"]}
        assert roots == {m["root_id"]}
        assert _status("o.jpg") == [] and _status("p.jpg") == []
    finally:
        runtime.stop_engine()


def test_waiting_is_never_skipped_when_waiting_for_approval_is_off(tmp_path, ctx):
    real_import.start(tmp_path / "real")
    try:
        _features("review_before_archive")
        folder = tmp_path / "Phone drop"
        make_photo(folder / "a.jpg", seed="a")
        w = imports.add_watched_folder(ctx, str(folder))
        assert w["review_first"] is True
        _features_off("review_before_archive")
        job = _run(ctx)
        assert job["result"]["session_ids"] == [] and _status("a.jpg") == []      # never sent straight in
        assert [f["code"] for f in job["result"]["failed"]] == ["NOT_AVAILABLE"]
        assert "Waiting for approval is switched off" in job["result"]["words"][0]
        with pytest.raises(ServiceError) as e:
            imports.update_watched_folder(ctx, w["watch_id"], {"review_first": True})
        assert e.value.code is ErrorCode.NOT_AVAILABLE
        assert imports.update_watched_folder(ctx, w["watch_id"], {"review_first": False})["review_first"] is False
        assert _run(ctx)["result"]["session_ids"] and _status("a.jpg") == ["Archived"]
    finally:
        runtime.stop_engine()


def test_a_tree_name_clash_is_asked_when_set(tmp_path, ctx):
    real_import.start(tmp_path / "real")
    try:
        other = albums.create_album(ctx, {"name": "Trips"})["album_id"]
        folder = tmp_path / "Trips"
        make_photo(folder / "Rome" / "r.jpg", seed="r")
        w = imports.add_watched_folder(ctx, str(folder), {"review_first": False})
        with pytest.raises(ServiceError) as e:
            imports.update_watched_folder(ctx, w["watch_id"], {"album_mode": "folder_tree"})
        assert e.value.code is ErrorCode.CONFLICT and e.value.details["album_id"] == other
        got = imports.update_watched_folder(ctx, w["watch_id"], {"album_mode": "folder_tree", "album_id": other})
        assert (got["album_name"], got["album_id"], got["album_clash"]) == ("Trips", other, None)
        job = _run(ctx)
        assert job["result"]["session_ids"] and not job["result"]["failed"], job["result"]
        assert runtime.db().query_one("SELECT COUNT(*) FROM AlbumMembers WHERE album_id = ?", (other,))[0] == 1
    finally:
        runtime.stop_engine()
