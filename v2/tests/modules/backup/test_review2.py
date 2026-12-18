"""The second review's fixes, each on its own (D-45): history aged across a wrong clock, failed runs and the
lineage, change times on user-space file systems, a damaged old seal, the heartbeat's clock, the newest
snapshot's parts read at a bounded cost, and Windows (NTFS) targets."""
from __future__ import annotations

import errno
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.backup import _fs, _identity, _layout, _lock, _prune, _restore, _run, _target
from core.backup._fs import FS
from core.shared import storage
from tests.modules.backup.faults import FaultyFS, Invariants, Killed, flip_byte, kill_at, manifest_of
from tests.modules.backup.library import ARCHIVE, Lib, populate, sha

DAY = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
SETTINGS = {"keep_all_days": 7, "keep_daily_days": 30, "keep_monthly_months": 12}


@pytest.fixture
def setup(tmp_path):
    lib = Lib(tmp_path / "laptop")
    populate(lib, 12)
    server = tmp_path / "server"
    server.mkdir()
    yield lib, server, Invariants(server / _layout.FOLDER_NAME)
    lib.close()


def run_at(lib: Lib, server: Path, when: datetime | None = None, fs: FS | None = None,  # type: ignore[no-untyped-def]
           **settings):
    e = lib.env(server, fs, **settings)
    if when is not None:
        e.now = lambda: when
    return _run.run(e)


def _ref(sid: str, gen: int, made: datetime) -> _layout.SnapshotRef:
    return _layout.SnapshotRef("main", sid, gen, Path(sid), {"made": made.strftime("%Y-%m-%dT%H:%M:%SZ")}, False)


def _daily_then(jump_days: int, after: list[float]) -> list[_layout.SnapshotRef]:
    """60 daily snapshots, then a jump, then snapshots `after` days (fractions) past the jump; newest first."""
    snaps = [_ref(f"d{i}", i + 1, DAY + timedelta(days=i)) for i in range(60)]
    top = DAY + timedelta(days=59 + jump_days)
    snaps += [_ref(f"a{k}", 61 + k, top + timedelta(days=d)) for k, d in enumerate(after)]
    return list(reversed(snaps))


# -- 1. a wrong clock never ages the history --------------------------------------------------------------------

def test_a_new_stretch_after_a_jump_prunes_nothing_until_it_spans_a_week():
    dailies = _daily_then(1, [])                                  # the 60 daily snapshots alone
    before = _prune.keep_set(dailies, SETTINGS, DAY + timedelta(days=59), None)
    snaps = _daily_then(365, [0, 0.2, 0.4, 3])                    # four runs in three days on a wrong year
    keep = _prune.keep_set(snaps, SETTINGS, DAY + timedelta(days=59 + 365 + 3), None)
    assert before <= keep                                          # nothing pruned that was not pruned before
    assert {f"d{i}" for i in range(30, 60)} <= keep               # the daily history before the jump stays


def test_a_settled_stretch_keeps_every_month_before_the_jump():
    snaps = _daily_then(365, [i * 0.5 for i in range(20)])        # ten days of runs on the wrong year
    keep = _prune.keep_set(snaps, SETTINGS, DAY + timedelta(days=59 + 365 + 9.5), None)
    months = {s.checked["made"][:7] for s in snaps if s.snapshot_id in keep and s.snapshot_id.startswith("d")}
    assert months == {"2026-03", "2026-04"}                        # every month before the jump is still there
    assert sum(1 for s in snaps if s.snapshot_id in keep and s.snapshot_id.startswith("d")) >= 2


def test_backups_a_few_weeks_apart_still_age_as_they_are():
    snaps = [_ref(f"s{i}", 100 - i, DAY - timedelta(days=21 * i)) for i in range(40)]
    keep = _prune.keep_set(snaps, {"keep_all_days": 0, "keep_daily_days": 0, "keep_monthly_months": 3}, DAY, None)
    assert len(keep) < 20                                          # bounded, not everything kept


# -- 2. failed runs and the lineage -------------------------------------------------------------------------

def test_a_failed_run_takes_its_id_out_of_the_lineage_at_once(setup):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    before = _identity.identity(lib.db)
    full = FaultyFS(server)
    full.free = 0
    lib.import_photo()
    assert run_at(lib, server, fs=full)["outcome"] == "stopped"
    after = _identity.identity(lib.db)
    assert after.lineage == before.lineage and after.generation == before.generation + 1
    assert not lib.journal().get("unpublished")


def test_a_crash_after_the_bump_is_settled_by_the_next_run(setup):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    before = _identity.identity(lib.db).lineage
    lib.import_photo()
    _fs.set_point_hook(kill_at("db_snapshot_local"))
    try:
        with pytest.raises(Killed):
            run_at(lib, server)
    finally:
        _fs.set_point_hook(None)
    phantom = _identity.identity(lib.db).lineage[-1]
    assert phantom not in before and phantom in (lib.journal().get("unpublished") or {})
    time.sleep(1.2)                                                # the dead run's lock goes stale (FAST_LOCK)
    result = run_at(lib, server)
    assert result["outcome"] == "checked", result
    lineage = _identity.identity(lib.db).lineage
    assert phantom not in lineage and lineage[-1] == result["snapshot_id"] and lineage[:-1] == before


def test_a_crash_after_publishing_keeps_the_published_id(setup):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    lib.import_photo()
    _fs.set_point_hook(kill_at("snapshot_published"))
    try:
        with pytest.raises(Killed):
            run_at(lib, server)
    finally:
        _fs.set_point_hook(None)
    published = inv.snapshots()[0].snapshot_id
    time.sleep(1.2)
    assert run_at(lib, server)["outcome"] in ("checked", "nothing_new")
    assert published in _identity.identity(lib.db).lineage


def test_a_renamed_id_that_never_shows_stays_harmless(setup):
    """A run that renamed its snapshot into place and then failed, the snapshot never seen again (removed by
    hand): its ID stays in the lineage and the journal (one row), and later runs back up as usual."""
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    lib.import_photo()
    _fs.set_point_hook(kill_at("snapshot_published"))
    try:
        with pytest.raises(Killed):
            run_at(lib, server)
    finally:
        _fs.set_point_hook(None)
    gone = inv.snapshots()[0].snapshot_id
    __import__("shutil").rmtree(server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / gone)
    # The kill came after the journal was cleared for it; put back what a lagging share leaves behind.
    lib.journal().put("unpublished", {gone: {"target": lib.journal().get("target_id"), "renamed": True}})
    time.sleep(1.2)
    for _ in range(3):
        lib.import_photo()
        assert run_at(lib, server)["outcome"] == "checked"
    me = _identity.identity(lib.db)
    assert gone in me.lineage and list(lib.journal().get("unpublished")) == [gone]
    assert _identity.judge(me, "z", 99, [*me.lineage[:-4], "z"], {gone}) == "different_database"


# -- 3. change times that are only modified times ------------------------------------------------------------

def test_change_times_are_trusted_on_disks_and_ntfs_3g_only():
    assert _fs.ctime_is_real("ext4") and _fs.ctime_is_real("fuseblk") and _fs.ctime_is_real("ntfs3")
    assert not _fs.ctime_is_real("fuse.sshfs") and not _fs.ctime_is_real("fuse.rclone")


def test_disk_identity_tells_another_source(tmp_path):
    info = ("36 25 0:68 / {p} rw,relatime - fuse.rclone :local:/disks/a rw,user_id=1000\n").format(p=tmp_path)
    other = info.replace("/disks/a", "/disks/b")
    assert _fs.disk_identity(tmp_path, info) == _fs.disk_identity(tmp_path, info)
    assert _fs.disk_identity(tmp_path, info) != _fs.disk_identity(tmp_path, other)


def test_two_gvfs_shares_of_one_size_are_two_disks(tmp_path):
    """gvfs serves every share under one mount (source "gvfsd-fuse"): the folder's path inside it tells them."""
    a = tmp_path / "smb-share:server=nas,share=photos" / "backup"
    b = tmp_path / "smb-share:server=nas,share=old" / "backup"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    info = f"60 25 0:70 / {tmp_path} rw,nosuid,nodev,relatime - fuse.gvfsd-fuse gvfsd-fuse rw,user_id=1000\n"
    assert _fs.disk_identity(a, info) != _fs.disk_identity(b, info)
    assert _fs.disk_identity(a, info) == _fs.disk_identity(a, info)
    assert _fs.disk_identity(a, info)[2] == "smb-share:server=nas,share=photos/backup"


def test_on_a_user_space_file_system_a_new_disk_has_every_file_read_again(setup, monkeypatch):
    lib, server, inv = setup
    source = {"src": "host:/srv/a"}
    monkeypatch.setattr(_target, "mount_entry", lambda path, mountinfo=None: ("fuse.sshfs", source["src"], set()))
    monkeypatch.setattr(_target, "disk_identity", lambda path, mountinfo=None: ["fuse.sshfs", source["src"], 1])
    assert run_at(lib, server)["outcome"] == "checked"
    root = server / _layout.FOLDER_NAME
    t = _target.Target(FS(), root, lib.journal())
    t.target_id = lib.journal().get("target_id")
    t.listing()
    assert t.checked                                               # the same disk: what was read back counts
    source["src"] = "host:/srv/b"                                  # the folder copied to another disk
    t.listing()
    assert t.checked == {}
    assert lib.journal().checked_objects(t.target_id) == {}
    victim = sorted(p for p in (root / "objects").glob("*/*"))[-1]
    flip_byte(victim)
    result = run_at(lib, server)
    kinds = {p["kind"] for p in lib.journal().problems()}
    assert result.get("repaired") or "damaged_in_backup" in kinds, (result, kinds)


def test_change_times_equal_to_modified_times_everywhere_are_not_trusted(setup, monkeypatch):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    root = server / _layout.FOLDER_NAME
    t = _target.Target(FS(), root, lib.journal())
    t.target_id = lib.journal().get("target_id")
    real_scandir = FS.scandir

    class Entry:
        def __init__(self, e: os.DirEntry[str]):
            self._e, self.name, self.path = e, e.name, e.path

        def is_dir(self, follow_symlinks: bool = True) -> bool:
            return self._e.is_dir(follow_symlinks=follow_symlinks)

        def stat(self, follow_symlinks: bool = True) -> SimpleNamespace:
            st = self._e.stat(follow_symlinks=follow_symlinks)    # change time = modified time, as on sshfs
            return SimpleNamespace(st_size=st.st_size, st_mtime_ns=st.st_mtime_ns, st_ctime_ns=st.st_mtime_ns)
    monkeypatch.setattr(FS, "scandir", lambda self, p: [Entry(e) for e in real_scandir(self, p)])
    t.listing()
    first = lib.journal().get(f"disk:{t.target_id}")
    assert first is not None and t.checked == {}                   # the first sight of this disk: read again


# -- 4. a damaged old seal ----------------------------------------------------------------------------------

def _break_seal(server: Path, sid: str, part: str | None = "library.db") -> None:
    """Damage a snapshot's CHECKED.json, and (unless part is None) one of its parts too."""
    folder = server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / sid
    flip_byte(folder / "CHECKED.json")
    if part:
        flip_byte(folder / part)


def test_a_snapshot_whose_seal_alone_is_damaged_is_sealed_again(setup, capfd):
    lib, server, inv = setup
    first = run_at(lib, server, DAY)["snapshot_id"]
    folder = server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / first
    before = _layout.read_checked(FS(), folder)
    lib.import_photo()
    assert run_at(lib, server, DAY + timedelta(days=1))["outcome"] == "checked"
    _break_seal(server, first, part=None)
    lib.import_photo()
    result = run_at(lib, server, DAY + timedelta(days=2))
    assert result["outcome"] == "checked" and result.get("resealed") == [first]
    after = _layout.read_checked(FS(), folder)
    assert after is not None and after["sha256"] == before["sha256"] and after["lineage_tail"][-1] == first
    keys = {p["key"]: p for p in lib.journal().problems()}
    assert f"snapshot:main:{first}:resealed" in keys and f"snapshot:main:{first}:seal" not in keys
    assert "sealed again" in capfd.readouterr().err                # the engine log says so
    lib.import_photo()
    assert run_at(lib, server, DAY + timedelta(days=3))["outcome"] == "checked"
    assert f"snapshot:main:{first}:resealed" not in {p["key"] for p in lib.journal().problems()}


def test_a_damaged_snapshot_that_last_holds_a_file_is_never_removed(setup):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    gone = lib.current(3)["file_hash"]
    first = run_at(lib, server, DAY)["snapshot_id"]
    lib.delete(3)
    lib.purge(3)
    _break_seal(server, first)
    for i in range(1, _prune.KEEP_NEWEST + 6):
        lib.import_photo()
        assert run_at(lib, server, DAY + timedelta(days=i), deleted_grace_days=6)["outcome"] == "checked"
    assert (root / "lines" / "main" / "snapshots" / first).exists()
    assert _layout.object_path(root, gone).exists()


def test_a_damaged_snapshot_whose_list_cannot_be_read_is_removed_once_old(setup):
    lib, server, inv = setup
    first = run_at(lib, server, DAY)["snapshot_id"]
    _break_seal(server, first, part="files.json.gz")
    for i in range(1, _prune.KEEP_NEWEST + 3):
        lib.import_photo()
        assert run_at(lib, server, DAY + timedelta(days=i))["outcome"] == "checked"
    assert not (server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / first).exists()


def test_a_damaged_old_seal_is_reported_on_every_run_and_collect_carries_on(setup):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    gone = lib.current(3)["file_hash"]
    first = run_at(lib, server, DAY)["snapshot_id"]
    lib.delete(3)
    lib.purge(3)
    for i in range(1, 3):
        lib.import_photo()
        assert run_at(lib, server, DAY + timedelta(days=i), deleted_grace_days=6)["outcome"] == "checked"
    _break_seal(server, first)                                     # the only snapshot that lists the purged photo
    for i in range(3, 10):
        lib.import_photo()
        assert run_at(lib, server, DAY + timedelta(days=i), deleted_grace_days=6)["outcome"] == "checked"
        keys = {p["key"] for p in lib.journal().problems()}
        assert f"snapshot:main:{first}:seal" in keys
    assert _layout.object_path(root, gone).exists()                # it still lists it: kept


def test_collect_still_removes_files_no_snapshot_lists_while_a_seal_is_damaged(setup):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    first = run_at(lib, server, DAY)["snapshot_id"]
    gone = lib.current(3)["file_hash"]
    lib.delete(3)
    lib.purge(3)
    lib.import_photo()
    assert run_at(lib, server, DAY + timedelta(days=1), deleted_grace_days=6)["outcome"] == "checked"
    lib.import_photo()
    second = run_at(lib, server, DAY + timedelta(days=2), deleted_grace_days=6)["snapshot_id"]
    _break_seal(server, second)                                    # a seal of a snapshot without the photo
    shutil_rm = __import__("shutil").rmtree
    shutil_rm(root / "lines" / "main" / "snapshots" / first)       # the one that listed it is gone
    removed_on = None
    for i in range(3, 20):
        lib.import_photo()
        assert run_at(lib, server, DAY + timedelta(days=i), deleted_grace_days=6)["outcome"] == "checked"
        if removed_on is None and not _layout.object_path(root, gone).exists():
            removed_on = i
    assert removed_on is not None                                  # collect did not stop for good


def test_a_reported_damaged_snapshot_older_than_the_newest_ten_is_removed(setup):
    lib, server, inv = setup
    first = run_at(lib, server, DAY)["snapshot_id"]
    _break_seal(server, first)
    folder = server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / first
    for i in range(1, _prune.KEEP_NEWEST + 3):
        lib.import_photo()
        assert run_at(lib, server, DAY + timedelta(days=i))["outcome"] == "checked"
    assert not folder.exists()
    keys = {p["key"] for p in lib.journal().problems()}
    assert f"snapshot:main:{first}:seal" not in keys               # gone, so no longer reported


def test_a_damaged_snapshot_within_the_newest_ten_stays(setup):
    lib, server, inv = setup
    first = run_at(lib, server, DAY)["snapshot_id"]
    _break_seal(server, first)
    for i in range(1, 4):
        lib.import_photo()
        assert run_at(lib, server, DAY + timedelta(days=i))["outcome"] == "checked"
    assert (server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / first).exists()


@pytest.mark.parametrize("field, value", [("library_id", "another-library"), ("line", "line-elsewhere")])
def test_a_snapshot_folder_of_another_library_or_line_is_never_sealed(setup, field, value):
    lib, server, inv = setup
    run_at(lib, server, DAY)
    lib.import_photo()
    sid = run_at(lib, server, DAY + timedelta(days=1))["snapshot_id"]
    folder = server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / sid
    meta = _layout.read_sealed(FS(), folder / "snapshot.json")
    meta[field] = value                                            # copied in by hand from elsewhere
    (folder / "snapshot.json").write_bytes(_layout.sealed(meta))
    flip_byte(folder / "CHECKED.json")
    lib.import_photo()
    result = run_at(lib, server, DAY + timedelta(days=2))
    assert sid not in (result.get("resealed") or [])
    assert _layout.read_checked(FS(), folder) is None
    assert f"snapshot:main:{sid}:seal" in {p["key"] for p in lib.journal().problems()}


# -- the heartbeat's clock ---------------------------------------------------------------------------------

def test_the_heartbeat_clock_counts_suspend():
    if hasattr(time, "CLOCK_BOOTTIME"):
        a = time.clock_gettime(time.CLOCK_BOOTTIME)
        b = _lock.awake_clock()
        assert 0 <= b - a < 1.0


def test_a_run_woken_from_suspend_stops_before_changing_anything(tmp_path, monkeypatch):
    lib = Lib(tmp_path / "laptop")
    try:
        root = tmp_path / "server"
        root.mkdir()
        lk = _lock.Lock(FS(), root, lib.journal(), "m1", "lib", heartbeat=60.0, stale=600.0)
        lk.acquire()
        try:
            lk.held()
            now = _lock.awake_clock()
            monkeypatch.setattr(_lock, "awake_clock", lambda: now + 3600)    # an hour asleep
            with pytest.raises(_lock.LockLost):
                lk.held()
        finally:
            lk.release()
    finally:
        lib.close()


# -- the newest snapshot's parts --------------------------------------------------------------------------

class Counting(FS):
    def __init__(self) -> None:
        super().__init__()
        self.hashed: list[str] = []

    def hash_file(self, path: Path, *, fresh: bool = False):  # type: ignore[no-untyped-def]
        self.hashed.append(Path(path).name)
        return super().hash_file(path, fresh=fresh)


def test_the_database_copy_is_read_whole_once_a_day_and_its_size_every_run(setup):
    lib, server, inv = setup
    assert run_at(lib, server, DAY)["outcome"] == "checked"
    fs = Counting()
    assert run_at(lib, server, DAY + timedelta(hours=1), fs=fs)["outcome"] == "nothing_new"
    assert "library.db" not in fs.hashed and "files.json.gz" in fs.hashed
    fs = Counting()
    assert run_at(lib, server, DAY + timedelta(days=1, hours=1), fs=fs)["outcome"] == "nothing_new"
    assert "library.db" in fs.hashed


def test_a_cut_short_database_copy_is_found_on_the_next_run(setup):
    lib, server, inv = setup
    first = run_at(lib, server, DAY)["snapshot_id"]
    db = server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / first / "library.db"
    with open(db, "r+b") as f:
        f.truncate(db.stat().st_size - 4096)
    result = run_at(lib, server, DAY + timedelta(minutes=5))
    assert result["outcome"] == "checked" and result["snapshot_id"] != first
    assert any(p["kind"] == "damaged_in_backup" for p in lib.journal().problems())


def test_a_flipped_byte_in_the_database_copy_is_found_within_a_day(setup):
    lib, server, inv = setup
    first = run_at(lib, server, DAY)["snapshot_id"]
    flip_byte(server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / first / "library.db")
    result = run_at(lib, server, DAY + timedelta(days=1, minutes=1))
    assert result["outcome"] == "checked" and result["snapshot_id"] != first


# -- Windows (NTFS) targets ------------------------------------------------------------------------------

DEVICE_NAMES = ("2015/01/CON.jpg", "2015/01/nul.txt", "2015/01/com1.tar.gz", "2015/01/Console.jpg", "2015/01/a:b.jpg")
NTFS_DIR = os.environ.get("PYPHOTO_TEST_NTFS_DIR")


def _both_restores(lib: Lib, server: Path, inv: Invariants, dest: Path) -> tuple[set[str], set[str]]:
    for rel in DEVICE_NAMES:
        lib.import_photo(rel=rel)
    assert run_at(lib, server)["outcome"] == "checked"
    path = server / _layout.FOLDER_NAME / "restore_without_the_app.py"
    done = subprocess.run([sys.executable, "-I", str(path), str(server), str(dest / "s")], capture_output=True,
                          text=True, timeout=300)
    assert done.returncode == 0 and "every checksum matches" in done.stdout, done.stdout + done.stderr
    by_script = {p.name for p in (dest / "s" / "files").rglob("*") if p.is_file()}
    out = _restore.restore(FS(), server / _layout.FOLDER_NAME, inv.latest().snapshot_id, dest / "a",
                           storage.machine_id(), lambda d, t, m: None, lambda: False)
    assert out["hashes_match"] and not out["failed"], out
    in_app = {p.name for p in (dest / "a" / "files").rglob("*") if p.is_file()}
    return by_script, in_app


def test_both_restores_keep_the_names_where_the_disk_takes_them(setup, tmp_path):
    lib, server, inv = setup
    by_script, in_app = _both_restores(lib, server, inv, tmp_path)
    want = {"CON.jpg", "nul.txt", "com1.tar.gz", "Console.jpg", "a:b.jpg"}
    assert want <= by_script and want <= in_app, (by_script, in_app)


@pytest.mark.skipif(not NTFS_DIR, reason="set PYPHOTO_TEST_NTFS_DIR to a folder on a scratch ntfs-3g mount")
def test_both_restores_onto_ntfs_give_refused_names_safe_ones(setup, tmp_path):
    lib, server, inv = setup
    base = Path(str(NTFS_DIR)) / f"review2-{os.getpid()}"
    base.mkdir()
    try:
        by_script, in_app = _both_restores(lib, server, inv, base)
        want = {"_CON.jpg", "_nul.txt", "_com1.tar.gz", "Console.jpg", "a_b.jpg"}
        assert want <= by_script and want <= in_app, (by_script, in_app)
    finally:
        __import__("shutil").rmtree(base, ignore_errors=True)


def test_a_damaged_database_copy_names_the_previous_backup(setup, tmp_path):
    from core.contracts.errors import ServiceError
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    older = run_at(lib, server, DAY)["snapshot_id"]
    lib.import_photo()
    newest = run_at(lib, server, DAY + timedelta(days=1))["snapshot_id"]
    flip_byte(root / "lines" / "main" / "snapshots" / newest / "library.db")
    with pytest.raises(ServiceError) as caught:
        _restore.restore(FS(), root, newest, tmp_path / "r", storage.machine_id(), lambda d, t, m: None,
                         lambda: False)
    err = caught.value
    assert "is damaged, so that backup cannot be restored. Choose the previous backup, made " in err.message
    assert err.details["previous"]["snapshot_id"] == older and err.details["reason"] == "database_damaged"
    out = _restore.restore(FS(), root, older, tmp_path / "r2", storage.machine_id(), lambda d, t, m: None,
                           lambda: False)
    assert out["hashes_match"] and out["counts_match"], out
    with pytest.raises(ServiceError) as caught:
        flip_byte(root / "lines" / "main" / "snapshots" / older / "library.db")
        _restore.restore(FS(), root, older, tmp_path / "r3", storage.machine_id(), lambda d, t, m: None,
                         lambda: False)
    assert caught.value.details["previous"] is None and "no earlier backup" in caught.value.message


def test_a_full_destination_is_not_called_a_damaged_backup(setup, tmp_path, monkeypatch):
    from core.contracts.errors import ServiceError
    lib, server, inv = setup
    sid = run_at(lib, server)["snapshot_id"]
    real_open = open

    def full(path, mode="r", *a, **k):  # type: ignore[no-untyped-def]
        if "x" in mode and str(path).startswith(str(tmp_path / "r")):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_open(path, mode, *a, **k)
    monkeypatch.setattr("builtins.open", full)
    with pytest.raises(ServiceError) as caught:
        _restore.restore(FS(), server / _layout.FOLDER_NAME, sid, tmp_path / "r", storage.machine_id(),
                         lambda d, t, m: None, lambda: False)
    err = caught.value
    assert err.details["reason"] == "destination_failed" and "damaged" not in err.message
    assert err.message.startswith(f"Couldn't write the restored library to {tmp_path / 'r'}: No space left on device.")
    assert "The backup itself is fine" in err.message


def test_a_copy_that_reads_back_different_at_the_destination_is_not_the_backups_fault(setup, tmp_path,
                                                                                      monkeypatch):
    from core.contracts.errors import ServiceError
    lib, server, inv = setup
    sid = run_at(lib, server)["snapshot_id"]
    real = FS.hash_file

    def lies(self, path, *, fresh=False):  # type: ignore[no-untyped-def]
        got = real(self, path, fresh=fresh)
        return ("0" * 64, got[1]) if str(path).startswith(str(tmp_path / "r")) else got
    monkeypatch.setattr(FS, "hash_file", lies)
    with pytest.raises(ServiceError) as caught:
        _restore.restore(FS(), server / _layout.FOLDER_NAME, sid, tmp_path / "r", storage.machine_id(),
                         lambda d, t, m: None, lambda: False)
    assert caught.value.details["reason"] == "destination_failed"
    assert "read back different" in caught.value.message and "damaged" not in caught.value.message


class _ReadFails(FS):
    def __init__(self, code: int):
        super().__init__()
        self.code = code

    def open_read(self, path: Path):  # type: ignore[no-untyped-def]
        if Path(path).name == "library.db":
            raise OSError(self.code, os.strerror(self.code), str(path))
        return super().open_read(path)


@pytest.mark.parametrize("code", [errno.ENOTCONN, errno.ENODEV, errno.ESTALE, errno.EHOSTDOWN, errno.ETIMEDOUT])
def test_a_backup_share_that_drops_away_says_reconnect(setup, tmp_path, code):
    from core.contracts.errors import ServiceError
    lib, server, inv = setup
    sid = run_at(lib, server)["snapshot_id"]
    with pytest.raises(ServiceError) as caught:
        _restore.restore(_ReadFails(code), server / _layout.FOLDER_NAME, sid, tmp_path / "r", storage.machine_id(),
                         lambda d, t, m: None, lambda: False)
    err = caught.value
    assert err.details["reason"] == "backup_unreachable" and "damaged" not in err.message
    assert err.message == f"The backup folder {server} can't be reached right now. Reconnect it and restore again."


def test_a_backup_folder_that_is_gone_says_reconnect(setup, tmp_path):
    from core.contracts.errors import ServiceError
    lib, server, inv = setup
    sid = run_at(lib, server)["snapshot_id"]
    root = server / _layout.FOLDER_NAME
    root.rename(tmp_path / "unplugged")
    with pytest.raises(ServiceError) as caught:
        _restore.restore(FS(), root, sid, tmp_path / "r", storage.machine_id(), lambda d, t, m: None, lambda: False)
    assert caught.value.details["reason"] == "backup_unreachable"


def test_a_missing_database_copy_in_a_reachable_backup_is_damaged(setup, tmp_path):
    from core.contracts.errors import ServiceError
    lib, server, inv = setup
    run_at(lib, server)
    lib.import_photo()
    sid = run_at(lib, server)["snapshot_id"]
    (server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / sid / "library.db").unlink()
    with pytest.raises(ServiceError) as caught:
        _restore.restore(FS(), server / _layout.FOLDER_NAME, sid, tmp_path / "r", storage.machine_id(),
                         lambda d, t, m: None, lambda: False)
    assert caught.value.details["reason"] == "database_damaged"


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EROFS])
def test_a_root_folder_that_cannot_be_made_is_the_destinations_trouble(setup, tmp_path, monkeypatch, code):
    from core.contracts.errors import ServiceError
    lib, server, inv = setup
    sid = run_at(lib, server)["snapshot_id"]
    real = Path.mkdir

    def refuse(self, *a, **k):  # type: ignore[no-untyped-def]
        if self.parent == tmp_path / "r" / "files":
            raise OSError(code, os.strerror(code), str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "mkdir", refuse)
    with pytest.raises(ServiceError) as caught:
        _restore.restore(FS(), server / _layout.FOLDER_NAME, sid, tmp_path / "r", storage.machine_id(),
                         lambda d, t, m: None, lambda: False)
    err = caught.value
    assert err.details["reason"] == "destination_failed" and os.strerror(code) in err.message
    assert "The backup itself is fine" in err.message


def test_an_old_backup_gets_the_newer_restore_script(setup):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    path = server / _layout.FOLDER_NAME / "restore_without_the_app.py"
    path.write_text("# an older version\n")
    assert run_at(lib, server)["outcome"] == "nothing_new"
    assert path.read_bytes() == (Path(_run.__file__).with_name("restore_without_the_app.py")).read_bytes()


def _info(point: Path, fstype: str, options: str) -> str:
    return f"40 25 259:5 / {point} {options} shared:1 - {fstype} /dev/nvme0n1p3 {options},blksize=4096\n"


@pytest.mark.parametrize("fstype, options, read_only", [
    ("fuseblk", "ro,nosuid,nodev,relatime", True), ("ntfs3", "ro,relatime", True), ("ntfs", "ro", True),
    ("fuseblk", "rw,nosuid,nodev,relatime", False), ("ext4", "ro,relatime", False)])
def test_a_read_only_windows_disk_is_told_apart(tmp_path, fstype, options, read_only):
    assert _fs.windows_read_only(tmp_path, _info(tmp_path, fstype, options)) is read_only


def test_a_read_only_windows_disk_gets_the_windows_words_not_permissions(setup, monkeypatch):
    lib, server, inv = setup

    class ReadOnly(FaultyFS):
        def create_new(self, path: Path):  # type: ignore[no-untyped-def]
            raise OSError(errno.EROFS, "Read-only file system")
    monkeypatch.setattr(_run, "windows_read_only", lambda path, mountinfo=None: True)
    result = run_at(lib, server, fs=ReadOnly(server))
    assert result["outcome"] == "stopped"
    [p] = [p for p in lib.journal().problems() if p["kind"] == "folder_read_only"]
    assert p["words"] == "Windows was not fully shut down (hibernated or Fast Startup)."
    assert p["what_to_do"] == "Shut Windows down fully or turn off Fast Startup, then reconnect."
    assert "permission" not in (p["words"] + p["what_to_do"]).lower()


@pytest.mark.parametrize("files, system", [
    (["Windows/System32/x.dll"], True), (["pagefile.sys"], True), (["windows/system32/x.dll"], True),
    (["Windows/x.txt"], False), (["photos/a.jpg"], False)])
def test_a_windows_system_partition_is_recognised(tmp_path, files, system):
    for rel in files:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(b"x")
    info = _info(tmp_path, "fuseblk", "rw,relatime")
    assert _fs.windows_system_partition(tmp_path / "backup", info) is system
    assert _fs.windows_system_partition(tmp_path, _info(tmp_path, "ext4", "rw")) is False


def test_a_windows_system_partition_warns_and_does_not_block(setup, monkeypatch):
    lib, server, inv = setup
    monkeypatch.setattr(_target, "windows_system_partition", lambda path, mountinfo=None: True)
    assert run_at(lib, server)["outcome"] == "checked"
    warnings = lib.journal().get("warnings")
    assert any("theft, fire or the laptop dying" in w for w in warnings)
    assert any("Fast Startup" in w for w in warnings)
    assert any("Reset this PC" in w for w in warnings)
    assert manifest_of(inv.latest()) == lib.truth()


def test_sha_helper_is_used():                                     # keeps the shared helpers imported here honest
    assert sha(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" and ARCHIVE
