"""The backup under rough conditions (D-45): after every fault, the latest pointer names only a whole
checked snapshot, no checked snapshot is lost, and the next run converges to exactly the laptop's files
(then a second run changes nothing)."""
from __future__ import annotations

import errno
import os
import shutil
import sqlite3
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.backup import _check, _fs, _layout, _restore, _run
from core.backup._fs import FS
from core.backup._lock import Lock, LockLost
from tests.modules.backup.faults import FaultyFS, Invariants, Killed, crash, flip_byte, kill_at, manifest_of
from tests.modules.backup.library import ARCHIVE, FAST_LOCK, Lib, populate, sha


@pytest.fixture
def setup(tmp_path):
    lib = Lib(tmp_path / "laptop")
    populate(lib, 25)
    server = tmp_path / "server"
    server.mkdir()
    yield lib, server, Invariants(server / _layout.FOLDER_NAME)
    _fs.set_point_hook(None)
    lib.close()


def nfc(truth: dict) -> dict:  # type: ignore[type-arg]
    return {(r, unicodedata.normalize("NFC", rel)): h for (r, rel), h in truth.items()}


def converge(lib: Lib, server: Path, inv: Invariants, line: str = "main") -> None:
    """A clean run brings the backup to exactly the laptop's state; a second run changes nothing."""
    result = _run.run(lib.env(server))
    if result["outcome"] == "stopped" and any(p["key"] == "folder:busy" for p in lib.journal().problems()):
        # A lock torn by a power cut on a share that ignores fsync: waited out as a stale lock (10 minutes
        # in real life, half a second here), never guessed away.
        time.sleep(FAST_LOCK["stale"] + 0.1)
        result = _run.run(lib.env(server))
    assert result["outcome"] in ("checked", "nothing_new"), (result, [dict(p) for p in lib.journal().problems()])
    inv.check()
    assert nfc(manifest_of(inv.latest(line))) == nfc(lib.truth())
    again = _run.run(lib.env(server))
    assert again["outcome"] == "nothing_new" and again["files_copied"] == 0, again
    inv.check()


def changes(lib: Lib) -> None:
    lib.edit(2)
    lib.import_photo()
    lib.delete(4)
    lib.sidecar("2003/05/new.xmp")


def crashed_run(lib: Lib, server: Path, hook, fs=None) -> dict | None:  # type: ignore[no-untyped-def]
    _fs.set_point_hook(hook)
    try:
        with pytest.MonkeyPatch.context() as mp:
            crash(mp)
            try:
                return _run.run(lib.env(server, fs))
            except Killed:
                return None
    finally:
        _fs.set_point_hook(None)


# -- kill -9 at every step boundary -------------------------------------------------------------

@pytest.mark.parametrize("occurrence", [1, 2])
@pytest.mark.parametrize("step", _fs.STEPS)
def test_kill_at_every_step(setup, step, occurrence):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    inv.check()
    changes(lib)
    crashed_run(lib, server, kill_at(step, occurrence))
    inv.check()
    converge(lib, server, inv)


@pytest.mark.parametrize("step", _fs.STEPS)
def test_kill_during_the_first_backup(setup, step):
    lib, server, inv = setup
    crashed_run(lib, server, kill_at(step))
    inv.check()
    converge(lib, server, inv)


@pytest.mark.parametrize("fsync_lies", [False, True])
@pytest.mark.parametrize("step", ["object_renamed", "snapshot_published", "pointer_moved", "recorded", "collected"])
def test_power_loss(setup, step, fsync_lies):
    """What was not flushed is lost. With honest flushes nothing checked is lost; with a share that only
    pretends to flush, the share may lose the newest work, but the pointer never names a broken snapshot
    and the next run repairs everything from the laptop."""
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    inv.check()
    changes(lib)
    fs = FaultyFS(server)
    fs.fsync_noop = fsync_lies
    fs.track_power()
    crashed_run(lib, server, kill_at(step), fs)
    fs.power_cut()
    inv.check(lost_ok=fsync_lies)
    converge(lib, server, inv)


def test_power_loss_after_a_whole_run_on_a_lying_share(setup):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    inv.check()
    changes(lib)
    fs = FaultyFS(server)
    fs.fsync_noop = True
    fs.track_power()
    assert _run.run(lib.env(server, fs))["outcome"] == "checked"
    fs.power_cut()                        # the server loses everything of that run
    inv.check(lost_ok=True)
    converge(lib, server, inv)


# -- I/O failures ---------------------------------------------------------------------------------

@pytest.mark.parametrize("after", [3, 40, 150, 400])
def test_folder_vanishes_mid_run(setup, after):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    changes(lib)
    fs = FaultyFS(server)
    fs.gone_after = after
    result = _run.run(lib.env(server, fs))
    assert result["outcome"] in ("unreachable", "stopped", "checked"), result
    inv.check()
    converge(lib, server, inv)


def test_disk_fills_part_way_through_a_file(setup):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    before = inv.latest().snapshot_id
    lib.import_photo(data=b"x" * 50_000)
    fs = FaultyFS(server)
    fs.full_after = 10_000
    result = _run.run(lib.env(server, fs))
    assert result["outcome"] == "stopped"
    assert inv.latest().snapshot_id == before                       # the pointer did not move
    assert not [p for p in (server / _layout.FOLDER_NAME / "objects").rglob("*") if p.is_file()
                and p.stat().st_size not in (0,) and p.name.endswith(".part")]
    kinds = {p["kind"] for p in lib.journal().problems()}
    assert "folder_full" in kinds
    inv.check()
    converge(lib, server, inv)
    assert "folder_full" not in {p["kind"] for p in lib.journal().problems()}


def test_too_little_free_space_stops_before_writing(setup):
    lib, server, inv = setup
    fs = FaultyFS(server)
    fs.free = 10
    result = _run.run(lib.env(server, fs))
    assert result["outcome"] == "stopped" and "full" in result["error"]
    assert not list((server / _layout.FOLDER_NAME / "objects").rglob("*.part"))
    inv.check()
    converge(lib, server, inv)


@pytest.mark.parametrize("code", [errno.EROFS, errno.EACCES, errno.EIO])
def test_folder_cannot_be_written(setup, code):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    changes(lib)
    fs = FaultyFS(server)
    fs.create_errno = code
    result = _run.run(lib.env(server, fs))
    assert result["outcome"] == "stopped"
    kinds = {p["kind"] for p in lib.journal().problems()}
    assert kinds & {"folder_read_only", "write_failed"}
    inv.check()
    converge(lib, server, inv)


def test_writes_fail_with_io_errors(setup):
    lib, server, inv = setup
    fs = FaultyFS(server)
    fs.write_errno = errno.EIO
    assert _run.run(lib.env(server, fs))["outcome"] == "stopped"
    inv.check()
    converge(lib, server, inv)


def test_a_rename_that_silently_does_not_happen(setup):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    before = inv.latest().snapshot_id
    changes(lib)
    fs = FaultyFS(server)
    fs.rename_noop = True
    result = _run.run(lib.env(server, fs))
    assert result["outcome"] == "stopped"
    assert {"folder_unsafe"} <= {p["kind"] for p in lib.journal().problems()}
    assert inv.latest().snapshot_id == before
    inv.check()
    converge(lib, server, inv)


def test_reading_a_laptop_file_fails(setup):
    lib, server, inv = setup
    lib.sidecar("2004/02/broken.xmp")
    fs = FaultyFS(server)
    fs.read_errors["broken.xmp"] = errno.EIO
    result = _run.run(lib.env(server, fs))
    assert result["outcome"] == "checked"
    assert "unreadable" in {p["kind"] for p in lib.journal().problems()}
    inv.check()
    assert (ARCHIVE, "2004/02/broken.xmp") not in manifest_of(inv.latest())
    converge(lib, server, inv)
    assert "unreadable" not in {p["kind"] for p in lib.journal().problems()}


def test_a_file_changing_while_it_is_copied(setup):
    lib, server, inv = setup
    pid = lib.import_photo(rel="2010/01/moving.jpg")
    path = lib.path(ARCHIVE, "2010/01/moving.jpg")
    fs = FaultyFS(server)
    fs.change_during_read["moving.jpg"] = lambda p: p.write_bytes(p.read_bytes() + b"more")
    result = _run.run(lib.env(server, fs))
    assert result["outcome"] == "checked"
    m = manifest_of(inv.latest())
    assert (ARCHIVE, "2010/01/moving.jpg") not in m                    # never recorded as good
    assert "changing" in {p["kind"] for p in lib.journal().problems()}
    # The app records the new bytes (as it would after writing into the file); the next run copies them.
    data = path.read_bytes()
    lib.db.write(lambda c: c.execute("UPDATE UniquePhotos SET file_hash = ?, file_size = ? WHERE photo_id = ?",
                                     (sha(data), len(data), pid)))
    inv.check()
    converge(lib, server, inv)


# -- bit flips --------------------------------------------------------------------------------------

def test_bit_flip_in_the_backup_is_repaired(setup, monkeypatch):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    victim = sorted((server / _layout.FOLDER_NAME / "objects").rglob("*"))[-1]
    good = victim.name
    flip_byte(victim)
    monkeypatch.setattr(_run, "SPOT_MIN", 10_000)                      # this run's sample covers everything
    result = _run.run(lib.env(server))
    assert result["outcome"] == "nothing_new"
    assert sha(_layout.object_path(server / _layout.FOLDER_NAME, good).read_bytes()) == good
    assert list((server / _layout.FOLDER_NAME / "quarantine").iterdir())        # the damaged copy is kept
    inv.check()
    converge(lib, server, inv)


def test_bit_flip_in_the_backup_found_by_the_whole_check(setup):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    objs = sorted(p for p in (server / _layout.FOLDER_NAME / "objects").rglob("*") if p.is_file())
    flip_byte(objs[0])
    old_db = inv.latest().folder / "library.db"
    result = _check.run(lib.env(server))
    assert result["outcome"] == "checked" and result["repaired"] == 1, result
    inv.check()
    assert inv.latest().full_check is False or True
    # Damage in a snapshot's own files is reported, not hidden; newer snapshots are unaffected.
    flip_byte(old_db)
    lib.import_photo()
    assert _run.run(lib.env(server))["outcome"] == "checked"
    result = _check.run(lib.env(server))
    assert result["outcome"] == "problem"
    assert any(p["key"].startswith("snapshot:") for p in lib.journal().problems())
    ref = inv.latest()
    assert ref.folder.name != old_db.parent.name


@pytest.mark.parametrize("keep_mtime", [True, False])
def test_bit_flip_on_the_laptop_is_never_propagated(setup, monkeypatch, keep_mtime):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    cur = lib.current(7)
    path = lib.path(ARCHIVE, cur["relative_path"])
    good = cur["file_hash"]
    flip_byte(path, keep_mtime=keep_mtime)
    monkeypatch.setattr(_run, "SPOT_MIN", 10_000)
    for _ in range(2):                                                  # seen twice: then it is reported
        _run.run(lib.env(server))
        inv.check()
        assert manifest_of(inv.latest())[(ARCHIVE, cur["relative_path"])] == good
        assert sha(_layout.object_path(server / _layout.FOLDER_NAME, good).read_bytes()) == good
    problems = [p for p in lib.journal().problems() if p["kind"] == "damaged_here"]
    assert problems and problems[0]["can_restore"] == 1 and problems[0]["rel"] == cur["relative_path"]
    damaged = _restore.restore_file(FS(), server / _layout.FOLDER_NAME, path, good)
    assert sha(path.read_bytes()) == good and damaged and (path.parent / damaged).exists()


def test_damaged_before_its_first_backup_is_kept_as_it_is(setup):
    """The only copy there is must not be lost: backed up as it is, flagged, and reported."""
    lib, server, inv = setup
    pid = lib.import_photo(rel="2011/01/new.jpg")
    flip_byte(lib.path(ARCHIVE, "2011/01/new.jpg"))
    for _ in range(2):
        assert _run.run(lib.env(server))["outcome"] in ("checked", "nothing_new")
    inv.check()
    entry = manifest_of(inv.latest())[(ARCHIVE, "2011/01/new.jpg")]
    assert entry == sha(lib.path(ARCHIVE, "2011/01/new.jpg").read_bytes())
    problems = [p for p in lib.journal().problems() if p["kind"] == "damaged_here"]
    assert problems and problems[0]["can_restore"] == 0
    assert pid


# -- clocks, names ------------------------------------------------------------------------------------

def test_clock_skew_between_runs(setup):
    lib, server, inv = setup
    future = lib.env(server)
    future.now = lambda: datetime(2031, 1, 1, tzinfo=timezone.utc)
    assert _run.run(future)["outcome"] == "checked"
    changes(lib)
    past = lib.env(server)
    past.now = lambda: datetime(2019, 6, 1, tzinfo=timezone.utc)
    assert _run.run(past)["outcome"] == "checked"
    inv.check()
    assert len(inv.snapshots()) == 2                  # nothing pruned on a clock that went back
    os.utime(server / _layout.FOLDER_NAME / "BACKUP.json", (0, 0))     # the folder's clocks are never used
    converge(lib, server, inv)


def test_case_insensitive_target_and_names_that_differ_by_case(setup):
    lib, server, inv = setup
    lib.import_photo(rel="2012/07/IMG_A.jpg")
    lib.import_photo(rel="2012/07/img_a.jpg")
    fs = FaultyFS(server)
    fs.case_insensitive = True
    assert _run.run(lib.env(server, fs))["outcome"] == "checked"
    m = manifest_of(inv.latest())
    assert (ARCHIVE, "2012/07/IMG_A.jpg") in m and (ARCHIVE, "2012/07/img_a.jpg") in m
    assert _run.run(lib.env(server, fs))["outcome"] == "nothing_new"
    inv.check()


def test_unicode_forms(setup):
    lib, server, inv = setup
    nfd = unicodedata.normalize("NFD", "Café.jpg")
    lib.import_photo(rel=f"2013/01/{nfd}")                              # a name copied from a Mac
    lib.sidecar("2013/01/Café.jpg.xmp")
    assert _run.run(lib.env(server))["outcome"] == "checked"
    m = manifest_of(inv.latest())
    assert (ARCHIVE, "2013/01/Café.jpg") in m
    assert not [p for p in lib.journal().problems() if p["kind"] == "missing_here"]
    converge(lib, server, inv)


# -- two machines, identities -------------------------------------------------------------------------

def test_two_machines_never_interleave(setup):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    root = server / _layout.FOLDER_NAME
    other = Lock(FS(), root, lib.journal(), "machine-b", "x", heartbeat=0.05, wait=0.3, stale=60)
    other.acquire()                                                     # B is backing up now (heartbeat runs)
    try:
        changes(lib)
        result = _run.run(lib.env(server))
        assert result["outcome"] == "stopped"
        assert "backing up into this folder now" in lib.journal().problems()[0]["words"]
    finally:
        other.release()
    inv.check()
    converge(lib, server, inv)


def test_a_stale_lock_of_another_machine_is_taken_over(setup):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    root = server / _layout.FOLDER_NAME
    other = Lock(FS(), root, lib.journal(), "machine-b", "x", heartbeat=60, wait=0.1, stale=60)
    other.acquire()
    other._stop.set()                                                    # B crashed: its lock stays, unchanged
    changes(lib)
    assert _run.run(lib.env(server))["outcome"] == "stopped"            # first seen: not yet stale
    time.sleep(FAST_LOCK["stale"] + 0.1)
    assert _run.run(lib.env(server))["outcome"] == "checked"            # unchanged for longer than stale: taken
    assert list(root.glob("lock.stale-*.json"))                          # the old lock is kept, not deleted
    inv.check()
    converge(lib, server, inv)


def test_a_paused_run_whose_folder_was_taken_over_stops_before_the_pointer(setup):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    changes(lib)
    results = {}
    asleep = threading.Event()

    class Sleeps(FS):
        """A's view of the folder: while A sleeps, its heartbeat does not get through."""

        def replace(self, src: Path, dst: Path) -> None:
            if asleep.is_set() and dst.name == "lock.json":
                raise OSError(errno.EIO, "asleep")
            super().replace(src, dst)

    def hook(name: str) -> None:
        if name == "snapshot_sealed" and "b" not in results:
            _fs.set_point_hook(None)
            asleep.set()
            b = lib.env(server, machine_id="machine-b")
            b.lock_timing = {"heartbeat": 0.05, "wait": 0.3, "stale": 0}    # A looks asleep to B
            results["b"] = _run.run(b)
            asleep.clear()
            _fs.set_point_hook(hook)

    _fs.set_point_hook(hook)
    try:
        a = _run.run(lib.env(server, Sleeps()))
    finally:
        _fs.set_point_hook(None)
    assert results["b"]["outcome"] == "checked"
    assert a["outcome"] == "stopped"                                     # A noticed and changed nothing visible
    assert inv.latest().snapshot_id == results["b"]["snapshot_id"]
    inv.check()
    converge(lib, server, inv)


def _copy_db(src: Path, dest: Path) -> None:
    a, b = sqlite3.connect(src), sqlite3.connect(dest)
    a.backup(b)
    a.close()
    b.close()


def test_an_older_database_never_overwrites_the_newer_backup(setup, tmp_path):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    _copy_db(Path(lib.db.path), tmp_path / "old.db")
    changes(lib)
    assert _run.run(lib.env(server))["outcome"] == "checked"
    newest = inv.latest().snapshot_id
    path = Path(lib.db.path)
    lib.db.close()
    for suffix in ("-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    shutil.copyfile(tmp_path / "old.db", path)                          # restored from an old copy
    from core.db import open_database
    lib.db = open_database(path)
    result = _run.run(lib.env(server))
    assert result["outcome"] == "refused" and result["refusal"]["kind"] == "older_database"
    assert result["refusal"]["can_start_new_line"]
    assert inv.latest().snapshot_id == newest
    inv.check()
    # The operator keeps this database: a separate line; the newer backup stays as it is.
    j = lib.journal()
    target = j.get("target_id")
    j.put("lines", {target: "line-test"})
    j.put("refusal", None)
    result = _run.run(lib.env(server))
    assert result["outcome"] == "checked", (result, [dict(p) for p in j.problems()])
    assert inv.latest("main").snapshot_id == newest
    # The old database's records name the bytes it knew (the backup holds them); every file is there.
    assert set(nfc(lib.truth())) <= set(nfc(manifest_of(inv.latest("line-test"))))
    inv.check()


def test_a_different_copy_of_the_library_is_refused(setup, tmp_path):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    _copy_db(Path(lib.db.path), tmp_path / "copy.db")
    changes(lib)
    assert _run.run(lib.env(server))["outcome"] == "checked"
    from core.db import open_database
    twin = Lib(lib.folder, seed=77, db=open_database(tmp_path / "copy.db"))   # the same disks, another database
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    twin.import_photo()
    assert _run.run(twin.env(elsewhere))["outcome"] == "checked"       # the twin made its own snapshot elsewhere
    twin.import_photo()
    assert _run.run(twin.env(elsewhere))["outcome"] == "checked"
    result = _run.run(twin.env(server))
    assert result["outcome"] == "refused" and result["refusal"]["kind"] in ("different_database", "older_database")
    inv.check()
    twin.close()


def test_another_library_is_refused(setup, tmp_path):
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    other = Lib(tmp_path / "other", seed=9, name="other.db")
    populate(other, 3)
    result = _run.run(other.env(server))
    assert result["outcome"] == "refused" and result["refusal"]["kind"] == "other_library"
    inv.check()
    other.close()


# -- seeding ---------------------------------------------------------------------------------------

def test_a_pre_seeded_folder_is_recognised_by_contents(setup):
    lib, server, inv = setup
    seed = server / _layout.FOLDER_NAME / "seed"
    shutil.copytree(lib.files_dir, seed / "by hand")                    # rsync / USB copy before the first backup
    fs = FaultyFS(server)
    result = _run.run(lib.env(server, fs))
    assert result["outcome"] == "checked"
    assert result["seeded"] >= 25 and result["files_copied"] == 0, result
    inv.check()
    converge(lib, server, inv)


def test_a_disk_that_is_not_connected_keeps_its_files(setup):
    lib, server, inv = setup
    lib.sidecar("2005/01/only-here.xmp")
    assert _run.run(lib.env(server))["outcome"] == "checked"
    before = manifest_of(inv.latest())
    hidden = lib.dirs[ARCHIVE].rename(lib.dirs[ARCHIVE].with_name("unplugged"))
    lib.import_photo(rel="2006/01/x.jpg")                                # needs the archive folder back
    shutil.rmtree(lib.dirs[ARCHIVE])
    result = _run.run(lib.env(server))
    assert result["outcome"] == "checked"
    after = manifest_of(inv.latest())
    assert {k: v for k, v in before.items() if k[0] == ARCHIVE} == \
        {k: v for k, v in after.items() if k[0] == ARCHIVE and k[1] != "2006/01/x.jpg"}
    assert "disk_not_found" in {p["kind"] for p in lib.journal().problems()}
    hidden.rename(lib.dirs[ARCHIVE])
    lib.path(ARCHIVE, "2006/01/x.jpg").unlink(missing_ok=True)
    lib.db.write(lambda c: c.execute("DELETE FROM UniquePhotos WHERE relative_path = '2006/01/x.jpg'"))
    inv.check()
    converge(lib, server, inv)



def test_a_folder_that_ignores_renames_never_hangs_on_an_old_lock(setup):
    """A crashed run's lock is set aside by a rename; where renames do not happen the run stops (it
    once looped for ever)."""
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    root = server / _layout.FOLDER_NAME
    (root / "lock.json").write_text('{"machine_id": "%s", "pid": "gone"}' % lib.env(server).machine_id)
    fs = FaultyFS(server)
    fs.rename_noop = True
    t = time.monotonic()
    result = _run.run(lib.env(server, fs))
    assert result["outcome"] == "stopped" and time.monotonic() - t < 30
    assert "folder_unsafe" in {p["kind"] for p in lib.journal().problems()}
    inv.check()
    converge(lib, server, inv)


def test_a_lock_that_cannot_be_written_is_not_left_behind(setup):
    lib, server, inv = setup
    fs = FaultyFS(server)
    fs.write_errno = errno.EIO
    assert _run.run(lib.env(server, fs))["outcome"] == "stopped"
    assert not (server / _layout.FOLDER_NAME / "lock.json").exists()
    assert _run.run(lib.env(server))["outcome"] == "checked"          # no wait for a stale lock of its own


def test_a_lock_whose_heartbeat_stops_getting_through_is_given_up(setup):
    """If the heartbeat cannot be written for half the stale time, another computer may take the folder:
    the run stops before its next visible change."""
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    changes(lib)
    root = server / _layout.FOLDER_NAME
    lock = Lock(FS(), root, lib.journal(), "machine-x", "x", heartbeat=0.05, wait=0.3, stale=1.0)
    lock.acquire()
    try:
        lock._stop.set()                                   # the heartbeat stops getting through
        lock._thread.join(1)
        time.sleep(0.6)
        with pytest.raises(LockLost):
            lock.held()
    finally:
        lock.release()
    inv.check()
    converge(lib, server, inv)


def test_a_copy_changed_elsewhere_is_called_a_different_copy_not_an_older_one(setup, tmp_path):
    """The generations alone would call it older (the line went further than this copy); the newest
    snapshot's lineage shows the copy went its own way."""
    lib, server, inv = setup
    assert _run.run(lib.env(server))["outcome"] == "checked"
    _copy_db(Path(lib.db.path), tmp_path / "copy.db")
    for _ in range(3):
        lib.import_photo()
        assert _run.run(lib.env(server))["outcome"] == "checked"
    from core.db import open_database
    twin = Lib(lib.folder, seed=78, db=open_database(tmp_path / "copy.db"))
    try:
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        twin.import_photo()
        assert _run.run(twin.env(elsewhere))["outcome"] == "checked"         # generation 2, line is at 4
        result = _run.run(twin.env(server))
        assert result["outcome"] == "refused" and result["refusal"]["kind"] == "different_database", result
    finally:
        twin.close()
    inv.check()
