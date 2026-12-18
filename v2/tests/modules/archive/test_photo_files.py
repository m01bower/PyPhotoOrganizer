"""Where a photo's original and archive copy are, for opening them in the system viewer (CC-056).
Read only: the files and the database are the same afterwards."""
from __future__ import annotations

import shutil

import pytest

from core.archive import service as archive
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now

from .conftest import sha


@pytest.fixture
def ctx():
    return RequestContext.new("import")


def _filed(lib, ctx, name="IMG_1.JPG"):
    sid = lib.session("2024-07-01_090000")
    source = lib.photo(f"DCIM/{name}", taken="2019-06-14 10:00:00")
    _, pid = lib.stage(sid, source)
    while archive.run_file_step(ctx, sid)["remaining"]:
        pass
    return source, pid


def _snapshot(lib):
    rows = lib.db.query("SELECT * FROM UniquePhotos ORDER BY rowid")
    return [tuple(r) for r in rows], sorted(p for p in lib.tmp.rglob("*") if p.is_file() and p.suffix != ".db"
                                            and "-wal" not in p.name and "-shm" not in p.name)


def test_an_archived_photo_and_its_original(lib, ctx):
    source, pid = _filed(lib, ctx)
    before = _snapshot(lib), sha(source)
    files = archive.get_photo_files(ctx, pid)
    assert files["copy_place"] == "archive"
    assert files["original"] == {"path": str(source), "folder": str(source.parent), "exists": True, "root": None,
                                 "disk_name": None}
    copy = files["copy"]
    assert copy["exists"] and copy["disk_name"] == "disk_a" and copy["root"] == str(lib.tmp / "disk_a")
    assert copy["path"] == str(lib.path("disk_a", "2019/06/14/2019-06-14-100000.jpg"))
    assert copy["folder"] == str(lib.tmp / "disk_a" / "2019" / "06" / "14")
    assert (_snapshot(lib), sha(source)) == before                       # nothing written, moved or made


def test_a_missing_original_and_copy_say_so(lib, ctx):
    source, pid = _filed(lib, ctx)
    source.unlink()
    files = archive.get_photo_files(ctx, pid)
    assert files["original"]["path"] == str(source) and files["original"]["exists"] is False
    assert files["original"]["folder"] == str(source.parent)
    copy = files["copy"]
    shutil.move(copy["path"], copy["path"] + ".gone")
    after = archive.get_photo_files(ctx, pid)["copy"]
    assert after["path"] == copy["path"] and after["exists"] is False


def test_a_folder_named_like_the_file_is_not_a_file(lib, ctx):
    source, pid = _filed(lib, ctx)
    source.unlink()
    source.mkdir()
    assert archive.get_photo_files(ctx, pid)["original"]["exists"] is False


def test_an_archive_disk_this_computer_does_not_know(lib, ctx):
    _, pid = _filed(lib, ctx)
    lib.db.write(lambda c: c.execute("DELETE FROM RootLocations WHERE root_id = ?", (lib.roots["disk_a"],)))
    copy = archive.get_photo_files(ctx, pid)["copy"]
    assert copy == {"path": None, "folder": None, "exists": False, "root": None, "disk_name": "disk_a"}


def test_the_original_through_its_source_disk(lib, ctx):
    """The source's disk known to this computer at another place: the original is found there (CC-002)."""
    source, pid = _filed(lib, ctx)
    card = lib.add_root("card_now", kind="source", position=None)
    moved = lib.tmp / "card_now" / "DCIM" / source.name
    moved.parent.mkdir(parents=True)
    shutil.copy2(source, moved)
    source.unlink()
    lib.db.write(lambda c: c.execute("UPDATE ImportStaging SET source_root_id = ?, source_relative_path = ? "
                                     "WHERE photo_id = ?", (card, f"DCIM/{source.name}", pid)))
    assert archive.get_photo_files(ctx, pid)["original"]["path"] == str(moved)


def test_a_photo_in_the_delete_vault_names_its_vault_copy(lib, ctx):
    _, pid = _filed(lib, ctx)
    vault = lib.add_root("vault", kind="delete_vault", position=None)
    copy = archive.get_photo_files(ctx, pid)["copy"]["path"]
    target = lib.tmp / "vault" / "0001_IMG_1.jpg"
    shutil.move(copy, target)
    file_hash = lib.db.query_one("SELECT file_hash FROM UniquePhotos WHERE photo_id = ?", (pid,))[0]
    lib.db.write(lambda c: c.execute(
        "INSERT INTO DeletedFiles (file_hash, deletion_timestamp, photo_id, is_restored, vault_root_id, "
        "relative_vault_path) VALUES (?, ?, ?, 0, ?, '0001_IMG_1.jpg')", (file_hash, utc_now(), pid, vault)))
    files = archive.get_photo_files(ctx, pid)
    assert files["copy_place"] == "vault"
    assert files["copy"] == {"path": str(target), "folder": str(target.parent), "exists": True,
                             "root": str(lib.tmp / "vault"), "disk_name": "vault"}
    lib.db.write(lambda c: c.execute("UPDATE DeletedFiles SET purged_timestamp = ? WHERE photo_id = ?",
                                     (utc_now(), pid)))
    with pytest.raises(ServiceError) as e:
        archive.get_photo_files(ctx, pid)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_a_photo_waiting_for_approval_names_its_staging_copy(lib, ctx):
    sid = lib.session("2024-07-02_090000", review=True)
    source = lib.photo("DCIM/IMG_2.JPG", taken="2019-06-15 10:00:00")
    _, pid = lib.stage(sid, source)
    while archive.run_file_step(ctx, sid)["remaining"]:
        pass
    files = archive.get_photo_files(ctx, pid)
    assert files["copy_place"] == "waiting" and files["copy"]["exists"]
    assert files["copy"]["path"].startswith(str(lib.tmp / "disk_a"))
    assert files["original"]["path"] == str(source) and files["original"]["exists"]


def test_unknown_photos(lib, ctx):
    for bad in (999, "1", True):
        with pytest.raises(ServiceError) as e:
            archive.get_photo_files(ctx, bad)
        assert e.value.code is ErrorCode.NOT_FOUND
