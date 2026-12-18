"""Randomised: library changes (import, edit, delete, purge, rename, sidecars) interleaved with backups,
kill -9 at random steps, a folder that vanishes, fills up, lies about renames or fails, bit flips in the
backup and whole-backup checks. After every step the invariants hold; at the end one clean run converges
to exactly the laptop's files and a second changes nothing.

The normal suite runs a few seeds; PYPHOTO_SLOW_TESTS=1 runs many more and longer sequences.
"""
from __future__ import annotations

import errno
import os
import random
import time

import pytest

from core.backup import _check, _fs, _layout, _run
from tests.modules.backup.faults import FaultyFS, Invariants, Killed, crash, flip_byte, kill_at
from tests.modules.backup.library import ARCHIVE, FAST_LOCK, Lib, populate
from tests.modules.backup.test_faults import converge

SLOW = bool(os.environ.get("PYPHOTO_SLOW_TESTS"))
OPS = ["import", "import", "edit", "delete", "purge", "rename", "sidecar", "backup", "backup", "crash", "crash",
       "fault", "fault", "rot", "check"]


def _change(lib: Lib, rng: random.Random, op: str) -> None:
    alive = lib.archived()
    vaulted = [r[0] for r in lib.db.query("SELECT photo_id FROM DeletedFiles WHERE purged_timestamp IS NULL "
                                          "AND COALESCE(is_restored, 0) = 0")]
    if op == "import" or not alive:
        lib.import_photo()
    elif op == "edit":
        lib.edit(rng.choice(alive))
    elif op == "delete":
        lib.delete(rng.choice(alive))
    elif op == "purge" and vaulted:
        lib.purge(rng.choice(vaulted))
    elif op == "rename":
        pid = rng.choice(alive)
        lib.rename(pid, f"renamed-{pid}-{rng.randrange(10**6)}.jpg")
    elif op == "sidecar":
        lib.sidecar(f"{rng.randrange(2000, 2020)}/side-{rng.randrange(10**6)}.xmp")


def _faulty(server, rng: random.Random) -> FaultyFS:  # type: ignore[no-untyped-def]
    fs = FaultyFS(server)
    kind = rng.choice(["gone", "full", "rename", "eio", "free"])
    if kind == "gone":
        fs.gone_after = rng.randrange(1, 300)
    elif kind == "full":
        fs.full_after = rng.randrange(0, 40_000)
    elif kind == "rename":
        fs.rename_noop = True
    elif kind == "eio":
        fs.write_errno = errno.EIO
    else:
        fs.free = rng.randrange(0, 10_000_000)
    return fs


def scenario(tmp_path, seed: int, steps: int) -> None:  # type: ignore[no-untyped-def]
    rng = random.Random(seed)
    lib = Lib(tmp_path / f"laptop-{seed}", seed=seed)
    populate(lib, 10, sidecars=2)
    server = tmp_path / f"server-{seed}"
    server.mkdir()
    root = server / _layout.FOLDER_NAME
    inv = Invariants(root)
    try:
        for _ in range(steps):
            op = rng.choice(OPS)
            if op == "backup":
                _run.run(lib.env(server))
            elif op == "crash":
                _fs.set_point_hook(kill_at(rng.choice(_fs.STEPS), rng.choice([1, 1, 2])))
                try:
                    with pytest.MonkeyPatch.context() as mp:
                        crash(mp)
                        try:
                            _run.run(lib.env(server))
                        except Killed:
                            pass
                finally:
                    _fs.set_point_hook(None)
            elif op == "fault":
                _run.run(lib.env(server, _faulty(server, rng)))
            elif op == "rot":
                here = set(lib.truth().values())     # the server damages a file the laptop still has
                objs = sorted(p for p in (root / "objects").rglob("*") if p.is_file() and p.name in here)
                if objs:
                    flip_byte(rng.choice(objs))
                    # Found and copied again by the next check. A lock left by an earlier crash is waited
                    # out first (it is taken over when stale), as the app's next attempts would.
                    for _ in range(3):
                        if _check.run(lib.env(server))["outcome"] != "stopped":
                            break
                        time.sleep(FAST_LOCK["stale"] + 0.1)
            elif op == "check":
                _check.run(lib.env(server))
            else:
                _change(lib, rng, op)
            inv.check()
        converge(lib, server, inv)
        assert (ARCHIVE, "") not in inv.latest().checked
    finally:
        _fs.set_point_hook(None)
        lib.close()


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_random_changes_crashes_and_faults(tmp_path, seed):
    scenario(tmp_path, seed, 18)


@pytest.mark.skipif(not SLOW, reason="slow: set PYPHOTO_SLOW_TESTS=1")
@pytest.mark.parametrize("seed", range(100, 140))
def test_random_changes_crashes_and_faults_long(tmp_path, seed):
    scenario(tmp_path, seed, 45)
