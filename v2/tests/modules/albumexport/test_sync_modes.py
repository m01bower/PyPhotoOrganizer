"""The two Refresh modes (CC-025). Sync deletions on: the folder is kept exactly like the album
(missing or damaged copies put back, files the album did not make removed once confirmed, OS files
and links left alone). Off: copies only, whatever else is in the folder left as it is.
Album 2 (Tuscany 2019, photos 1-6) starts exported to root 15 with copies of photos 1-4, sync on."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from core.albumexport import service as albumexport
from core.albums import service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.settings import service as settings
from core.shared import runtime, storage


def _run(ctx, job_id):
    runtime.jobs().wait(job_id)
    return jobs.get_job(ctx, job_id)


def _frame(db) -> Path:
    return storage.root_location(db, 15)


def _archive_file(db, photo_id: int) -> Path:
    rel = db.query_one("SELECT relative_path FROM UniquePhotos WHERE photo_id = ? ORDER BY rowid DESC", (photo_id,))[0]
    return storage.root_location(db, 1) / rel


def _name(db, photo_id: int) -> str:
    return _archive_file(db, photo_id).name


def _audit(db, field: str) -> list:
    return [(json.loads(r[0]) if r[0] else None, json.loads(r[1]) if r[1] else None) for r in db.query(
        "SELECT old_value, new_value FROM ChangeLog WHERE target_type = 'album' AND field = ?", (field,))]


def test_missing_copy_is_put_back(engine, ctx):
    db, frame = engine, _frame(engine)
    (frame / _name(db, 2)).unlink()
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert plan["missing"] == 1 and plan["add"] == 2 and plan["mirror"] is True
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["state"] == "succeeded" and job["result"]["put_back"] == 1 and job["result"]["failed"] == []
    assert (frame / _name(db, 2)).read_bytes() == _archive_file(db, 2).read_bytes()
    assert _audit(db, "export_copy_put_back")[0][0]["found"] == "missing"
    assert albumexport.preview_refresh_export(ctx, 2)["missing"] == 0


def test_damaged_copy_is_put_back(engine, ctx):
    db, frame = engine, _frame(engine)
    (frame / _name(db, 3)).write_bytes(b"cut short")
    assert albumexport.preview_refresh_export(ctx, 2)["missing"] == 1
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["result"]["put_back"] == 1
    assert (frame / _name(db, 3)).read_bytes() == _archive_file(db, 3).read_bytes()
    assert _audit(db, "export_copy_put_back")[0][0]["found"] == "damaged"


def test_preview_lists_extra_files_and_leaves_os_files_alone(engine, ctx):
    frame = _frame(engine)
    (frame / "notes.txt").write_text("mine")
    (frame / "Old trip").mkdir()
    (frame / "Old trip" / "IMG_0001.JPG").write_bytes(b"old")
    for name in (".DS_Store", "Thumbs.db", "desktop.ini"):
        (frame / name).write_bytes(b"os")
    (frame / ".Trashes").mkdir()
    (frame / ".Trashes" / "inside.jpg").write_bytes(b"os")
    (frame / "System Volume Information").mkdir()
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert plan["extra_files"] == ["notes.txt", "Old trip/IMG_0001.JPG"]
    assert {(f["path"], f["why"]) for f in plan["left_alone"]} == {
        (".DS_Store", "system"), (".Trashes", "system"), ("desktop.ini", "system"), ("Thumbs.db", "system"),
        ("System Volume Information", "system")}


def test_nothing_is_removed_without_confirming(engine, ctx):
    db, frame = engine, _frame(engine)
    (frame / "notes.txt").write_text("mine")
    (frame / "later.txt").write_text("came after the preview")
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["result"]["extra_removed"] == 0 and job["result"]["extra_kept"] == 2
    assert (frame / "notes.txt").exists()
    # only the confirmed one goes: a file that appeared after the preview stays
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2, remove_files=["notes.txt", "../outside.txt"]))
    assert job["result"]["extra_removed"] == 1 and job["result"]["extra_kept"] == 1
    assert not (frame / "notes.txt").exists() and (frame / "later.txt").exists()
    assert _audit(db, "export_extra_removed") == [({"file": "notes.txt"}, None)]
    assert albumexport.preview_refresh_export(ctx, 2)["extra_files"] == ["later.txt"]


def test_extra_files_in_subfolders_go_and_empty_folders_with_them(engine, ctx):
    frame = _frame(engine)
    (frame / "Old trip" / "day 1").mkdir(parents=True)
    (frame / "Old trip" / "day 1" / "a.jpg").write_bytes(b"a")
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2, remove_files=["Old trip/day 1/a.jpg"]))
    assert job["result"]["extra_removed"] == 1
    assert not (frame / "Old trip").exists() and frame.is_dir()


def test_a_link_in_the_folder_is_never_followed(engine, ctx, tmp_path):
    frame = _frame(engine)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.jpg").write_bytes(b"keep")
    (outside / "keep.txt").write_bytes(b"keep")
    os.symlink(outside, frame / "linked folder")
    os.symlink(outside / "keep.txt", frame / "linked.txt")
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert plan["extra_files"] == []
    assert {(f["path"], f["why"]) for f in plan["left_alone"]} == {("linked folder", "link"), ("linked.txt", "link")}
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2, remove_files=[
        "linked folder/keep.jpg", "linked.txt", "linked folder"]))
    assert job["result"]["extra_removed"] == 0
    assert (outside / "keep.jpg").exists() and (outside / "keep.txt").exists()
    assert (frame / "linked folder").is_symlink() and (frame / "linked.txt").is_symlink()


def test_sync_off_sends_copies_and_ignores_the_rest(engine, ctx):
    db, frame = engine, _frame(engine)
    albumexport.update_album_export(ctx, 2, {"sync_deletions": False})
    (frame / "notes.txt").write_text("mine")
    (frame / _name(db, 2)).unlink()
    (frame / _name(db, 3)).write_bytes(b"cut short")
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert plan == {"add": 2, "replace": 0, "remove": 0, "missing": 0, "extra_files": [], "left_alone": [],
                    "mirror": False, "no_rules": None}
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2, remove_files=["notes.txt"]))
    r = job["result"]
    assert (r["added"], r["put_back"], r["extra_removed"], r["removed"]) == (2, 0, 0, 0)
    assert (frame / "notes.txt").exists() and not (frame / _name(db, 2)).exists()
    assert (frame / _name(db, 3)).read_bytes() == b"cut short"


def test_other_albums_copies_at_the_same_folder_are_left_alone(engine, ctx):
    db, frame = engine, _frame(engine)
    albumexport.update_album_export(ctx, 4, {"enabled": True, "target_type": "folder", "folder": str(frame)})
    _run(ctx, albumexport.start_refresh_export(ctx, 4))
    mine = {r[0] for r in db.query("SELECT relative_path FROM FileLocations WHERE location_type LIKE 'album_export:2:%'")}
    theirs = {r[0] for r in db.query("SELECT relative_path FROM FileLocations WHERE location_type LIKE 'album_export:4:%'")}
    only_theirs = theirs - mine
    assert only_theirs
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert not set(plan["extra_files"]) & theirs
    assert {f["path"] for f in plan["left_alone"] if f["why"] == "other_album"} >= only_theirs


def test_a_copy_already_there_is_recognised_not_listed(engine, ctx):
    # version 1's copy of a new member, after a migration (CC-005 item 5): not a file to remove
    db, frame = engine, _frame(engine)
    (frame / _name(db, 5)).write_bytes(_archive_file(db, 5).read_bytes())
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert plan["extra_files"] == [] and plan["add"] == 2
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["result"]["recognised"] == 1


def test_member_left_and_extra_removed_together(engine, ctx):
    db, frame = engine, _frame(engine)
    albums.remove_from_album(ctx, 2, [1])
    (frame / "notes.txt").write_text("mine")
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert (plan["remove"], plan["extra_files"]) == (1, ["notes.txt"])
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2, remove_files=plan["extra_files"]))
    assert (job["result"]["removed"], job["result"]["extra_removed"]) == (1, 1)
    held = sorted(p.name for p in frame.iterdir())
    assert held == sorted(_name(db, p) for p in range(2, 7))


def test_meural_keeps_only_its_four_folders(engine, ctx, tmp_path):
    card = tmp_path / "card"
    albumexport.update_album_export(ctx, 4, {"enabled": True, "target_type": "meural", "folder": str(card)})
    (card / "DCIM").mkdir()
    (card / "DCIM" / "camera.jpg").write_bytes(b"camera")
    (card / "top.txt").write_text("card's own")
    (card / "meural3").mkdir()
    (card / "meural3" / "stray.jpg").write_bytes(b"stray")
    plan = albumexport.preview_refresh_export(ctx, 4)
    assert plan["extra_files"] == ["meural3/stray.jpg"]
    _run(ctx, albumexport.start_refresh_export(ctx, 4, remove_files=["meural3/stray.jpg", "top.txt"]))
    assert (card / "DCIM" / "camera.jpg").exists() and (card / "top.txt").exists()
    assert not (card / "meural3" / "stray.jpg").exists() and (card / "meural3").is_dir()


def test_a_card_not_plugged_in_is_said_plainly(engine, ctx, tmp_path):
    card = tmp_path / "card"
    albumexport.update_album_export(ctx, 4, {"enabled": True, "target_type": "folder", "folder": str(card)})
    card.rmdir()
    with pytest.raises(ServiceError) as e:
        albumexport.preview_refresh_export(ctx, 4)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED and "plugged in" in e.value.message
    job = _run(ctx, albumexport.start_refresh_export(ctx, 4))
    assert job["result"]["failed"][0]["code"] == "PRECONDITION_FAILED"
    assert not card.exists()                                          # nothing was made in its place


# --- Google Photos ---------------------------------------------------------------------------------

@pytest.fixture
def google(engine, ctx, keyring_and_google):
    settings.set_feature(ctx, "google_photos_export", True)
    link = albumexport.create_google_sign_in(ctx)
    albumexport.set_google_sign_in_code(ctx, link["state"], "good-code")
    albumexport.update_album_export(ctx, 2, {"target_type": "google_photos", "google_album_title": "Frame"})
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    return keyring_and_google[1]


def test_google_puts_back_a_photo_taken_out_of_the_album(google, ctx, engine):
    album = next(a for a in google.albums.values() if a["title"] == "Frame")
    assert len(album["items"]) == 6
    taken = next(iter(album["items"]))
    del album["items"][taken]
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert plan["mirror"] is True and plan["missing"] == 0 and plan["extra_files"] == []   # Google is not read here
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["result"]["put_back"] == 1 and len(album["items"]) == 6
    assert _audit(engine, "export_copy_put_back")
    assert _run(ctx, albumexport.start_refresh_export(ctx, 2))["result"]["put_back"] == 0


def test_google_sync_off_does_not_look(google, ctx):
    albumexport.update_album_export(ctx, 2, {"sync_deletions": False})
    google.calls.clear()
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert "list" not in google.calls


def test_google_list_refused_is_reported_and_the_rest_goes_on(google, ctx):
    google.fail_list = True
    albums.add_to_album(ctx, 2, [7])
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert any("missing photos" in f["reason"] for f in job["result"]["failed"])
