"""Camera GPS read at import reaches the map. Import reads a file's tags (step 2) before its copies
are grouped into a photo, so the evidence rows carry the staged file, not the photo; places finds
the photo through the staged file. Uses a made-up JPEG with GPS read by the real import reader."""
from __future__ import annotations

import json

import pytest

import core.places.service as places
from core.db.connection import utc_now
from core.imports import _read
from core.places.jobs import catch_up_camera_positions
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")


def _imported(lib, tmp_path, name, gps, *, kept=True, pid=None, session="s1"):  # type: ignore[no-untyped-def]
    """Stage, read (as import step 2 does: no photo yet) and then group the file into a photo."""
    path = make_photo(tmp_path / "phone" / name, seed=name, gps=gps)
    pid = pid or lib.photo(name)

    def stage(c):  # type: ignore[no-untyped-def]
        c.execute("INSERT OR IGNORE INTO ImportSession (session_id, start_timestamp) VALUES (?, ?)", (session, utc_now()))
        return c.execute("INSERT INTO ImportStaging (session_id, source_path, original_filename, status, "
                         "status_timestamp) VALUES (?, ?, ?, 'Staged', ?)", (session, str(path), name, utc_now())).lastrowid
    sid = lib.db.write(stage)
    [res] = _read.read_batch([_read.FileToRead(sid, path, ["phone"], None, None, None, [])])
    lib.db.write(lambda c: _read.write_results(c, session, [res]))
    lib.db.write(lambda c: c.execute("UPDATE ImportStaging SET photo_id = ?, is_kept = ?, status = 'Archived' "
                                     "WHERE id = ?", (pid, int(kept), sid)))
    return pid


def test_an_imported_phone_photo_with_gps_is_on_the_map(lib, ctx, tmp_path):
    pid = _imported(lib, tmp_path, "IMG_0001.JPG", (36.7456, -3.8763))
    plain = _imported(lib, tmp_path, "IMG_0002.JPG", None)
    assert lib.db.query_one("SELECT COUNT(*) FROM MetadataEvidence WHERE photo_id IS NOT NULL")[0] == 0
    assert places.run_record_import_places(ctx, "s1")["changed"] >= 1
    pos = lib.approved(pid)
    assert (pos["method"], pos["precision"]) == ("camera", "exact")
    assert abs(pos["latitude"] - 36.7456) < 1e-4 and abs(pos["longitude"] + 3.8763) < 1e-4
    assert lib.approved(plain) is None
    page = places.list_map_bubbles(ctx, {"south": 30, "west": -10, "north": 40, "east": 0}, 8)
    assert sum(b["count"] for b in page["items"]) == 1


def test_copies_never_mix_their_coordinates(lib, ctx, tmp_path):
    pid = _imported(lib, tmp_path, "IMG_0003.JPG", (45.4371, 12.3326))
    _imported(lib, tmp_path, "IMG_0003 copy.JPG", (36.7456, -3.8763), kept=False, pid=pid)
    places.run_record_import_places(ctx, "s1")
    pos = lib.approved(pid)
    assert (round(pos["latitude"], 3), round(pos["longitude"], 3)) == (45.437, 12.333)     # the kept copy's


def test_the_archive_already_imported_is_placed_at_engine_start(lib, ctx, tmp_path):
    pid = _imported(lib, tmp_path, "IMG_0004.JPG", (43.3188, 11.3308))
    job = catch_up_camera_positions()
    assert job is not None
    runtime.jobs().wait(job, timeout=30)
    row = lib.db.query_one("SELECT state, result FROM Jobs WHERE id = ?", (job,))
    assert row["state"] == "succeeded" and json.loads(row["result"])["camera_positions"] == 1
    assert lib.approved(pid)["method"] == "camera"
    assert catch_up_camera_positions() is None          # nothing left: no job on the next start


def test_a_real_import_of_a_phone_photo_places_it(tmp_path, ctx):
    """The whole import, every module real: the archive's finish step hands the photo to places."""
    db = real_import.start(tmp_path / "real")
    try:
        card = tmp_path / "card"
        make_photo(card / "IMG_0005.JPG", seed="p", gps=(36.7456, -3.8763))
        make_photo(card / "IMG_0006.JPG", seed="q")
        ids = real_import.run(ctx, card)
        rows = {r["photo_id"]: r for r in db.query("SELECT * FROM PhotoGPS WHERE status = 'approved'")}
        assert set(rows) == {ids["IMG_0005.JPG"]} and rows[ids["IMG_0005.JPG"]]["method"] == "camera"
    finally:
        runtime.stop_engine()
