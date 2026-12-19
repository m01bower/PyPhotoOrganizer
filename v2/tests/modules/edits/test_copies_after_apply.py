"""After Apply rotations, copies of the photo that arrive later are still recognised (CC-079).

- An exact copy of the old file: its fingerprint stays on the prior revision, so a later import takes the
  photo's ID and files nothing new (every module real, a real import).
- A similar copy (resized, as a phone or a website keeps it) of the photo as it was: the new file's pixels
  are turned, so its perceptual hash no longer matches; the prior revision's hash still does, and the import
  groups the copy with the photo.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from PIL import Image

from core.contracts.context import RequestContext
from core.copies import _group
from core.db import create_database
from core.db.connection import utc_now
from core.edits import service as edits
from core.shared import exiftool, runtime
from core.shared.image_hash import phash
from tests import real_import
from tests.photo_factory import make_photo


@pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed for a real import")
def test_an_exact_copy_of_the_old_file_is_recognised_after_apply_rotations(tmp_path):
    ctx = RequestContext.new("test")
    real_import.start(tmp_path)
    try:
        original = make_photo(tmp_path / "card" / "IMG_0001.jpg", size=(400, 300))
        kept = tmp_path / "kept.jpg"
        kept.write_bytes(original.read_bytes())
        pid = real_import.run(ctx, tmp_path / "card")["IMG_0001.jpg"]
        edits.update_orientation(ctx, [pid], 1)
        assert runtime.jobs().wait(edits.start_apply_rotations(ctx, ["quarter_turns"])) == "succeeded"
        assert runtime.db().query_one("SELECT COUNT(*) FROM UniquePhotos WHERE photo_id = ?", (pid,))[0] >= 2
        photos = runtime.db().query_one("SELECT COUNT(*) FROM PhotoIds")[0]
        later = tmp_path / "phone"
        later.mkdir()
        (later / "copy-from-phone.jpg").write_bytes(kept.read_bytes())
        from core.imports import service as imports
        rid = imports.add_import_source(ctx, str(later), name="Phone", kind="card")["root_id"]
        assert runtime.jobs().wait(imports.start_import(ctx, {"sources": [{"root_id": rid}]}), timeout=120) == "succeeded"
        row = runtime.db().query_one("SELECT photo_id FROM ImportStaging WHERE original_filename = 'copy-from-phone.jpg'")
        assert row["photo_id"] == pid                                         # the same photo
        assert runtime.db().query_one("SELECT COUNT(*) FROM PhotoIds")[0] == photos   # nothing new filed
    finally:
        runtime.stop_engine()


def test_a_similar_copy_of_the_photo_as_it_was_still_matches_after_apply_rotations(tmp_path):
    db = create_database(tmp_path / "s.db")
    src = make_photo(tmp_path / "a.jpg", size=(800, 600), seed="porch")
    with Image.open(src) as img:
        upright = img.convert("RGB")
    before = phash(upright)                                              # the file as imported
    after = phash(upright.transpose(Image.Transpose.ROTATE_270))          # Apply rotations: the turn drawn in
    smaller = phash(upright.resize((400, 300)))                          # a copy kept smaller by a phone
    threshold = 10
    bits = lambda a, b: bin(_group.to_unsigned(a) ^ _group.to_unsigned(b)).count("1")  # noqa: E731
    assert bits(after, smaller) > threshold >= bits(before, smaller)      # the turned pixels alone would miss it

    def add(c):  # type: ignore[no-untyped-def]
        c.execute("INSERT INTO PhotoIds (photo_id, first_hash, created_timestamp) VALUES (7, 'old', ?)", (utc_now(),))
        for h, ph, revised in (("old", before, None), ("new", after, "old")):
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, photo_id, perceptual_hash, "
                      "create_datetime, create_year, revised_photo, revision_reason) VALUES (?, 1, 'a.jpg', 7, ?, "
                      "'2019-06-14 10:00:00', '2019', ?, ?)", (h, ph, revised, revised and "apply_rotations"))
    db.write(add)
    taken = datetime(2019, 6, 14, 10, 0, 2)
    incoming = _group._Shot(99, smaller, taken, False, None)
    archive = _group._archive_shots(db.connection(), db, [incoming], timedelta(seconds=10))
    assert {s.phash for s in archive} == {before, after}                  # both revisions' hashes
    groups = _group._clusters([incoming, *archive], timedelta(seconds=10), threshold)
    assert len(groups) == 1 and sorted(s.photo_id for s in groups[0]) == [7, 99]   # the photo once
