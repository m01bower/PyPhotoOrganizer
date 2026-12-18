"""Restore round trips (D-45, rule 10): a generated library of a few thousand files is backed up, changed,
backed up again, and each snapshot restored into a new folder, then opened and proven: counts, albums,
dates and every file's hash. Also the stand-alone restore script, names this disk cannot hold as they
were, and restoring one damaged file."""
from __future__ import annotations

import hashlib
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

from core.backup import _layout, _restore, _run
from core.backup._fs import FS
from core.db.connection import open_database
from core.shared import storage
from tests.modules.backup.faults import Invariants, manifest_of
from tests.modules.backup.library import ARCHIVE, Lib, populate, sha

NOTHING = (lambda d, t, m: None, lambda: False)


def _tree(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def big(tmp_path):
    lib = Lib(tmp_path / "laptop")
    populate(lib, 2000, sidecars=50, size=800)
    server = tmp_path / "server"
    server.mkdir()
    yield lib, server
    lib.close()


@pytest.fixture
def small(tmp_path):
    lib = Lib(tmp_path / "laptop")
    populate(lib, 150, sidecars=10, size=800)
    server = tmp_path / "server"
    server.mkdir()
    yield lib, server
    lib.close()


def test_round_trip_of_two_snapshots(big, tmp_path):
    lib, server = big
    root = server / _layout.FOLDER_NAME
    first = _run.run(lib.env(server))
    assert first["outcome"] == "checked"
    truth_one = lib.truth()
    photos_one = lib.db.query_one("SELECT COUNT(*) FROM PhotoIds")[0]
    for pid in range(1, 40):
        lib.edit(pid)
    for pid in range(40, 60):
        lib.delete(pid)
    lib.import_photo(rel="2020/01/new.jpg")
    second = _run.run(lib.env(server))
    assert second["outcome"] == "checked"
    Invariants(root).check()
    for snap_id, truth, photos in ((first["snapshot_id"], truth_one, photos_one),
                                   (second["snapshot_id"], lib.truth(), photos_one + 1)):
        dest = tmp_path / f"restored-{snap_id[-8:]}"
        out = _restore.restore(FS(), root, snap_id, dest, storage.machine_id(), *NOTHING)
        assert out["integrity"] and out["counts_match"] and out["hashes_match"], out
        assert out["files_failed"] == 0 and out["renamed"] == [] and out["photos"] == photos and out["albums"] == 1
        # Every file is where the restored database says its disk is, with the bytes backed up.
        restored = open_database(Path(out["database"]))
        try:
            locations = {r[0]: Path(r[1]) for r in restored.query(
                "SELECT root_id, path FROM RootLocations WHERE machine_id = ?", (storage.machine_id(),))}
            for (rid, rel), digest in truth.items():
                assert sha(locations[rid].joinpath(*rel.split("/")).read_bytes()) == digest
            for row in restored.query("SELECT u.root_id, u.relative_path, u.file_hash FROM UniquePhotos u WHERE "
                                      "u.root_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE "
                                      "d.file_hash = u.file_hash AND COALESCE(d.is_restored, 0) = 0)"):
                assert sha(locations[row[0]].joinpath(*row[1].split("/")).read_bytes()) == row[2]
            dates = restored.query("SELECT photo_id, create_datetime FROM UniquePhotos ORDER BY file_hash")
            live = lib.db.query("SELECT photo_id, create_datetime FROM UniquePhotos ORDER BY file_hash")
            if snap_id == second["snapshot_id"]:
                assert [tuple(r) for r in dates] == [tuple(r) for r in live]
        finally:
            restored.close()


def test_restore_without_the_app(small, tmp_path):
    lib, server = small
    assert _run.run(lib.env(server))["outcome"] == "checked"
    dest = tmp_path / "by-script"
    script = server / _layout.FOLDER_NAME / "restore_without_the_app.py"
    done = subprocess.run([sys.executable, "-I", str(script), str(server), str(dest)], capture_output=True, text=True,
                          timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "every checksum matches" in done.stdout
    got = _tree(dest / "files")
    want = {f"{rid} {name}/{rel}": digest for (rid, rel), digest in lib.truth().items()
            for name in [{1: "Archive disk", 2: "Prior revisions", 3: "Delete vault"}[rid]]}
    assert got == want


def test_names_this_disk_cannot_hold(tmp_path, monkeypatch):
    lib = Lib(tmp_path / "laptop")
    lib.import_photo(rel="2012/07/IMG_A.jpg")
    lib.import_photo(rel="2012/07/img_a.jpg")
    lib.import_photo(rel=f"2012/07/{unicodedata.normalize('NFD', 'Café')}.jpg")
    server = tmp_path / "server"
    server.mkdir()
    sid = _run.run(lib.env(server))["snapshot_id"]
    real_init = _restore._Names.__init__

    def case_folding(self, fs, folder):  # type: ignore[no-untyped-def]
        real_init(self, fs, folder)
        self.fold_case = True                                  # restoring onto a Windows or Mac disk
    monkeypatch.setattr(_restore._Names, "__init__", case_folding)
    out = _restore.restore(FS(), server / _layout.FOLDER_NAME, sid, tmp_path / "r", storage.machine_id(), *NOTHING)
    assert out["hashes_match"] and out["files_failed"] == 0
    assert len(out["renamed"]) == 1 and "(2)" in out["renamed"][0]["to"]
    assert (ARCHIVE, "2012/07/Café.jpg") in manifest_of(_layout.find_latest(FS(), server / _layout.FOLDER_NAME))
    lib.close()


def test_restore_refuses_a_damaged_snapshot_file_list(small, tmp_path):
    lib, server = small
    sid = _run.run(lib.env(server))["snapshot_id"]
    ref = _layout.find_latest(FS(), server / _layout.FOLDER_NAME)
    data = bytearray((ref.folder / "files.json.gz").read_bytes())
    data[10] ^= 1
    (ref.folder / "files.json.gz").write_bytes(bytes(data))
    from core.contracts.errors import ServiceError
    with pytest.raises(ServiceError):
        _restore.restore(FS(), server / _layout.FOLDER_NAME, sid, tmp_path / "r", storage.machine_id(), *NOTHING)
