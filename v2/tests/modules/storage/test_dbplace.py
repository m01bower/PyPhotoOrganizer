"""CC-059: the database goes in a visible folder the operator chooses (by default <base>/Database), never
inside a photo folder, on a network share, a disk that can be unplugged or a sync app's folder; the
pointer file names it at every start and a move is a checked copy made at the next start."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.shared import fakes, runtime
from core.storage import _dbplace, _setup
from core.storage import service as storage

NAMES = {"archive": "PhotoVault", "video": "VideoVault", "prior_revision": "PhotoRevisions",
         "delete_vault": "DeletedVault"}


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def config(tmp_path, monkeypatch) -> Path:
    """This computer's settings folder, in the test's folder; the database found by the desktop app."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv(_dbplace.SOURCE_ENV, "default")
    monkeypatch.setattr(_dbplace, "_removable", lambda p: False)
    return tmp_path / "config" / "PyPhotoOrganizer"


@pytest.fixture
def engine(tmp_path, config):
    fakes.reset()
    config.mkdir(parents=True, exist_ok=True)
    db = create_database(config / "PyPhotoOrganizer.pyphoto.db")
    runtime.start_engine(db, standins=set())
    _dbplace.restart_requested.clear()
    yield db
    runtime.stop_engine()
    _dbplace.restart_requested.clear()


def _four(base: Path) -> list[dict]:
    return [{"kind": k, "name": n, "path": str(base / n)} for k, n in NAMES.items()]


def test_the_default_is_a_visible_database_folder_beside_the_base_folder(engine, ctx, tmp_path):
    s = storage.get_setup(ctx, str(tmp_path / "Base"))
    db = s["database"]
    assert db["suggested"] == str(tmp_path / "Base-DB")                            # never inside the base folder
    assert db["path"] == str(engine.path.resolve()) and db["can_move"] is True and db["why_not"] is None
    assert not any(part.startswith(".") for part in Path(db["suggested"]).relative_to(tmp_path).parts)
    c = storage.preview_database_place(ctx, db["suggested"], [f["path"] for f in _four(tmp_path / "Base")])
    assert c["problem"] is None and c["path"] == str(tmp_path / "Base-DB" / _dbplace.DB_NAME)
    assert not (tmp_path / "Base").exists() and not (tmp_path / "Base-DB").exists()  # looking makes nothing
    inside = storage.preview_database_place(ctx, str(tmp_path / "Base" / "Database"),
                                            [f["path"] for f in _four(tmp_path / "Base")])
    assert inside["problem"] is None                     # in the base folder but no photo folder: allowed                                        # looking makes nothing


def test_never_inside_a_photo_folder(engine, ctx, tmp_path):
    base = tmp_path / "Base"
    chosen = [f["path"] for f in _four(base)]
    for inside in (base / "PhotoVault", base / "DeletedVault" / "db", base / "VideoVault" / "a" / "b"):
        c = storage.preview_database_place(ctx, str(inside), chosen)
        assert c["problem"] == ("The database can't go inside a photo folder: cleaning, moving or syncing photos "
                                "could damage it")
    storage.set_up_folders(ctx, _four(base), [])                                  # recorded folders count too
    assert storage.preview_database_place(ctx, str(base / "PhotoRevisions" / "x"))["problem"] == _dbplace.IN_PHOTOS
    e = pytest.raises(ServiceError, storage.set_database_place, ctx, str(base / "PhotoVault" / "db")).value
    assert e.code is ErrorCode.INVALID_INPUT and "photo folder" in e.message
    assert _dbplace.read_pointer() == {} and not _dbplace.restart_requested.is_set()


def test_never_on_a_network_share_an_unpluggable_disk_or_a_sync_folder(engine, ctx, tmp_path, monkeypatch):
    assert storage.preview_database_place(ctx, "//server/share/Database")["problem"] == _dbplace.ON_NETWORK
    monkeypatch.setattr(_setup, "_mounts", lambda: [(str(tmp_path / "nas"), "nfs4"), ("/", "ext4")])
    assert storage.preview_database_place(ctx, str(tmp_path / "nas" / "Database"))["problem"] == _dbplace.ON_NETWORK
    assert storage.preview_database_place(ctx, str(tmp_path / "Dropbox" / "Database"))["problem"] == _dbplace.IN_SYNC
    assert storage.preview_database_place(ctx, str(tmp_path / "Mylio" / "Database"))["problem"] == _dbplace.IN_SYNC
    monkeypatch.setattr(_dbplace, "_removable", lambda p: "usb" in str(p))
    assert storage.preview_database_place(ctx, str(tmp_path / "usb" / "Database"))["problem"] == _dbplace.UNPLUGGABLE
    assert pytest.raises(ServiceError, storage.preview_database_place, ctx, "relative").value.code \
        is ErrorCode.INVALID_INPUT
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / _dbplace.DB_NAME).write_bytes(b"x")
    assert "already there" in storage.preview_database_place(ctx, str(tmp_path / "taken"))["problem"]


def _fake_sys(tmp_path: Path, monkeypatch) -> Path:
    """A fake /sys/dev/block and udev data: 259:3 an internal NVMe partition, 8:17 a USB disk's partition,
    8:33 a SATA disk udev says is on USB, 179:1 a card reader's removable disk, 8:1 an internal SATA disk."""
    sys_root = tmp_path / "sys"
    block = sys_root / "dev" / "block"
    block.mkdir(parents=True)
    udev = tmp_path / "udev"
    udev.mkdir()
    pci = sys_root / "devices" / "pci0000:00"
    disks = {
        "259:3": (pci / "0000:00:1d.0" / "nvme" / "nvme0" / "nvme0n1" / "nvme0n1p3", "0"),
        "8:17": (pci / "0000:00:14.0" / "usb2" / "2-1" / "2-1:1.0" / "host6" / "block" / "sdb" / "sdb1", "0"),
        "8:33": (pci / "0000:00:17.0" / "ata3" / "host2" / "block" / "sdc" / "sdc1", "0"),
        "179:1": (pci / "0000:00:1e.0" / "mmc_host" / "mmc0" / "block" / "mmcblk0" / "mmcblk0p1", "1"),
        "8:1": (pci / "0000:00:17.0" / "ata1" / "host0" / "block" / "sda" / "sda1", "0"),
    }
    for key, (part, flag) in disks.items():
        part.mkdir(parents=True)
        (part.parent / "removable").write_text(flag + "\n")
        (block / key).symlink_to(part)
    (udev / "b8:33").write_text("S:disk/by-id/usb-Some_Disk\nE:ID_BUS=usb\nE:ID_TYPE=disk\n")
    (udev / "b8:1").write_text("E:ID_BUS=ata\n")
    monkeypatch.setattr(_dbplace, "SYS_BLOCK", block)
    monkeypatch.setattr(_dbplace, "UDEV_DATA", udev)
    return block


def test_unpluggable_is_decided_by_the_device_not_the_mount_path(monkeypatch, tmp_path):
    _fake_sys(tmp_path, monkeypatch)
    assert _dbplace._unpluggable_device(259, 3) is False             # internal NVMe, even under /media
    assert _dbplace._unpluggable_device(8, 1) is False               # internal SATA
    assert _dbplace._unpluggable_device(8, 17) is True               # through a USB bus
    assert _dbplace._unpluggable_device(8, 33) is True               # udev: ID_BUS=usb
    assert _dbplace._unpluggable_device(179, 1) is True              # the removable flag
    assert _dbplace._unpluggable_device(0, 52) is None               # no device found (btrfs, dm): not refused
    folder = Path("/media/you/Windows-SSD/PyPhotoOrganizer-DB")       # an internal disk mounted under /media
    for dev, want in ((os.makedev(259, 3), False), (os.makedev(8, 17), True), (os.makedev(0, 52), None)):
        monkeypatch.setattr(_dbplace, "_device", lambda p, dev=dev: dev)
        assert _dbplace._removable(folder) is want
    monkeypatch.setattr(_dbplace, "_device", lambda p: None)
    assert _dbplace._removable(folder) is None


def test_a_disk_formatted_for_windows_is_refused_for_the_database_on_linux(engine, ctx, tmp_path, monkeypatch):
    mounts = [(str(tmp_path / "win"), "fuseblk"), (str(tmp_path / "ext"), "ntfs3"), (str(tmp_path / "stick"), "vfat"),
              (str(tmp_path / "card"), "exfat"), (str(tmp_path / "x"), "xfs"), (str(tmp_path / "b"), "btrfs"),
              ("/", "ext4")]
    monkeypatch.setattr(_setup, "_mounts", lambda: sorted(mounts, key=lambda m: len(m[0]), reverse=True))
    monkeypatch.setattr(_dbplace.sys, "platform", "linux")
    for name in ("win", "ext", "stick", "card"):
        assert storage.preview_database_place(ctx, str(tmp_path / name / "PyPhotoOrganizer-DB"))["problem"] == (
            "The database needs a Linux disk. This disk is formatted for Windows, so Windows starting up could "
            "damage the database. Choose a folder on this computer's Linux disk")
    for name in ("x", "b"):
        assert storage.preview_database_place(ctx, str(tmp_path / name / "PyPhotoOrganizer-DB"))["problem"] is None
    assert storage.preview_database_place(ctx, str(tmp_path / "PyPhotoOrganizer-DB"))["problem"] is None  # ext4
    photos = [{"kind": k, "name": n, "path": str(tmp_path / "win" / "Base" / n)} for k, n in NAMES.items()]
    assert all(c["problem"] is None for c in storage.preview_setup(ctx, photos))   # photos may go on NTFS
    monkeypatch.setattr(_dbplace.sys, "platform", "win32")                         # native there: fine
    assert _dbplace._windows_disk(tmp_path / "win" / "PyPhotoOrganizer-DB") is False


def test_a_usb_disk_is_refused_for_the_database_with_the_reason(engine, ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(_dbplace, "_removable", lambda p: True)
    assert storage.preview_database_place(ctx, str(tmp_path / "x"))["problem"] == (
        "This disk can be unplugged; the database must stay on a disk inside this computer")
    monkeypatch.setattr(_dbplace, "_removable", lambda p: None)                   # unknown: allowed
    assert storage.preview_database_place(ctx, str(tmp_path / "x"))["problem"] is None


def test_moving_writes_the_pointer_and_asks_for_a_restart(engine, ctx, tmp_path):
    target = tmp_path / "Base" / "Database"
    r = storage.set_database_place(ctx, str(target))
    assert r == {"path": str(target / _dbplace.DB_NAME), "restarting": True}
    assert target.is_dir() and list(target.iterdir()) == []                         # made and checked, nothing else
    assert _dbplace.read_pointer() == {"database": str(target / _dbplace.DB_NAME), "move_from": str(engine.path.resolve())}
    assert _dbplace.restart_requested.is_set()
    assert engine.query_one("SELECT field FROM ChangeLog WHERE target_type = 'setting' AND target_id = 'database'")[0] \
        == "place"
    _dbplace.restart_requested.clear()
    assert storage.set_database_place(ctx, str(engine.path.resolve().parent))["restarting"] is False   # where it is


def test_a_database_opened_by_name_stays_where_it_is(engine, ctx, tmp_path, monkeypatch):
    monkeypatch.setenv(_dbplace.SOURCE_ENV, "given")
    assert storage.get_setup(ctx)["database"]["can_move"] is False
    assert pytest.raises(ServiceError, storage.set_database_place, ctx, str(tmp_path / "D")).value.code \
        is ErrorCode.PRECONDITION_FAILED
    monkeypatch.delenv(_dbplace.SOURCE_ENV)
    assert storage.get_setup(ctx)["database"]["can_move"] is False


# -- at the next start ----------------------------------------------------------------------------


def _library(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    create_database(path).close()
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE TestMarker (v TEXT)")
        c.execute("INSERT INTO TestMarker VALUES ('kept')")


def test_the_pointer_is_read_and_the_move_finished_at_start(config, tmp_path):
    old = config / _dbplace.DB_NAME
    _library(old)
    (old.with_name(old.name + ".backup")).mkdir()
    new = tmp_path / "Base" / "Database" / _dbplace.DB_NAME
    _dbplace.write_pointer({"database": str(new), "move_from": str(old)})
    assert _dbplace.finish_move(new) == new
    with sqlite3.connect(new) as c:
        assert c.execute("SELECT v FROM TestMarker").fetchall() == [("kept",)]
    assert not old.exists() and old.with_name(old.name + ".moved").exists()
    assert new.with_name(new.name + ".backup").is_dir()                       # the backup journal follows it
    assert json.loads(_dbplace.pointer_path().read_text()) == {"database": str(new)}
    assert _dbplace.finish_move(new) == new                                    # nothing left to do


def test_a_failed_copy_leaves_the_database_where_it_was_and_says_so(config, tmp_path, monkeypatch):
    old = config / _dbplace.DB_NAME
    _library(old)
    new = tmp_path / "Base" / "Database" / _dbplace.DB_NAME
    _dbplace.write_pointer({"database": str(new), "move_from": str(old)})
    real = sqlite3.connect

    def broken(target, *a, **kw):  # type: ignore[no-untyped-def]
        if str(target).endswith(".part"):
            raise sqlite3.OperationalError("disk I/O error")
        return real(target, *a, **kw)
    monkeypatch.setattr(_dbplace.sqlite3, "connect", broken)
    with pytest.raises(_dbplace.MoveFailed) as e:
        _dbplace.finish_move(new)
    assert "could not be moved" in str(e.value) and str(old) in str(e.value)
    assert old.exists() and not new.exists() and not new.with_name(new.name + ".part").exists()
    assert _dbplace.read_pointer() == {"database": str(old)}


def test_another_pointer_or_none_changes_nothing(config, tmp_path):
    db = tmp_path / "given.db"
    assert _dbplace.finish_move(db) == db
    _dbplace.write_pointer({"database": str(tmp_path / "other.db"), "move_from": str(tmp_path / "x.db")})
    assert _dbplace.finish_move(db) == db
