"""Album copies look as the photo does in the app (CC-029): a member turned, straightened and cropped
is drawn with its edits into folder, Meural and Google Photos copies, and Refresh replaces a copy
when the member's edits change, as it does for a revised photo. Album 2 (Tuscany 2019) starts
exported to root 15 ("Frame SD card") with sync deletions on."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from core.albumexport import service as albumexport
from core.albums import service as albums
from core.db.connection import utc_now
from core.edits import service as edits
from core.jobs import service as jobs
from core.settings import service as settings
from core.shared import runtime, storage
from tests.modules.albumexport.test_google_export import _sign_in
from tests.modules.images.edited_photo import EDITS, check_edited, check_exif, write_photo

NAME = "2019-07-14-153012.jpg"


def _run(ctx, job_id):
    runtime.jobs().wait(job_id)
    job = jobs.get_job(ctx, job_id)
    assert job["state"] == "succeeded" and job["result"]["failed"] == [], job
    return job["result"]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def edited(engine, ctx):
    """A four-colour photo in the archive and in album 2, turned right, straightened and cropped in the app."""
    db = engine
    db.write(lambda c: c.execute(                   # no write job: the archive file stays as filed
        "UPDATE DatabaseMetadata SET enabled_features = (SELECT json_group_array(value) FROM "
        "json_each(enabled_features) WHERE value != 'write_into_files') WHERE id = 1"))
    path = write_photo(storage.root_location(db, 1) / "2019" / "07" / NAME)
    digest = _sha(path)

    def file(c):  # type: ignore[no-untyped-def]
        pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)", (digest, utc_now())).lastrowid
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, root_id, "
                  "create_datetime, revision_timestamp) VALUES (?, ?, ?, ?, ?, 1, '2019-07-14T15:30:12', ?)",
                  (digest, path.stat().st_size, NAME, f"2019/07/{NAME}", pid, utc_now()))
        c.execute("INSERT INTO PhotoFields (photo_id, media_kind, orientation) VALUES (?, 'photo', 1)", (pid,))
        return pid
    pid = int(db.write(file))
    albums.add_to_album(ctx, 2, [pid])
    edits.update_orientation(ctx, [pid], 1)
    for kind, params in EDITS:
        edits.add_edit(ctx, [pid], {"kind": kind, "params": params})
    return pid, path


def test_folder_copy_is_drawn_with_the_edits_and_refresh_follows_edit_changes(engine, ctx, edited):
    db = engine
    pid, archive_file = edited
    before = _sha(archive_file)
    frame = storage.root_location(db, 15)
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    copy = frame / NAME                                   # the copy keeps its archive name
    check_edited(copy)
    check_exif(copy)
    first = _sha(copy)
    assert albumexport.get_album_export(ctx, 2)["changed"] == 0
    assert albumexport.preview_refresh_export(ctx, 2)["missing"] == 0        # an edited copy is not "damaged"
    again = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert again["replaced"] == again["put_back"] == again["added"] == 0 and _sha(copy) == first

    # an edit changed since it was copied: Refresh notices and replaces the copy in place
    edits.add_edit(ctx, [pid], {"kind": "brightness", "params": {"amount": 30}})
    assert albumexport.get_album_export(ctx, 2)["changed"] == 1
    result = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert result["replaced"] == 1 and _sha(copy) != first
    check_edited(copy)
    audit = [json.loads(r[0]) for r in db.query(
        "SELECT new_value FROM ChangeLog WHERE target_type = 'album' AND field = 'export_copy' ORDER BY id")]
    assert audit[-1]["copy"] == NAME and audit[-1]["edits"] and audit[-1]["size"] == copy.stat().st_size

    # back to the original: the copy is the archive file's bytes again
    edits.delete_edits(ctx, [pid])
    assert albumexport.get_album_export(ctx, 2)["changed"] == 1
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert _sha(copy) == _sha(archive_file)
    assert _sha(archive_file) == before                   # the archive file is never changed


def test_a_damaged_edited_copy_is_put_back_drawn(engine, ctx, edited):
    db = engine
    frame = storage.root_location(db, 15)
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    (frame / NAME).write_bytes(b"cut short")
    assert albumexport.preview_refresh_export(ctx, 2)["missing"] == 1
    assert _run(ctx, albumexport.start_refresh_export(ctx, 2))["put_back"] == 1
    check_edited(frame / NAME)


def test_meural_copy_is_drawn_with_the_edits(engine, ctx, edited, tmp_path):
    card = tmp_path / "Meural card"
    albumexport.update_album_export(ctx, 2, {"target_type": "meural", "folder": str(card)})
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    check_edited(card / "meural1" / NAME)
    check_exif(card / "meural1" / NAME)


def test_google_photos_copy_is_drawn_with_the_edits(engine, ctx, edited, keyring_and_google, tmp_path):
    _ring, g = keyring_and_google
    settings.set_feature(ctx, "google_photos_export", True)
    _sign_in(ctx)
    albumexport.update_album_export(ctx, 2, {"target_type": "google_photos", "google_album_title": "Kitchen TV"})
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    sent = [data for a in g.albums.values() for name, data in a["items"].values() if name == NAME]
    assert len(sent) == 1
    (tmp_path / NAME).write_bytes(sent[0])
    check_edited(tmp_path / NAME)
    pid, _ = edited
    edits.add_edit(ctx, [pid], {"kind": "brightness", "params": {"amount": 30}})
    assert _run(ctx, albumexport.start_refresh_export(ctx, 2))["replaced"] == 1
    assert g.names("Kitchen TV").count(NAME) == 1          # the old copy was taken out of the Google album


def test_upright_for_old_photo_frames_draws_the_cameras_flag(engine, ctx):
    """CC-080: off by default the copy keeps the camera's flag (the file's bytes); ticked, Refresh replaces it with
    the photo drawn upright, flag 1; unticked again, the bytes come back. The archive file is never changed."""
    from PIL import Image
    db = engine
    path = write_photo(storage.root_location(db, 1) / "2019" / "07" / NAME, flag=6)   # stored turned, flag 6
    digest = _sha(path)

    def file(c):  # type: ignore[no-untyped-def]
        pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)", (digest, utc_now())).lastrowid
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, root_id, "
                  "create_datetime, revision_timestamp) VALUES (?, ?, ?, ?, ?, 1, '2019-07-14T15:30:12', ?)",
                  (digest, path.stat().st_size, NAME, f"2019/07/{NAME}", pid, utc_now()))
        c.execute("INSERT INTO PhotoFields (photo_id, media_kind, orientation) VALUES (?, 'photo', 6)", (pid,))
        return pid
    pid = int(db.write(file))
    albums.add_to_album(ctx, 2, [pid])
    frame = storage.root_location(db, 15)
    assert albumexport.get_album_export(ctx, 2)["upright"] is False
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert _sha(frame / NAME) == digest                                  # off: the file's own bytes

    assert albumexport.update_album_export(ctx, 2, {"upright": True})["upright"] is True
    assert albumexport.get_album_export(ctx, 2)["changed"] == 1
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    with Image.open(frame / NAME) as img:
        assert img.size == (400, 300) and int(img.getexif().get(0x0112) or 1) == 1

    albumexport.update_album_export(ctx, 2, {"upright": False})
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert _sha(frame / NAME) == digest == _sha(path)
    with pytest.raises(Exception):
        albumexport.update_album_export(ctx, 2, {"upright": "yes"})
