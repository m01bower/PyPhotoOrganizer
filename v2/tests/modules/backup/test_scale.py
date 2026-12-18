"""Scale (D-45): 10,000 small files backed up, a run with nothing new, a run with a few changes, and a
restore, with the time and the Python memory each took. Slow: PYPHOTO_SLOW_TESTS=1 (the normal suite runs
the same steps on 1,000 files). Numbers are printed (pytest -s) for the report."""
from __future__ import annotations

import os
import time
import tracemalloc

import pytest

from core.backup import _layout, _restore, _run
from core.backup._fs import FS
from core.shared import storage
from tests.modules.backup.faults import Invariants
from tests.modules.backup.library import Lib, populate

SLOW = bool(os.environ.get("PYPHOTO_SLOW_TESTS"))


def _measure(label: str, fn):  # type: ignore[no-untyped-def]
    tracemalloc.start()
    t = time.perf_counter()
    out = fn()
    took = time.perf_counter() - t
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print(f"\n{label}: {took:.1f} s, peak Python memory {peak / 2**20:.1f} MiB")
    return out, took, peak


@pytest.mark.parametrize("files", [10_000 if SLOW else 1_000])
def test_many_small_files(tmp_path, files):
    lib = Lib(tmp_path / "laptop")
    try:
        populate(lib, files, sidecars=0, size=300)
        server = tmp_path / "server"
        server.mkdir()
        root = server / _layout.FOLDER_NAME
        first, took, peak = _measure(f"first backup of {files:,} files", lambda: _run.run(lib.env(server)))
        assert first["outcome"] == "checked" and first["files_copied"] == files
        assert peak < 400 * 2**20
        again, took_again, _ = _measure("a run with nothing new", lambda: _run.run(lib.env(server)))
        assert again["outcome"] == "nothing_new" and again["files_copied"] == 0
        assert took_again < max(30.0, took / 2)
        for pid in range(1, 11):
            lib.edit(pid)
        changed, _, _ = _measure("a run with 10 edits", lambda: _run.run(lib.env(server)))
        assert changed["outcome"] == "checked" and changed["files_copied"] == 10
        Invariants(root).check()
        out, _, _ = _measure("restore", lambda: _restore.restore(
            FS(), root, changed["snapshot_id"], tmp_path / "restored", storage.machine_id(),
            lambda d, t, m: None, lambda: False))
        assert out["hashes_match"] and out["files_restored"] == len(lib.truth()) and out["files_failed"] == 0
    finally:
        lib.close()
