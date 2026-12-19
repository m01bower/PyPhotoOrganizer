"""CC-083 follow-up: the app's own files in its folders. The folder's mark (.pyphotoorganizer-folder.json) and ExifTool's
temporary file (<name>_exiftool_tmp) are never taken for photos by a scan (backup, import, the "empty folder"
check of a chosen place, Setup's count); a folder set up before marks existed gets its mark once at start; a
temporary file ExifTool left beside an intact archive file when the app stopped half way through a write is
removed at start (and before the next write of that file), and nothing else is. Temporary folders only."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.backup import _fs as backup_fs
from core.backup import _scan as backup_scan
from core.contracts.context import RequestContext
from core.db import create_database
from core.db.connection import open_database, utc_now
from core.filewriter import service as fw
from core.imports import _scan as import_scan
from core.shared import exiftool, fakes, runtime, storage as shared_storage
from core.storage import _find
from core.storage import service as storage
from tests import real_import
from tests.photo_factory import make_photo

NAMES = {"archive": "PhotoVault", "video": "VideoVault", "prior_revision": "PhotoRevisions",
         "delete_vault": "DeletedVault"}


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


def _restart(path: Path) -> None:
    runtime.stop_engine()
    runtime.start_engine(open_database(path), standins=set())


def test_is_app_file_names_only_the_mark_and_exiftools_temporary_file():
    assert shared_storage.is_app_file(".pyphotoorganizer-folder.json")
    assert shared_storage.is_app_file(".pyphotoorganizer-folder.json.part")
    assert shared_storage.is_app_file("2019-06-14-103000.jpg_exiftool_tmp")
    for name in ("IMG_0001.JPG", "pyphotoorganizer-folder.json", "a_exiftool_tmp.jpg", "notes.json", ".DS_Store"):
        assert not shared_storage.is_app_file(name), name


def test_folders_set_up_before_marks_get_their_mark_once_at_start(tmp_path, ctx):
    fakes.reset()
    db_path = tmp_path / "db" / "lib.db"
    db_path.parent.mkdir()
    create_database(db_path).close()
    runtime.start_engine(open_database(db_path), standins=set())
    try:
        base = tmp_path / "PyPhotoOrganizer"
        ids = {r["kind"]: r["root_id"] for r in storage.set_up_folders(
            ctx, [{"kind": k, "name": n, "path": str(base / n)} for k, n in NAMES.items()], [])}
        for n in ("PhotoVault", "DeletedVault"):
            (base / n / _find.MARKER).unlink()                     # as Setup left them before CC-083
        other = '{"app": "PyPhotoOrganizer", "kind": "video", "root_id": 99, "created": "2001-01-01T00:00:00Z"}'
        (base / "VideoVault" / _find.MARKER).write_text(other)    # a mark that is not this root's: left alone
        _restart(db_path)
        for kind in ("archive", "delete_vault"):
            data = _find._read_mark(base / NAMES[kind])
            assert data is not None and data["root_id"] == ids[kind] and data["kind"] == kind
        assert (base / "VideoVault" / _find.MARKER).read_text() == other
        stamp = (base / "PhotoVault" / _find.MARKER).stat().st_mtime_ns
        _restart(db_path)
        assert (base / "PhotoVault" / _find.MARKER).stat().st_mtime_ns == stamp      # once: never written again
    finally:
        runtime.stop_engine()


def test_a_named_folder_holding_only_its_mark_is_used_as_it_is(tmp_path, ctx):
    fakes.reset()
    runtime.start_engine(create_database(tmp_path / "lib.db"), standins=set())
    try:
        named = tmp_path / "Delete vault"
        named.mkdir()
        (named / _find.MARKER).write_text("{}")
        assert storage.preview_root_place(ctx, "delete_vault", str(named)) == str(named)    # never two levels
        (named / "a.jpg_exiftool_tmp").write_bytes(b"x")
        assert storage.preview_root_place(ctx, "delete_vault", str(named)) == str(named)
        (named / "photo.jpg").write_bytes(b"x")
        assert storage.preview_root_place(ctx, "delete_vault", str(named)) == str(named / "Delete vault")
    finally:
        runtime.stop_engine()


def test_the_backup_scan_and_the_import_walk_leave_the_apps_files_out(tmp_path):
    folder = tmp_path / "PhotoVault"
    (folder / "2019").mkdir(parents=True)
    (folder / "2019" / "a.jpg").write_bytes(b"photo")
    (folder / _find.MARKER).write_text("{}")
    (folder / "2019" / "a.jpg_exiftool_tmp").write_bytes(b"half written")
    s = backup_scan.Scan(roots={1: backup_scan.Root(1, "archive", "Photos", "active", folder)}, records={})
    backup_scan.walk(backup_fs.FS(), s, set())
    assert sorted(rel for _, rel in s.files) == ["2019/a.jpg"]

    opts = import_scan.WalkOptions(frozenset({".jpg"}), (".xmp",), False, True, frozenset())
    found = list(import_scan.walk(folder, opts))
    assert [(f.path.name, f.status) for f in found] == [("a.jpg", "Staged")]   # not even counted as skipped


@pytest.mark.skipif(not exiftool.available(), reason="needs ExifTool")
def test_exiftools_leftover_beside_an_intact_file_is_removed_at_start(tmp_path, ctx):
    real_import.start(tmp_path / "lib")
    try:
        card = tmp_path / "card"
        for n in range(3):
            make_photo(card / f"IMG_000{n}.JPG", taken=f"2016-08-2{n} 14:30:00")
        ids = real_import.run(ctx, card)
        db = runtime.db()
        rows = {name: db.query_one("SELECT root_id, relative_path FROM UniquePhotos WHERE photo_id = ? AND "
                                   "relative_path IS NOT NULL", (pid,)) for name, pid in ids.items()}
        path = {name: shared_storage.resolve(db, r[0], r[1]) for name, r in rows.items()}
        # a write stopped half way: its changes still wait, ExifTool's temporary file is beside the file
        db.write(lambda c: c.executemany("INSERT INTO PendingFileWrites (photo_id, field, queued_timestamp) "
                                         "VALUES (?, 'favourite', ?)", [(pid, utc_now()) for pid in ids.values()]))
        intact, changed, other = path["IMG_0000.JPG"], path["IMG_0001.JPG"], path["IMG_0002.JPG"]
        for p in (intact, changed):
            Path(f"{p}_exiftool_tmp").write_bytes(b"half written")
        with changed.open("ab") as f:                       # not the file recorded: left for the operator
            f.write(b"changed by another program")
        near = other.with_name(other.name + "_exiftool_tmp.bak")
        near.write_bytes(b"not exactly the pattern")
        _restart(tmp_path / "lib" / "real.db")
        assert not Path(f"{intact}_exiftool_tmp").exists() and intact.is_file()
        assert Path(f"{changed}_exiftool_tmp").exists() and near.exists()
    finally:
        runtime.stop_engine()


@pytest.mark.skipif(not exiftool.available(), reason="needs ExifTool")
def test_a_leftover_does_not_stop_the_next_write(tmp_path, ctx):
    real_import.start(tmp_path / "lib")
    try:
        make_photo(tmp_path / "card" / "IMG_0001.JPG")
        pid = real_import.run(ctx, tmp_path / "card")["IMG_0001.JPG"]
        db = runtime.db()
        r = db.query_one("SELECT root_id, relative_path FROM UniquePhotos WHERE photo_id = ? AND relative_path IS "
                         "NOT NULL", (pid,))
        path = shared_storage.resolve(db, r[0], r[1])
        Path(f"{path}_exiftool_tmp").write_bytes(b"half written")
        fw.run_queue_writes(ctx, [pid], ["photo_id"])
        real_import.wait_for_background_jobs()
        assert fw.get_pending_writes_summary(ctx)["photos"] == 0
        assert not Path(f"{path}_exiftool_tmp").exists()
        assert sorted(p.name for p in path.parent.iterdir()) == [path.name]
    finally:
        runtime.stop_engine()

