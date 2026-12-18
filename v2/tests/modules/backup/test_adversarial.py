"""An independent reviewer's attempts to break the backup (D-45).

Each test is one concrete attack. Those that once reproduced a fault found in review were marked
xfail(strict=True); each fault is fixed and its marker removed, so every attack here must pass.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.backup import _check, _layout, _prune, _restore, _run
from core.backup._fs import FS
from core.backup._journal import Journal
from core.backup._lock import Lock
from core.db import open_database
from core.db.connection import _upgrade_4_to_5
from core.shared import storage
from tests.db.test_upgrade_v4 import NEW, _as_schema_3, _as_schema_4, _at
from tests.modules.backup.faults import FaultyFS, Invariants, flip_byte, manifest_of
from tests.modules.backup.library import ARCHIVE, Lib, populate, sha

V2 = Path(__file__).resolve().parents[3]
NOTHING = (lambda d, t, m: None, lambda: False)


@pytest.fixture
def setup(tmp_path):
    lib = Lib(tmp_path / "laptop")
    populate(lib, 25)
    server = tmp_path / "server"
    server.mkdir()
    yield lib, server, Invariants(server / _layout.FOLDER_NAME)
    lib.close()


def run_at(lib: Lib, server: Path, when: datetime | None = None, fs: FS | None = None, **settings):  # type: ignore[no-untyped-def]
    e = lib.env(server, fs, **settings)
    if when is not None:
        e.now = lambda: when
    return _run.run(e)


def swap_database(lib: Lib, source: Path) -> None:
    """Put another database file where the library's database is (a restore from an old copy)."""
    path = Path(lib.db.path)
    lib.close()
    for suffix in ("-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    shutil.copyfile(source, path)
    lib.db = open_database(path)


def copy_db(src: Path, dest: Path) -> None:
    a, b = sqlite3.connect(src), sqlite3.connect(dest)
    a.backup(b)
    a.close()
    b.close()


def script(server: Path, dest: Path, *extra: str) -> subprocess.CompletedProcess:  # type: ignore[type-arg]
    path = server / _layout.FOLDER_NAME / "restore_without_the_app.py"
    return subprocess.run([sys.executable, "-I", str(path), str(server), str(dest), *extra], capture_output=True,
                          text=True, timeout=300)


# -- clocks -----------------------------------------------------------------------------------------

def test_a_clock_jump_forward_never_wipes_the_history(setup):
    lib, server, inv = setup
    day = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
    for i in range(10):                                  # ten daily backups, each with a new photo
        lib.import_photo()
        assert run_at(lib, server, day + timedelta(days=i))["outcome"] == "checked"
    assert len(inv.snapshots()) == 10
    lib.import_photo()
    assert run_at(lib, server, day + timedelta(days=5 * 365))["outcome"] == "checked"   # the clock is wrong
    # Ten days of history (each a different database) must not vanish because of one wrong clock.
    assert len(inv.snapshots()) >= 11, [s.snapshot_id for s in inv.snapshots()]


@pytest.mark.parametrize("wrong", ["jumps_ahead", "was_behind"])
def test_the_grace_period_survives_a_wrong_clock(setup, wrong):
    lib, server, inv = setup
    real = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
    gone = lib.current(3)["file_hash"]
    settings = {"keep_all_days": 0, "keep_daily_days": 0, "keep_monthly_months": 0}
    first = real - timedelta(days=7 * 365) if wrong == "was_behind" else real
    assert run_at(lib, server, first - timedelta(days=2), **settings)["outcome"] == "checked"
    lib.delete(3)
    lib.purge(3)                                         # deleted and purged from the vault: grace starts now
    lib.import_photo()
    assert run_at(lib, server, first, **settings)["outcome"] == "checked"   # the old snapshot is pruned
    later = real + timedelta(minutes=10) if wrong == "was_behind" else real + timedelta(days=5 * 365)
    for i in range(3):                                   # minutes of real time, three snapshots
        lib.import_photo()
        assert run_at(lib, server, later + timedelta(minutes=i), **settings)["outcome"] == "checked"
    assert _layout.object_path(server / _layout.FOLDER_NAME, gone).exists(), \
        "a purged photo's only backup copy was removed minutes (not 30 days) after the purge"


# -- the lock ---------------------------------------------------------------------------------------

class _HoldRename(FS):
    """Waits before setting a stale lock aside, so another run can take the lock in between."""

    def __init__(self, go: threading.Event, waiting: threading.Event):
        self.go, self.waiting = go, waiting

    def rename(self, src: Path, dst: Path) -> None:
        if dst.name.startswith("lock.stale-"):
            self.waiting.set()
            self.go.wait(10)
        super().rename(src, dst)


def test_two_runs_taking_over_one_stale_lock_never_both_hold_it(tmp_path):
    root = tmp_path / "PyPhotoOrganizer Backup"
    root.mkdir()
    dead = json.dumps({"nonce": "dead", "machine_id": "machine-c", "pid": 1, "counter": 7}).encode()
    (root / "lock.json").write_bytes(dead)
    journals = []
    for name in ("a", "b"):                              # both machines have watched the dead lock long enough
        j = Journal(tmp_path / f"journal-{name}")
        j.put("lock_seen", {"digest": hashlib.sha256(dead).hexdigest(), "since": time.time() - 3600})
        journals.append(j)
    go, waiting = threading.Event(), threading.Event()
    b = Lock(_HoldRename(go, waiting), root, journals[1], "machine-b", "lib", heartbeat=0.05, wait=2, stale=60)
    got: dict[str, object] = {}

    def run_b() -> None:
        try:
            b.acquire()
            got["b"] = True
        except Exception as exc:  # noqa: BLE001
            got["b"] = exc
    t = threading.Thread(target=run_b)
    t.start()
    assert waiting.wait(5)                               # B decided the dead lock is stale, and pauses
    a = Lock(FS(), root, journals[0], "machine-a", "lib", heartbeat=0.05, wait=2, stale=60)
    a.acquire()                                          # A takes the dead lock over first
    go.set()
    t.join(10)
    try:
        assert got.get("b") is not True, "both runs acquired the lock"
    finally:
        a.release()
        b.release()
        for j in journals:
            j.close()


_CONCURRENT = r"""
import sys, json
sys.path.insert(0, {v2!r})
from pathlib import Path
from core.db import open_database
from core.backup import _run
from tests.modules.backup.library import Lib
lib = Lib(Path({folder!r}), seed=int(sys.argv[1]), db=open_database({db!r}))
if sys.argv[2] == "change":
    lib.import_photo()
print(json.dumps(_run.run(lib.env(Path({server!r})))["outcome"]))
lib.close()
"""


def test_two_processes_backing_up_at_once(setup):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    code = _CONCURRENT.format(v2=str(V2), folder=str(lib.folder), db=str(lib.db.path), server=str(server))
    env = {**os.environ}
    for round_ in range(4):
        procs = [subprocess.Popen([sys.executable, "-c", code, str(100 + round_ * 2 + i), "change" if i == 0 else "-"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=str(V2))
                 for i in range(2)]
        outs = []
        for p in procs:
            out, err = p.communicate(timeout=300)
            assert p.returncode == 0, err
            outs.append(json.loads(out.strip().splitlines()[-1]))
        assert set(outs) <= {"checked", "nothing_new", "stopped"}, outs
        assert {"checked", "nothing_new"} & set(outs), outs
        inv.check()
    lib.next_photo = int(lib.db.query_one("SELECT MAX(photo_id) FROM PhotoIds")[0]) + 1
    assert run_at(lib, server)["outcome"] in ("checked", "nothing_new")
    assert run_at(lib, server)["outcome"] == "nothing_new"
    inv.check()
    assert manifest_of(inv.latest()) == lib.truth()


# -- a target folder copied by hand ------------------------------------------------------------------

def test_a_hand_copied_folder_is_not_trusted_unread(tmp_path):
    lib = Lib(tmp_path / "laptop")
    populate(lib, 120, sidecars=0)
    first, copy = tmp_path / "disk-a", tmp_path / "disk-b"
    first.mkdir()
    try:
        assert run_at(lib, first)["outcome"] == "checked"
        shutil.copytree(first, copy)                     # the operator moves the backup to a bigger disk
        root = copy / _layout.FOLDER_NAME
        j = lib.journal()
        target = j.get("target_id")
        cursor = j.get(f"spot:{target}", "")
        hashes = sorted(p.name for p in (root / "objects").glob("*/*"))
        start = next((i for i, h in enumerate(hashes) if h > cursor), 0)
        window = {hashes[(start + k) % len(hashes)] for k in range(_run.SPOT_MIN)}
        victim = next(h for h in reversed(hashes) if h not in window)
        flip_byte(_layout.object_path(root, victim))     # the copy damaged one file (same size)
        result = run_at(lib, copy)
        problems = {p["kind"] for p in lib.journal().problems()}
        assert result.get("repaired") or "damaged_in_backup" in problems, (result, problems)
    finally:
        lib.close()


# -- an older or damaged line ------------------------------------------------------------------------

def test_a_database_restored_from_an_old_snapshot_is_refused(setup, tmp_path):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    first = run_at(lib, server)["snapshot_id"]
    lib.import_photo()
    lib.edit(2)
    newest = run_at(lib, server)["snapshot_id"]
    out = _restore.restore(FS(), root, first, tmp_path / "restored", storage.machine_id(), *NOTHING)
    assert out["hashes_match"]
    swap_database(lib, Path(out["database"]))           # the laptop now runs on the old snapshot's database
    result = run_at(lib, server)
    assert result["outcome"] == "refused" and result["refusal"]["kind"] == "older_database"
    assert inv.latest().snapshot_id == newest
    inv.check()


def test_an_older_database_is_refused_even_when_the_newest_seal_is_damaged(setup, tmp_path):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    copy_db(Path(lib.db.path), tmp_path / "old.db")
    lib.import_photo()
    newest = run_at(lib, server)["snapshot_id"]
    flip_byte(server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / newest / "CHECKED.json")
    swap_database(lib, tmp_path / "old.db")
    result = run_at(lib, server)
    assert result["outcome"] == "refused", result     # the folder name still says generation 2


# -- names --------------------------------------------------------------------------------------------

def test_a_file_renamed_only_by_case(setup, tmp_path):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    old = lib.current(5)["relative_path"]
    new_name = old.rsplit("/", 1)[-1].lower()
    lib.rename(5, new_name)
    assert run_at(lib, server)["outcome"] == "checked"
    m = manifest_of(inv.latest())
    assert (ARCHIVE, old) not in m and (ARCHIVE, f"{old.rsplit('/', 1)[0]}/{new_name}") in m
    for ci in (False, True):
        fs = FaultyFS(server)
        fs.case_insensitive = ci
        assert run_at(lib, server, fs=fs)["outcome"] == "nothing_new"
    out = _restore.restore(FS(), server / _layout.FOLDER_NAME, inv.latest().snapshot_id, tmp_path / "r",
                           storage.machine_id(), *NOTHING)
    assert out["hashes_match"] and not out["failed"]
    inv.check()


# -- seed ---------------------------------------------------------------------------------------------

def test_a_wrong_file_in_seed_named_with_a_right_hash(setup):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    victim = lib.current(6)
    good = lib.path(ARCHIVE, victim["relative_path"]).read_bytes()
    lib.path(ARCHIVE, victim["relative_path"]).unlink()  # the laptop lost it before the first backup
    (root / "seed").mkdir(parents=True)
    wrong = bytes(b ^ 0xFF for b in good)                 # same size, other bytes, the right name
    (root / "seed" / victim["file_hash"]).write_bytes(wrong)
    (root / "seed" / victim["relative_path"].rsplit("/", 1)[-1]).write_bytes(wrong)
    assert run_at(lib, server)["outcome"] == "checked"
    obj = _layout.object_path(root, victim["file_hash"])
    assert not obj.exists() or sha(obj.read_bytes()) == victim["file_hash"]
    assert (ARCHIVE, victim["relative_path"]) not in manifest_of(inv.latest())
    assert "missing_here" in {p["kind"] for p in lib.journal().problems()}
    assert len(list((root / "seed").iterdir())) == 2      # the wrong files stay where they were put
    inv.check()


# -- damaged or missing parts of the folder -------------------------------------------------------------

def test_a_truncated_file_list_of_the_newest_snapshot_is_noticed(setup):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    ref = inv.latest()
    man = ref.folder / "files.json.gz"
    man.write_bytes(man.read_bytes()[: man.stat().st_size // 2])
    result = run_at(lib, server)
    problems = {p["kind"] for p in lib.journal().problems()}
    assert result["outcome"] == "checked" or "damaged_in_backup" in problems, (result, problems)


def test_a_pointer_to_a_snapshot_that_is_gone(setup, tmp_path):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    first = run_at(lib, server)["snapshot_id"]
    lib.import_photo()
    second = run_at(lib, server)["snapshot_id"]
    shutil.rmtree(root / "lines" / "main" / "snapshots" / second)    # deleted by hand on the server
    assert _layout.find_latest(FS(), root).snapshot_id == first
    done = script(server, tmp_path / "s1")
    assert done.returncode == 0 and first in done.stdout, done.stdout + done.stderr
    result = run_at(lib, server)
    assert result["outcome"] == "checked" and result["snapshot_id"] not in (first, second)
    inv.check(lost_ok=True)
    assert manifest_of(inv.latest()) == lib.truth()
    assert run_at(lib, server)["outcome"] == "nothing_new"


def test_the_whole_check_notices_a_missing_file_of_an_older_snapshot(setup):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    lib.sidecar("2004/04/only-in-the-old-snapshot.xmp", b"x" * 999)
    assert run_at(lib, server)["outcome"] == "checked"
    lib.path(ARCHIVE, "2004/04/only-in-the-old-snapshot.xmp").unlink()
    lib.import_photo()
    assert run_at(lib, server)["outcome"] == "checked"
    _layout.object_path(root, sha(b"x" * 999)).unlink()   # lost on the server
    result = _check.run(lib.env(server))
    assert result["outcome"] == "problem", result


def test_a_full_disk_while_pruning(setup):
    lib, server, inv = setup
    settings = {"keep_all_days": 0, "keep_daily_days": 0, "keep_monthly_months": 0}
    day = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
    for i in range(_prune.KEEP_NEWEST + 2):              # more than the newest ten that are always kept
        lib.import_photo()
        assert run_at(lib, server, day + timedelta(days=i), **settings)["outcome"] == "checked"

    class FullWhilePruning(FaultyFS):
        def rmtree(self, path: Path) -> None:
            if Path(path).name.startswith(".pruning-"):
                (Path(path) / "library.db").unlink()              # part removed, then the disk refuses
                raise OSError(errno.ENOSPC, "No space left on device")
            super().rmtree(path)

    lib.import_photo()
    result = run_at(lib, server, day + timedelta(days=_prune.KEEP_NEWEST + 5), fs=FullWhilePruning(server),
                    **settings)
    assert result["outcome"] == "stopped"
    assert "folder_full" in {p["kind"] for p in lib.journal().problems()}
    inv.check(lost_ok=True)
    assert manifest_of(inv.latest()) == lib.truth()                  # the new snapshot was published first
    assert run_at(lib, server, day + timedelta(days=_prune.KEEP_NEWEST + 5, minutes=1),
                  **settings)["outcome"] == "nothing_new"
    assert not list((server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots").glob(".pruning-*"))
    inv.check(lost_ok=True)


# -- restore ------------------------------------------------------------------------------------------

def test_a_restore_while_a_backup_prunes_its_snapshot(setup, tmp_path):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    day = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
    old = run_at(lib, server, day)["snapshot_id"]
    for i in range(1, _prune.KEEP_NEWEST + 1):           # the newest ten are always kept: make old the eleventh
        lib.import_photo()
        assert run_at(lib, server, day + timedelta(days=i))["outcome"] == "checked"
    want = manifest_of(_restore.find_snapshot(FS(), root, old))
    pruned = {}

    def progress(done: int, total: int, words: str) -> None:
        if done == 3 and not pruned:
            lib.import_photo()
            pruned["r"] = run_at(lib, server, day + timedelta(days=_prune.KEEP_NEWEST + 1), keep_all_days=0,
                                 keep_daily_days=0, keep_monthly_months=0)
    out = _restore.restore(FS(), root, old, tmp_path / "r", storage.machine_id(), progress, lambda: False)
    assert pruned["r"]["outcome"] == "checked"
    assert old not in {s.snapshot_id for s in inv.snapshots()}      # it really was pruned meanwhile
    assert out["hashes_match"] and out["counts_match"] and out["files_restored"] == len(want), out


def test_the_standalone_restore_restores_the_main_line(setup, tmp_path):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    copy_db(Path(lib.db.path), tmp_path / "copy.db")
    for _ in range(2):
        lib.import_photo()
        assert run_at(lib, server)["outcome"] == "checked"
    main = inv.latest("main")
    twin = Lib(lib.folder, seed=55, db=open_database(tmp_path / "copy.db"))   # an old copy on another laptop
    try:
        tj = twin.journal()
        target = json.loads((server / _layout.FOLDER_NAME / "BACKUP.json").read_text())["target_id"]
        tj.put("lines", {target: "line-old-copy"})
        for _ in range(4):
            twin.import_photo()
            assert run_at(twin, server, machine_id="laptop-2")["outcome"] == "checked"
    finally:
        twin.close()
    done = script(server, tmp_path / "s")
    assert done.returncode == 0, done.stdout + done.stderr
    assert main.snapshot_id in done.stdout, done.stdout


def test_the_standalone_restore_goes_on_past_a_missing_file(setup, tmp_path):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    m = manifest_of(inv.latest())
    first = sorted(m.items())[0]
    _layout.object_path(server / _layout.FOLDER_NAME, first[1]).unlink()
    done = script(server, tmp_path / "s")
    restored = [p for p in (tmp_path / "s" / "files").rglob("*") if p.is_file()]
    assert done.returncode == 1
    assert len(restored) == len(m) - 1, (len(restored), len(m), done.stderr[-300:])


def test_the_standalone_restore_with_a_damaged_newest_file_list(setup, tmp_path):
    lib, server, inv = setup
    first = run_at(lib, server)["snapshot_id"]
    lib.import_photo()
    assert run_at(lib, server)["outcome"] == "checked"
    man = inv.latest().folder / "files.json.gz"
    man.write_bytes(man.read_bytes()[:40])
    done = script(server, tmp_path / "s")
    assert done.returncode == 1 and "older snapshot" in done.stdout      # it says so, and changes nothing
    done = script(server, tmp_path / "s2", first)
    assert done.returncode == 0, done.stdout + done.stderr


# -- this computer's files -------------------------------------------------------------------------------

def test_a_sidecar_rewritten_in_place_with_its_time_kept(setup):
    lib, server, inv = setup
    rel = "2001/01/IMG_00000.xmp"
    assert run_at(lib, server)["outcome"] == "checked"
    p = lib.path(ARCHIVE, rel)
    st = p.stat()
    new = bytes(b ^ 0x55 for b in p.read_bytes())
    with open(p, "r+b") as f:                            # same inode, same size
        f.write(new)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    run_at(lib, server)
    assert manifest_of(inv.latest())[(ARCHIVE, rel)] == sha(new)


# -- the schema 4 upgrade -----------------------------------------------------------------------------------

class _Dies:
    """A connection that dies (as a crash would) at its n-th ALTER TABLE."""

    def __init__(self, conn: sqlite3.Connection, n: int):
        self.conn, self.n = conn, n

    def execute(self, sql: str, *args):  # type: ignore[no-untyped-def]
        if sql.startswith("ALTER TABLE"):
            self.n -= 1
            if self.n == 0:
                raise KeyboardInterrupt("killed")
        return self.conn.execute(sql, *args)


@pytest.mark.parametrize("dies_at", [1, 2, 3])
def test_an_interrupted_schema_5_upgrade_changes_nothing(tmp_path, dies_at):
    path = tmp_path / "v4.db"
    _as_schema_4(path)
    conn = sqlite3.connect(path, isolation_level=None)
    with pytest.raises(KeyboardInterrupt):
        _upgrade_4_to_5(_Dies(conn, dies_at))  # type: ignore[arg-type]
    conn.close()
    conn = sqlite3.connect(path)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(DatabaseMetadata)")}
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 4
    assert not cols & {"library_id", "library_generation", "backup_lineage"}
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()
    db = open_database(path)                             # the next start upgrades it whole
    assert db.query_one("PRAGMA user_version")[0] == 5
    assert db.query_one("SELECT library_generation, backup_lineage FROM DatabaseMetadata")[:] == (0, "[]")
    db.close()


def test_a_schema_3_database_goes_to_5_in_one_start(tmp_path):
    path = tmp_path / "v3.db"
    _as_schema_3(path)
    db = open_database(path)
    assert db.query_one("PRAGMA user_version")[0] == 5
    assert db.query_one("SELECT schema_version, library_generation FROM DatabaseMetadata")[:] == (5, 0)
    db.close()
    assert _at(path) == (5, 5, NEW)                      # the schema 4 indexes too


# -- a real loopback mount (FUSE) --------------------------------------------------------------------------

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_mounted(point: Path) -> bool:
    for _ in range(100):
        if os.path.ismount(point):
            return True
        time.sleep(0.1)
    return False


@pytest.mark.skipif(not shutil.which("rclone") or not os.path.exists("/dev/fuse") or not shutil.which("fusermount"),
                    reason="needs rclone and FUSE for a real loopback mount")
@pytest.mark.parametrize("how", ["local-cache-off", "local-cache-writes", "sftp"])
def test_a_real_loopback_mount(tmp_path, how):
    lib = Lib(tmp_path / "laptop")
    populate(lib, 40)
    store, point = tmp_path / "store", tmp_path / "mount"
    store.mkdir()
    point.mkdir()
    procs = []
    if how == "sftp":
        port = _free_port()
        procs.append(subprocess.Popen(["rclone", "serve", "sftp", str(store), "--addr", f"127.0.0.1:{port}",
                                       "--no-auth"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        time.sleep(1.0)
        remote = f":sftp,host=127.0.0.1,port={port},user=x,pass={_obscure('x')}:"
        args = ["--vfs-cache-mode", "writes"]
    else:
        remote = f":local:{store}"
        args = ["--vfs-cache-mode", "off" if how == "local-cache-off" else "writes"]
    procs.append(subprocess.Popen(["rclone", "mount", remote, str(point), *args], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL))
    try:
        if not _wait_mounted(point):
            pytest.skip("the FUSE mount did not come up")
        inv = Invariants(point / _layout.FOLDER_NAME)
        first = run_at(lib, point)
        assert first["outcome"] == "checked", (first, [dict(p) for p in lib.journal().problems()])
        lib.edit(2)
        lib.import_photo()
        lib.delete(4)
        lib.rename(7, "Renamed.JPG")
        assert run_at(lib, point)["outcome"] == "checked"
        assert run_at(lib, point)["outcome"] == "nothing_new"
        assert _check.run(lib.env(point))["outcome"] == "checked"
        inv.check()
        assert manifest_of(inv.latest()) == lib.truth()
        out = _restore.restore(FS(), point / _layout.FOLDER_NAME, inv.latest().snapshot_id, tmp_path / "r",
                               storage.machine_id(), *NOTHING)
        assert out["hashes_match"] and out["counts_match"] and not out["failed"], out
        done = script(point, tmp_path / "s")
        assert done.returncode == 0 and "every checksum matches" in done.stdout, done.stdout + done.stderr
        # And what the mount wrote reaches the disk behind it. With a write-back cache it gets there only
        # later (rclone: about 5 s): every read-back above was answered from the laptop's own cache, so
        # "checked" means checked on this computer, not on the server (see the review report).
        behind = store / _layout.FOLDER_NAME
        # Read the mount once only: rclone sends a cached file after it was left alone for 5 s, and
        # reading latest.json through the mount every 0.2 s (as this loop once did) counts as using it.
        want = inv.latest().snapshot_id
        for _ in range(300):
            ref = _layout.find_latest(FS(), behind)
            if ref is not None and ref.snapshot_id == want:
                break
            time.sleep(0.2)
        assert manifest_of(Invariants(behind).latest()) == lib.truth()
        Invariants(behind).check()
    finally:
        lib.close()
        subprocess.run(["fusermount", "-u", "-z", str(point)], capture_output=True)
        for p in procs:
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()


def _obscure(text: str) -> str:
    return subprocess.run(["rclone", "obscure", text], capture_output=True, text=True, check=True).stdout.strip()



def test_a_safe_name_never_overwrites_another_restored_file(tmp_path, monkeypatch):
    lib = Lib(tmp_path / "laptop")
    lib.import_photo(rel="2012/07/a?b.jpg")
    lib.import_photo(rel="2012/07/a_b.jpg")
    server = tmp_path / "server"
    server.mkdir()
    sid = _run.run(lib.env(server))["snapshot_id"]
    real = _restore._copy_checked

    def refuses_question_marks(fs, src, dest, digest):  # type: ignore[no-untyped-def]
        if "?" in dest.name:                             # a Windows or SMB disk
            raise OSError(errno.EINVAL, "Invalid argument")
        return real(fs, src, dest, digest)
    monkeypatch.setattr(_restore, "_copy_checked", refuses_question_marks)
    out = _restore.restore(FS(), server / _layout.FOLDER_NAME, sid, tmp_path / "r", storage.machine_id(), *NOTHING)
    lib.close()
    restored = sorted(p.name for p in (tmp_path / "r" / "files").rglob("*.jpg"))
    assert len(restored) == 2, (restored, out["renamed"], out["failed"])


# -- second review (after the fixes of 741b43f) -------------------------------------------------------------

def test_a_clock_one_year_ahead_never_prunes_the_history(setup):
    lib, server, inv = setup
    day = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
    for i in range(25):                                  # 25 daily backups
        lib.import_photo()
        assert run_at(lib, server, day + timedelta(days=i))["outcome"] == "checked"
    assert len(inv.snapshots()) == 25
    wrong = day + timedelta(days=24 + 365)               # the year typed wrong; three runs that day
    for k in range(3):
        lib.import_photo()
        assert run_at(lib, server, wrong + timedelta(hours=4 * k))["outcome"] == "checked"
    assert len(inv.snapshots()) >= 28, len(inv.snapshots())


def test_a_monthly_backup_keeps_bounded_history_and_ends_the_grace(setup):
    """Someone who backs up once a month: history does not grow for ever, and a purged photo's bytes do go
    (later than for a daily user, never sooner than the grace)."""
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    start = datetime(2026, 1, 3, 12, tzinfo=timezone.utc)
    gone = lib.current(3)["file_hash"]
    removed_at = None
    for m in range(30):
        if m == 2:
            lib.delete(3)
            lib.purge(3)
        lib.import_photo()
        assert run_at(lib, server, start + timedelta(days=31 * m))["outcome"] == "checked"
        if removed_at is None and not _layout.object_path(root, gone).exists():
            removed_at = m
    assert len(inv.snapshots()) <= _prune.KEEP_NEWEST + 13, len(inv.snapshots())
    assert removed_at is not None and removed_at >= 3, removed_at
    inv.check(lost_ok=True)


def test_failed_runs_never_make_the_laptop_a_stranger_to_its_own_backup(setup, monkeypatch):
    from core.backup import _identity
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    monkeypatch.setattr(_identity, "LINEAGE_KEEP", 5)    # 5000 in the app; 5 here to keep the test short
    full = FaultyFS(server)
    full.free = 0                                        # the server's disk is full
    for _ in range(6):
        lib.import_photo()
        result = run_at(lib, server, fs=full)
        assert result["outcome"] == "stopped", result.get("refusal")      # only "the folder is full"
    result = run_at(lib, server)                         # space was freed
    assert result["outcome"] == "checked", result.get("refusal")


def test_a_damaged_old_seal_does_not_silently_stop_removing_old_files(setup):
    lib, server, inv = setup
    day = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
    first = run_at(lib, server, day)["snapshot_id"]
    for i in range(1, 3):
        lib.import_photo()
        assert run_at(lib, server, day + timedelta(days=i))["outcome"] == "checked"
    flip_byte(server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / first / "CHECKED.json")
    lib.import_photo()
    assert run_at(lib, server, day + timedelta(days=3))["outcome"] == "checked"
    kinds = {p["kind"] for p in lib.journal().problems()}
    assert "damaged_in_backup" in kinds, kinds


@pytest.mark.skipif(not shutil.which("rclone") or not os.path.exists("/dev/fuse") or not shutil.which("fusermount"),
                    reason="needs rclone and FUSE for a real loopback mount")
def test_a_hand_copied_folder_behind_a_fuse_mount_is_read_again(tmp_path):
    lib = Lib(tmp_path / "laptop")
    populate(lib, 120, sidecars=0)
    store_a, store_b, point = tmp_path / "disk-a", tmp_path / "disk-b", tmp_path / "mount"
    store_a.mkdir()
    point.mkdir()

    def mount(store: Path) -> subprocess.Popen:  # type: ignore[type-arg]
        p = subprocess.Popen(["rclone", "mount", f":local:{store}", str(point), "--vfs-cache-mode", "off"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not _wait_mounted(point):
            p.terminate()
            pytest.skip("the FUSE mount did not come up")
        return p

    def unmount(p: subprocess.Popen) -> None:  # type: ignore[type-arg]
        subprocess.run(["fusermount", "-u", "-z", str(point)], capture_output=True)
        p.terminate()
        p.wait(10)
        for _ in range(50):
            if not os.path.ismount(point):
                break
            time.sleep(0.1)

    proc = mount(store_a)
    try:
        assert run_at(lib, point)["outcome"] == "checked"
        unmount(proc)
        proc = None
        subprocess.run(["cp", "-a", str(store_a), str(store_b)], check=True)   # moved to a bigger disk, times kept
        root = store_b / _layout.FOLDER_NAME
        j = lib.journal()
        cursor = j.get(f"spot:{j.get('target_id')}", "")
        hashes = sorted(p.name for p in (root / "objects").glob("*/*"))
        start = next((i for i, h in enumerate(hashes) if h > cursor), 0)
        window = {hashes[(start + k) % len(hashes)] for k in range(_run.SPOT_MIN)}
        victim = next(h for h in reversed(hashes) if h not in window)
        flip_byte(_layout.object_path(root, victim))     # the copy damaged one file (size and time kept)
        proc = mount(store_b)                            # the same mount point, now serving the copy
        result = run_at(lib, point)
        problems = {p["kind"] for p in lib.journal().problems()}
        assert result.get("repaired") or "damaged_in_backup" in problems, (result, problems)
    finally:
        lib.close()
        if proc is not None:
            unmount(proc)


NTFS_DIR = os.environ.get("PYPHOTO_TEST_NTFS_DIR")
"""A writable folder on a scratch NTFS file system mounted by ntfs-3g (fuseblk), for example a loop-mounted
image made with mkntfs; never a real disk. The test is skipped without it."""


@pytest.mark.skipif(not NTFS_DIR, reason="set PYPHOTO_TEST_NTFS_DIR to a folder on a scratch ntfs-3g mount")
def test_a_real_ntfs_3g_target(tmp_path):
    from core.backup._fs import mount_of, write_back_cache
    base = Path(str(NTFS_DIR)) / f"review-{os.getpid()}"
    base.mkdir()
    lib = Lib(tmp_path / "laptop")
    try:
        populate(lib, 40)
        for rel in ("2015/01/a:b.jpg", "2015/01/a_b.jpg", "2015/01/trailing..jpg", "2015/01/CON.jpg",
                    "2015/01/IMG_X.jpg", "2015/01/img_x.jpg"):
            lib.import_photo(rel=rel)                    # names Windows refuses, and names that differ by case
        server = base / "server"
        server.mkdir()
        assert mount_of(server)[0] == "fuseblk"
        assert write_back_cache(server) is None          # ntfs-3g writes through: not a caching share
        inv = Invariants(server / _layout.FOLDER_NAME)
        assert run_at(lib, server)["outcome"] == "checked"
        lib.edit(2)
        lib.delete(4)
        lib.rename(7, "Renamed.JPG")
        assert run_at(lib, server)["outcome"] == "checked"
        assert run_at(lib, server)["outcome"] == "nothing_new"
        assert _check.run(lib.env(server))["outcome"] == "checked"
        inv.check()
        assert manifest_of(inv.latest()) == lib.truth()
        st = lib.journal().get("warnings") or []
        assert not any("cache" in w for w in st), st
        dest = base / "restored"                         # restored onto NTFS too: link-then-unlink, safe names
        out = _restore.restore(FS(), server / _layout.FOLDER_NAME, inv.latest().snapshot_id, dest,
                               storage.machine_id(), *NOTHING)
        assert out["hashes_match"] and out["counts_match"] and not out["failed"], out
        names = {p.name for p in (dest / "files").rglob("*.jpg")} | {p.name for p in (dest / "files").rglob("*.JPG")}
        assert len([p for p in (dest / "files").rglob("*") if p.is_file()]) == len(lib.truth())
        assert "a_b.jpg" in names and any(n.startswith("a_b (") for n in names), names
    finally:
        lib.close()
        shutil.rmtree(base, ignore_errors=True)


@pytest.mark.skipif(not NTFS_DIR, reason="set PYPHOTO_TEST_NTFS_DIR to a folder on a scratch ntfs-3g mount")
def test_the_standalone_restore_onto_ntfs_restores_reserved_names(tmp_path):
    base = Path(str(NTFS_DIR)) / f"review-{os.getpid()}"
    base.mkdir()
    lib = Lib(tmp_path / "laptop")
    try:
        lib.import_photo(rel="2015/01/CON.jpg")
        lib.import_photo(rel="2015/01/nul.txt")
        server = tmp_path / "server"
        server.mkdir()
        assert run_at(lib, server)["outcome"] == "checked"
        done = script(server, base / "by-script")
        assert done.returncode == 0 and "every checksum matches" in done.stdout, done.stdout + done.stderr
    finally:
        lib.close()
        shutil.rmtree(base, ignore_errors=True)


# -- third review (after the fixes of 6055a56) --------------------------------------------------------------

class _StaleAfterPublish(FaultyFS):
    """A share whose folder listing and file reads lag a moment behind a rename (an SMB directory cache): the
    snapshot folder just renamed into place is not seen yet by this run."""

    def __init__(self, target: Path):
        super().__init__(target)
        self.hidden: set[str] = set()

    def rename(self, src: Path, dst: Path) -> None:
        super().rename(src, dst)
        if Path(src).name.startswith(".incoming-") and _layout.parse_id(Path(dst).name):
            self.hidden.add(Path(dst).name)

    def read_bytes(self, path: Path) -> bytes:
        if Path(path).parent.name in self.hidden:
            raise FileNotFoundError(errno.ENOENT, "No such file or directory", str(path))
        return super().read_bytes(path)

    def scandir(self, path: Path):  # type: ignore[no-untyped-def]
        return [e for e in super().scandir(path) if e.name not in self.hidden]


def test_a_published_snapshot_the_share_shows_late_keeps_its_id(setup):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    lib.import_photo()
    first = run_at(lib, server, fs=_StaleAfterPublish(server))
    assert first["outcome"] == "stopped"                 # "the folder does not keep renames safely"
    result = run_at(lib, server)                         # a moment later the share shows the folder
    assert result["outcome"] in ("checked", "nothing_new"), result.get("refusal")


def test_an_intact_snapshot_with_a_damaged_seal_is_kept_by_the_keep_rules(setup):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    lib.sidecar("2003/03/only-in-march.xmp", b"m" * 777)
    march = run_at(lib, server, datetime(2026, 3, 15, 12, tzinfo=timezone.utc))["snapshot_id"]
    lib.path(ARCHIVE, "2003/03/only-in-march.xmp").unlink()
    for i in range(14):                                  # April, daily: March's one backup is its month's only one
        lib.import_photo()
        assert run_at(lib, server, datetime(2026, 4, 1, 12, tzinfo=timezone.utc) + timedelta(days=i))["outcome"] \
            == "checked"
    folder = root / "lines" / "main" / "snapshots" / march
    assert folder.exists()                               # kept: the newest of March
    flip_byte(folder / "CHECKED.json")                   # one flipped byte in its seal, nothing else
    for i in range(14, 17):
        lib.import_photo()
        run_at(lib, server, datetime(2026, 4, 1, 12, tzinfo=timezone.utc) + timedelta(days=i))
    assert folder.exists(), "the only March backup (whole but for its seal) was removed"


def test_a_year_ahead_clock_for_a_week_keeps_the_real_dailies(setup):
    lib, server, inv = setup
    day = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
    for i in range(25):
        lib.import_photo()
        assert run_at(lib, server, day + timedelta(days=i))["outcome"] == "checked"
    real = {s.snapshot_id for s in inv.snapshots()}
    wrong = day + timedelta(days=24 + 365)
    for k in range(9 * 6):                               # nine days of 4-hourly runs on the wrong year
        lib.import_photo()
        assert run_at(lib, server, wrong + timedelta(hours=4 * k))["outcome"] == "checked"
    left = real & {s.snapshot_id for s in inv.snapshots()}
    assert len(left) >= 20, f"{len(left)} of 25 real daily backups left"


def test_backups_every_nine_days_still_prune(setup):
    """A disk plugged in every nine days (each gap is a 'jump'): history stays bounded."""
    lib, server, inv = setup
    day = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    for k in range(60):
        lib.import_photo()
        assert run_at(lib, server, day + timedelta(days=9 * k))["outcome"] == "checked"
    assert len(inv.snapshots()) <= _prune.KEEP_NEWEST + 16, len(inv.snapshots())


# -- review 4: reseal, the renamed-ID journal, the restore error ---------------------------------------

class _Hides(FaultyFS):
    """A share whose listing still lags behind a rename made by an earlier run: the named folders stay unseen."""

    def __init__(self, target: Path, hidden: set[str]):
        super().__init__(target)
        self.hidden = set(hidden)

    def read_bytes(self, path: Path) -> bytes:
        if Path(path).parent.name in self.hidden:
            raise FileNotFoundError(errno.ENOENT, "No such file or directory", str(path))
        return super().read_bytes(path)

    def scandir(self, path: Path):  # type: ignore[no-untyped-def]
        return [e for e in super().scandir(path) if e.name not in self.hidden]


def _cancelled_after_settle(lib: Lib, server: Path, fs: FS) -> None:
    """A run stopped after it settled the journal and before it made a snapshot (the app closed mid-scan)."""
    from core.backup import _fs
    from tests.modules.backup.faults import Killed, kill_at
    _fs.set_point_hook(kill_at("identity_checked"))
    try:
        with pytest.raises(Killed):
            _run.run(lib.env(server, fs))
    finally:
        _fs.set_point_hook(None)


def test_a_snapshot_the_share_shows_after_two_stopped_runs_keeps_its_id(setup):
    lib, server, inv = setup
    assert run_at(lib, server)["outcome"] == "checked"
    lib.import_photo()
    first = run_at(lib, server, fs=_StaleAfterPublish(server))
    assert first["outcome"] == "stopped"
    names = _layout.snapshot_names(FS(), server / _layout.FOLDER_NAME, "main")
    late = max(names, key=lambda n: _layout.parse_id(n)[1])  # renamed into place, the share not showing it yet
    for _ in range(2):                                    # two runs the user closed while the share still lagged
        _cancelled_after_settle(lib, server, _Hides(server, {late}))
    result = run_at(lib, server)                          # the share now shows it
    assert result["outcome"] in ("checked", "nothing_new"), result.get("refusal")


def test_reseal_refuses_a_snapshot_whose_database_or_list_also_changed(setup):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    olds = []
    for _ in range(3):
        lib.import_photo()
        olds.append(run_at(lib, server)["snapshot_id"])
    snaps = root / "lines" / "main" / "snapshots"
    a, b = snaps / olds[0], snaps / olds[1]
    flip_byte(a / "CHECKED.json")
    flip_byte(a / "library.db")
    flip_byte(b / "CHECKED.json")
    raw = _layout.read_manifest((b / "files.json.gz").read_bytes())
    raw["files"] = raw["files"][:-1]                     # a list that still reads, one file short
    (b / "files.json.gz").write_bytes(_layout.manifest_bytes(raw))
    lib.import_photo()
    result = run_at(lib, server)
    assert not set(result.get("resealed") or []) & {olds[0], olds[1]}
    assert _layout.read_checked(FS(), a) is None and _layout.read_checked(FS(), b) is None


def test_reseal_keeps_the_lineage_tail_it_had(setup):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    ids = []
    for _ in range(3):
        lib.import_photo()
        ids.append(run_at(lib, server)["snapshot_id"])
    folder = root / "lines" / "main" / "snapshots" / ids[1]
    before = _layout.read_checked(FS(), folder)
    flip_byte(folder / "CHECKED.json")
    lib.import_photo()
    assert ids[1] in (run_at(lib, server).get("resealed") or [])
    after = _layout.read_checked(FS(), folder)
    assert after["lineage_tail"] == before["lineage_tail"]
    assert after["sha256"] == before["sha256"]


def test_a_destination_that_cannot_be_written_is_not_called_a_damaged_backup(setup, tmp_path):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    run_at(lib, server)
    lib.import_photo()
    newest = run_at(lib, server)["snapshot_id"]
    dest = tmp_path / "r"
    (dest / "database").mkdir(parents=True)
    (dest / "database").chmod(0o555)                     # the destination refuses writes (full, read-only)
    try:
        with pytest.raises(Exception) as caught:
            _restore.restore(FS(), root, newest, dest, storage.machine_id(), *NOTHING)
    finally:
        (dest / "database").chmod(0o755)
    assert "damaged" not in str(caught.value)


# -- review 5: acceptance by the database's own lineage, the restore split, foreign folders --------------

def test_a_lagging_share_stopped_runs_and_a_target_switch_still_keep_the_laptops_own_backup(setup, tmp_path):
    lib, server, inv = setup
    other = tmp_path / "other-server"
    other.mkdir()
    assert run_at(lib, server)["outcome"] == "checked"
    lib.import_photo()
    assert run_at(lib, server, fs=_StaleAfterPublish(server))["outcome"] == "stopped"
    names = _layout.snapshot_names(FS(), server / _layout.FOLDER_NAME, "main")
    late = max(names, key=lambda n: _layout.parse_id(n)[1])
    for _ in range(3):
        _cancelled_after_settle(lib, server, _Hides(server, {late}))
    lib.import_photo()
    assert run_at(lib, other)["outcome"] == "checked"     # a while on another backup folder
    assert run_at(lib, server, fs=_Hides(server, {late}))["outcome"] == "checked"   # back, still lagging
    lib.import_photo()
    result = run_at(lib, server)                          # the share shows everything
    assert result["outcome"] == "checked", result.get("refusal")
    inv.check()


def test_a_database_restored_beside_the_newer_journal_is_refused(setup, tmp_path):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    first = run_at(lib, server)["snapshot_id"]
    lib.import_photo()
    assert run_at(lib, server, fs=_StaleAfterPublish(server))["outcome"] == "stopped"   # renamed, journal pending
    out = _restore.restore(FS(), root, first, tmp_path / "r", storage.machine_id(), *NOTHING)
    swap_database(lib, Path(out["database"]))           # the old database, the newer journal still beside it
    result = run_at(lib, server)
    assert result["outcome"] == "refused" and result["refusal"]["kind"] == "older_database"


class _SourceFails(FS):
    """The backup's library.db cannot be read: open fails, or the read fails partway."""

    def __init__(self, code: int, at_open: bool):
        super().__init__()
        self.code, self.at_open = code, at_open

    def open_read(self, path: Path):  # type: ignore[no-untyped-def]
        if Path(path).name == "library.db" and self.at_open:
            raise OSError(self.code, os.strerror(self.code), str(path))
        return super().open_read(path)

    def read_chunks(self, f, path: Path):  # type: ignore[no-untyped-def]
        for chunk in super().read_chunks(f, path):
            if Path(path).name == "library.db" and not self.at_open:
                raise OSError(self.code, os.strerror(self.code), str(path))   # opened, then the read fails
            yield chunk


def _two_backups(lib: Lib, server: Path) -> str:
    run_at(lib, server)
    lib.import_photo()
    return run_at(lib, server)["snapshot_id"]


@pytest.mark.xfail(strict=True, reason="REVIEW 5: a backup disk or share that drops away during a restore "
                   "(ENOTCONN, ENODEV, ESTALE) is reported as the backup's database being damaged, and the user is "
                   "told to choose the previous backup")
@pytest.mark.parametrize("code", [errno.ENOTCONN, errno.ENODEV, errno.ESTALE])
def test_a_backup_that_drops_away_is_not_called_damaged(setup, tmp_path, code):
    lib, server, inv = setup
    newest = _two_backups(lib, server)
    with pytest.raises(Exception) as caught:
        _restore.restore(_SourceFails(code, at_open=True), server / _layout.FOLDER_NAME, newest, tmp_path / "r",
                         storage.machine_id(), *NOTHING)
    assert caught.value.details.get("reason") != "database_damaged", caught.value.message


def test_eio_reading_the_backup_partway_names_the_previous_backup(setup, tmp_path):
    lib, server, inv = setup
    newest = _two_backups(lib, server)
    with pytest.raises(Exception) as caught:
        _restore.restore(_SourceFails(errno.EIO, at_open=False), server / _layout.FOLDER_NAME, newest,
                         tmp_path / "r", storage.machine_id(), *NOTHING)
    assert caught.value.details.get("reason") == "database_damaged"
    assert caught.value.details["previous"]["snapshot_id"] != newest


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EIO, errno.EROFS])
def test_a_destination_failing_partway_says_the_backup_is_fine(setup, tmp_path, monkeypatch, code):
    lib, server, inv = setup
    newest = _two_backups(lib, server)
    real = _restore.os.fsync

    def failing(fd: int) -> None:
        raise OSError(code, os.strerror(code))
    monkeypatch.setattr(_restore.os, "fsync", failing)
    try:
        with pytest.raises(Exception) as caught:
            _restore.restore(FS(), server / _layout.FOLDER_NAME, newest, tmp_path / "r", storage.machine_id(),
                             *NOTHING)
    finally:
        monkeypatch.setattr(_restore.os, "fsync", real)
    assert caught.value.details.get("reason") == "destination_failed", caught.value.message
    assert not list((tmp_path / "r" / "database").glob(".*.part"))


def test_a_backup_database_that_vanished_is_called_damaged(setup, tmp_path):
    lib, server, inv = setup
    newest = _two_backups(lib, server)
    (server / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / newest / "library.db").unlink()
    with pytest.raises(Exception) as caught:
        _restore.restore(FS(), server / _layout.FOLDER_NAME, newest, tmp_path / "r", storage.machine_id(), *NOTHING)
    assert caught.value.details.get("reason") == "database_damaged"


@pytest.mark.parametrize("foreign", ["library", "line"])
def test_reseal_never_seals_a_folder_from_another_library_or_line(setup, tmp_path, foreign):
    lib, server, inv = setup
    root = server / _layout.FOLDER_NAME
    for _ in range(2):
        lib.import_photo()
        run_at(lib, server)
    if foreign == "library":                             # another library's snapshot, copied into this line
        stranger = Lib(tmp_path / "stranger")
        populate(stranger, 3)
        other = tmp_path / "stranger-server"
        other.mkdir()
        sid = run_at(stranger, other)["snapshot_id"]
        stranger.close()
        src = other / _layout.FOLDER_NAME / "lines" / "main" / "snapshots" / sid
        dest = root / "lines" / "main" / "snapshots" / sid
    else:                                                # this library's main-line snapshot, copied into "side"
        sid = inv.latest().snapshot_id
        src = root / "lines" / "main" / "snapshots" / sid
        dest = root / "lines" / "side" / "snapshots" / sid
    shutil.copytree(src, dest)
    flip_byte(dest / "CHECKED.json")
    lib.import_photo()
    result = run_at(lib, server)
    assert result["outcome"] == "checked", result.get("refusal")
    assert sid not in (result.get("resealed") or [])
    assert _layout.read_checked(FS(), dest) is None
