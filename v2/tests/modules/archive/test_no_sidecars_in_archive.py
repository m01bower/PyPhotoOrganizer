"""CC-058 (reversing CC-006's archive copies): no sidecar is ever written into the archive. Filing,
waiting for approval, refiling, moving and renaming photos leave only the photos there, and the
sidecar rows keep pointing where they were found."""
from __future__ import annotations

import hashlib
import os

import pytest

from core.archive import service as archive
from core.contracts.context import RequestContext
from core.db.connection import utc_now
from core.jobs import service as jobs
from core.shared import runtime
from core.shared.sidecars import INLINE_LIMIT

BIG = 5 * 1024 * 1024


@pytest.fixture
def ctx():
    return RequestContext.new("test")


def _sidecars(lib, sid, staging_id, photo):
    """What C1 records for a photo with a 5 MB .myb and a small .xmp beside it."""
    card = lib.roots.get("card") or lib.add_root("card", kind="source", position=None)
    big = photo.with_suffix(".myb")
    big.write_bytes(os.urandom(BIG))
    small = photo.with_suffix(".xmp")
    small.write_bytes(b"<x:xmpmeta xmlns:x='adobe:ns:meta/'/>")

    def add(c):
        c.execute("INSERT INTO Sidecars (session_id, staging_id, source_path, kind, link_strength, content, sha256, "
                  "size, read_timestamp, root_id, relative_path) VALUES (?,?,?,'myb','locked',NULL,?,?,?,?,?)",
                  (sid, staging_id, str(big), hashlib.sha256(big.read_bytes()).hexdigest(), BIG, utc_now(), card,
                   big.relative_to(lib.tmp / "card").as_posix()))
        data = small.read_bytes()
        c.execute("INSERT INTO Sidecars (session_id, staging_id, source_path, kind, link_strength, content, sha256, "
                  "size, read_timestamp) VALUES (?,?,?,'xmp','locked',?,?,?,?)",
                  (sid, staging_id, str(small), data, hashlib.sha256(data).hexdigest(), len(data), utc_now()))
    lib.db.write(add)
    return hashlib.sha256(big.read_bytes()).hexdigest(), small.read_bytes()


def _archive_files(lib):
    return sorted(p.suffix.lower() for p in (lib.tmp / "disk_a").rglob("*") if p.is_file())


def _unmoved(lib, staging_id):
    row = lib.db.query_one("SELECT * FROM Sidecars WHERE staging_id = ? AND kind = 'myb'", (staging_id,))
    assert row["root_id"] == lib.roots["card"] and row["relative_path"].endswith("IMG_1.myb")


def test_filing_and_moving_a_photo_never_writes_its_sidecars(lib, ctx):
    sid = lib.session("2024-07-01_090000")
    photo = lib.photo("Trip/IMG_1.JPG", taken="2019-06-14 10:00:00")
    s1, p1 = lib.stage(sid, photo)
    _sidecars(lib, sid, s1, photo)
    while archive.run_file_step(ctx, sid)["remaining"]:
        pass
    assert lib.staging(s1)["status"] == "Archived"
    assert _archive_files(lib) == [".jpg"]
    assert (lib.tmp / "card" / "Trip" / "IMG_1.myb").is_file()                  # the source is only read
    _unmoved(lib, s1)
    lib.db.write(lambda c: c.execute("UPDATE UniquePhotos SET create_datetime = '2019-06-20T08:30:00' "
                                     "WHERE photo_id = ?", (p1,)))
    assert archive.run_refile_photos(ctx, [p1])["changed"] == 1
    assert archive.run_move_archive_files(ctx, [{"photo_id": p1, "folder": "Old/June"}])["changed"] == 1
    archive.set_filename_template(ctx, "{day}_{original_name}")
    job = archive.start_rename_archive_files(ctx)
    assert runtime.jobs().wait(job) == "succeeded" and jobs.get_job(ctx, job)["result"]["changed"] == 1
    assert _archive_files(lib) == [".jpg"]
    _unmoved(lib, s1)
    assert lib.db.query_one("SELECT COUNT(*) FROM Sidecars WHERE length(content) > ?", (INLINE_LIMIT,))[0] == 0


def test_a_waiting_photo_has_no_sidecar_beside_it(lib, ctx):
    sid = lib.session("2024-07-01_090000", review=True)
    photo = lib.photo("IMG_1.JPG", seed="d")
    s1, p1 = lib.stage(sid, photo)
    _sidecars(lib, sid, s1, photo)
    while archive.run_file_step(ctx, sid)["remaining"]:
        pass
    assert lib.staging(s1)["status"] == "Queued" and _archive_files(lib) == [".jpg"]
    job = archive.approve_waiting_photos(ctx, [p1])
    assert runtime.jobs().wait(job) == "succeeded" and jobs.get_job(ctx, job)["result"]["changed"] == 1
    assert _archive_files(lib) == [".jpg"]
    _unmoved(lib, s1)


def test_a_changed_sidecar_does_not_stop_filing(lib, ctx):
    sid = lib.session("2024-07-01_090000")
    photo = lib.photo("IMG_1.JPG", seed="d")
    s1, _ = lib.stage(sid, photo)
    _sidecars(lib, sid, s1, photo)
    lib.db.write(lambda c: c.execute("UPDATE Sidecars SET sha256 = 'bad' WHERE kind = 'myb'"))
    progress = archive.run_file_step(ctx, sid)
    assert progress["failed"] == [] and lib.staging(s1)["status"] == "Archived"
    assert _archive_files(lib) == [".jpg"]
