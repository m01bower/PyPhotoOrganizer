"""CC-006: a sidecar over the inline limit is filed beside its photo, checked like a photo, and moves
with it; a small one stays in the database."""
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


def _big_row(lib, staging_id):
    return lib.db.query_one("SELECT * FROM Sidecars WHERE staging_id = ? AND kind = 'myb'", (staging_id,))


def _photo_rel(lib, pid):
    return lib.db.query_one("SELECT relative_path FROM UniquePhotos WHERE photo_id = ? ORDER BY rowid DESC",
                            (pid,))[0]


def _beside(lib, staging_id, pid, expect_hash):
    row = _big_row(lib, staging_id)
    photo = _photo_rel(lib, pid)
    assert row["content"] is None and row["root_id"] == lib.roots["disk_a"]
    assert row["relative_path"] == photo.rsplit(".", 1)[0] + ".myb"
    assert hashlib.sha256(lib.path("disk_a", row["relative_path"]).read_bytes()).hexdigest() == expect_hash
    return row["relative_path"]


def _no_big_content(lib):
    assert lib.db.query_one("SELECT COUNT(*) FROM Sidecars WHERE length(content) > ?", (INLINE_LIMIT,))[0] == 0


def test_large_sidecar_filed_beside_photo_and_moves_with_it(lib, ctx):
    sid = lib.session("2024-07-01_090000")
    photo = lib.photo("Trip/IMG_1.JPG", taken="2019-06-14 10:00:00")
    s1, p1 = lib.stage(sid, photo)
    big_hash, small = _sidecars(lib, sid, s1, photo)
    while archive.run_file_step(ctx, sid)["remaining"]:
        pass
    assert lib.staging(s1)["status"] == "Archived"
    first = _beside(lib, s1, p1, big_hash)
    assert first == "2019/06/14/2019-06-14-100000.myb"
    assert (lib.tmp / "card" / "Trip" / "IMG_1.myb").is_file()                  # the source is only read
    xmp = lib.db.query_one("SELECT content, root_id FROM Sidecars WHERE staging_id = ? AND kind = 'xmp'", (s1,))
    assert bytes(xmp["content"]) == small and xmp["root_id"] is None             # small: in the database
    _no_big_content(lib)

    lib.db.write(lambda c: c.execute("UPDATE UniquePhotos SET create_datetime = '2019-06-20T08:30:00' "
                                     "WHERE photo_id = ?", (p1,)))
    assert archive.run_refile_photos(ctx, [p1])["changed"] == 1                  # refile after a date fix
    second = _beside(lib, s1, p1, big_hash)
    assert second == "2019/06/20/2019-06-20-083000.myb" and not lib.path("disk_a", first).exists()

    assert archive.run_move_archive_files(ctx, [{"photo_id": p1, "folder": "Old/June"}])["changed"] == 1
    third = _beside(lib, s1, p1, big_hash)
    assert third.startswith("Old/June/") and not lib.path("disk_a", second).exists()

    archive.set_filename_template(ctx, "{day}_{original_name}")
    job = archive.start_rename_archive_files(ctx)
    assert runtime.jobs().wait(job) == "succeeded" and jobs.get_job(ctx, job)["result"]["changed"] == 1
    assert _beside(lib, s1, p1, big_hash) == "Old/June/20_IMG_1.myb"


def test_large_sidecar_waits_in_staging_then_moves_on_approval(lib, ctx):
    sid = lib.session("2024-07-01_090000", review=True)
    photo = lib.photo("IMG_1.JPG", seed="d")
    s1, p1 = lib.stage(sid, photo)
    big_hash, _ = _sidecars(lib, sid, s1, photo)
    while archive.run_file_step(ctx, sid)["remaining"]:
        pass
    staged = lib.staging(s1)["staging_relative_path"]
    row = _big_row(lib, s1)
    assert row["relative_path"] == staged.rsplit(".", 1)[0] + ".myb" and row["content"] is None
    assert hashlib.sha256(lib.path("disk_a", row["relative_path"]).read_bytes()).hexdigest() == big_hash
    job = archive.approve_waiting_photos(ctx, [p1])
    assert runtime.jobs().wait(job) == "succeeded" and jobs.get_job(ctx, job)["result"]["changed"] == 1
    assert _beside(lib, s1, p1, big_hash) == "2019/06/14/2019-06-14-100000.myb"
    assert not lib.path("disk_a", row["relative_path"]).exists()
    _no_big_content(lib)


def test_a_bad_sidecar_copy_leaves_nothing_behind(lib, ctx):
    sid = lib.session("2024-07-01_090000")
    photo = lib.photo("IMG_1.JPG", seed="d")
    s1, _ = lib.stage(sid, photo)
    _sidecars(lib, sid, s1, photo)
    lib.db.write(lambda c: c.execute("UPDATE Sidecars SET sha256 = 'bad' WHERE kind = 'myb'"))
    progress = archive.run_file_step(ctx, sid)
    assert [f["code"] for f in progress["failed"]] == ["EXTERNAL_FAILED"]
    assert lib.staging(s1)["step"] == "failed"
    assert [p for p in (lib.tmp / "disk_a").rglob("*") if p.is_file()] == []    # neither photo nor sidecar
