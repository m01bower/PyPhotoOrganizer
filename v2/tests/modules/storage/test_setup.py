"""CC-059: the first-start setup makes PhotoVault, VideoVault, PhotoRevisions and DeletedVault under one
base folder (or where each is put), checks each before anything is made, records nothing when a step
fails, and an import never files into an archive folder that is not there."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.shared import fakes, runtime
from core.shared import storage as shared_storage
from core.storage import _find, _setup
from core.storage import service as storage

NAMES = {"archive": "PhotoVault", "video": "VideoVault", "prior_revision": "PhotoRevisions",
         "delete_vault": "DeletedVault"}


def _error(fn, *args):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args)
    return e.value


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def empty(tmp_path):
    """A new database, every module real, no storage root yet."""
    fakes.reset()
    db = create_database(tmp_path / "new.db")
    runtime.start_engine(db, standins=set())
    yield db
    runtime.stop_engine()


def _four(base: Path, **moved: Path) -> list[dict]:
    return [{"kind": k, "name": n, "path": str(moved.get(k, base / n))} for k, n in NAMES.items()]


def _roots(db) -> list:  # type: ignore[no-untyped-def]
    return db.query("SELECT * FROM StorageRoots ORDER BY id")


def test_a_new_library_needs_setup_and_suggests_the_four_under_a_base(empty, ctx, tmp_path):
    s = storage.get_setup(ctx, str(tmp_path / "Base"))
    assert s["needed"] and s["archived_files"] == 0 and s["base"] == str(tmp_path / "Base")
    assert [(f["kind"], f["name"], f["path"]) for f in s["folders"]] == \
        [(k, n, str(tmp_path / "Base" / n)) for k, n in NAMES.items()]
    assert all(f["problem"] is None and not f["exists"] and f["free_bytes"] for f in s["folders"])
    assert not (tmp_path / "Base").exists()                                     # looking makes nothing
    default = storage.get_setup(ctx)["base"]
    assert Path(default).name == "PyPhotoOrganizer" and os.path.isabs(default)


def test_the_suggested_base_is_home_unless_another_disk_has_clearly_more(monkeypatch, tmp_path):
    assert _setup._disk_places()[0] == Path.home()                 # ~/PyPhotoOrganizer, not ~/Pictures (2026-12-18)
    home, big = tmp_path / "home", tmp_path / "big"
    home.mkdir(parents=True)
    big.mkdir()
    monkeypatch.setattr(_setup, "_disk_places", lambda: [home, big])
    free = {str(home): 100, str(big): 110}
    monkeypatch.setattr(_setup, "_disk_of", lambda p: (len(str(p)), free[str(p)]))
    assert _setup.suggested_base() == str(home / "PyPhotoOrganizer")          # 10% more is not enough
    free[str(big)] = 200
    assert _setup.suggested_base() == str(big / "PyPhotoOrganizer")


def test_fresh_setup_makes_the_folders_and_records_the_roots(empty, ctx, tmp_path):
    base = tmp_path / "Pictures" / "PyPhotoOrganizer"
    made = storage.set_up_folders(ctx, _four(base), [])
    assert [(r["kind"], r["name"], r["status"], r["located_here"]) for r in made] == \
        [(k, n, "active", True) for k, n in NAMES.items()]
    for r in made:
        where = shared_storage.root_location(empty, r["root_id"])
        assert where == base / r["name"] and where.is_dir() and [x.name for x in where.iterdir()] == [_find.MARKER]   # write check cleaned up; the mark (CC-083)
    assert sorted(p.name for p in base.iterdir()) == sorted(NAMES.values())
    assert not any(p.name.endswith((" - Delete vault", " - Prior revisions")) for p in base.parent.iterdir())
    assert storage.get_videos_on_own_disks(ctx) is True
    changes = empty.query("SELECT target_type, field FROM ChangeLog WHERE target_type IN ('storage_root', 'setting')")
    assert sum(1 for c in changes if c["field"] == "created") == 4 and sum(1 for c in changes if c["field"] == "location") == 4
    # the special roots are the ones in use, and the delete vault counts as its own folder
    vault = storage.get_root_in_use(ctx, "delete_vault")
    assert not vault["created"] and vault["root"]["name"] == "DeletedVault" and vault["untidy"] is False
    assert storage.get_root_in_use(ctx, "prior_revision")["root"]["name"] == "PhotoRevisions"
    # Settings shows the four with their places afterwards
    s = storage.get_setup(ctx)
    assert not s["needed"]
    assert [(f["name"], f["path"], f["in_use"], f["there"]) for f in s["folders"]] == \
        [(n, str(base / n), True, True) for n in NAMES.values()]


def test_one_folder_on_another_place_and_renamed(empty, ctx, tmp_path):
    other = tmp_path / "other disk" / "Movies"
    folders = _four(tmp_path / "Base", video=other)
    folders[0]["name"] = "Family photos"
    folders[0]["path"] = str(tmp_path / "Base" / "Family photos")
    made = storage.set_up_folders(ctx, folders, [])
    assert made[0]["name"] == "Family photos" and (tmp_path / "Base" / "Family photos").is_dir()
    assert shared_storage.root_location(empty, made[1]["root_id"]) == other and other.is_dir()


def test_an_existing_empty_folder_is_used(empty, ctx, tmp_path):
    (tmp_path / "Base" / "PhotoVault").mkdir(parents=True)
    checks = storage.preview_setup(ctx, _four(tmp_path / "Base"))
    assert checks[0]["exists"] and checks[0]["files"] == 0 and checks[0]["folders"] == 0 and checks[0]["problem"] is None
    storage.set_up_folders(ctx, _four(tmp_path / "Base"), [])
    assert len(_roots(empty)) == 4


def test_a_folder_with_things_in_it_needs_the_operators_yes(empty, ctx, tmp_path):
    vault = tmp_path / "Base" / "PhotoVault"
    (vault / "old").mkdir(parents=True)
    for i in range(3):
        (vault / "old" / f"{i}.jpg").write_bytes(b"x")
    checks = storage.preview_setup(ctx, _four(tmp_path / "Base"))
    assert (checks[0]["files"], checks[0]["folders"], checks[0]["counted_all"]) == (3, 1, True)
    e = _error(storage.set_up_folders, ctx, _four(tmp_path / "Base"), [])
    assert e.code is ErrorCode.PRECONDITION_FAILED
    assert e.details == {"needs": "confirm", "kind": "archive", "files": 3, "folders": 1}
    assert _roots(empty) == [] and not (tmp_path / "Base" / "VideoVault").exists()     # nothing made or recorded
    storage.set_up_folders(ctx, _four(tmp_path / "Base"), ["archive"])
    assert len(_roots(empty)) == 4 and (vault / "old" / "0.jpg").is_file()             # their files untouched


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="permissions on a POSIX disk, not as root")
def test_a_folder_that_cannot_be_written_to_is_refused(empty, ctx, tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        checks = storage.preview_setup(ctx, _four(tmp_path / "Base", delete_vault=locked / "DeletedVault"))
        assert "cannot be written to" in checks[3]["problem"]
        e = _error(storage.set_up_folders, ctx, _four(tmp_path / "Base", delete_vault=locked / "DeletedVault"), [])
        assert e.code is ErrorCode.INVALID_INPUT and e.details["kind"] == "delete_vault"
        assert _roots(empty) == [] and not (tmp_path / "Base").exists()
    finally:
        locked.chmod(0o700)


def test_nested_duplicate_relative_and_network_folders_are_refused(empty, ctx, tmp_path, monkeypatch):
    base = tmp_path / "Base"
    same = storage.preview_setup(ctx, _four(base, video=base / "PhotoVault"))
    assert "same folder as VideoVault" in same[0]["problem"] and "same folder as PhotoVault" in same[1]["problem"]
    nested = storage.preview_setup(ctx, _four(base, delete_vault=base / "PhotoVault" / "DeletedVault"))
    assert "inside PhotoVault" in nested[3]["problem"] and "DeletedVault is inside it" in nested[0]["problem"]
    rel = storage.preview_setup(ctx, _four(base, video=Path("Movies")))
    assert "full path" in rel[1]["problem"]
    unc = [dict(f) for f in _four(base)]
    unc[2]["path"] = "//server/share/PhotoRevisions"
    assert "network share" in storage.preview_setup(ctx, unc)[2]["problem"]
    monkeypatch.setattr(_setup, "_mounts", lambda: [(str(tmp_path / "nas"), "cifs"), ("/", "ext4")])
    nas = storage.preview_setup(ctx, _four(base, video=tmp_path / "nas" / "VideoVault"))
    assert "network share" in nas[1]["problem"] and nas[0]["problem"] is None
    bad = _four(base)
    bad[0]["name"] = "a/b"
    assert "cannot be a folder name" in storage.preview_setup(ctx, bad)[0]["problem"]
    (tmp_path / "afile").write_text("x")
    assert "a file" in storage.preview_setup(ctx, _four(base, video=tmp_path / "afile"))[1]["problem"]
    e = _error(storage.set_up_folders, ctx, _four(base, video=base / "PhotoVault"), [])
    assert e.code is ErrorCode.INVALID_INPUT and _roots(empty) == [] and not base.exists()
    assert _error(storage.preview_setup, ctx, _four(base)[:3]).code is ErrorCode.INVALID_INPUT


def test_a_failure_part_way_records_nothing_and_removes_what_it_made(empty, ctx, tmp_path, monkeypatch):
    base = tmp_path / "Base"
    real = _setup._write_check

    def fails_on_deleted(path: Path) -> None:
        if path.name == "DeletedVault":
            raise OSError(28, "No space left on device")
        real(path)
    monkeypatch.setattr(_setup, "_write_check", fails_on_deleted)
    e = _error(storage.set_up_folders, ctx, _four(base), [])
    assert e.code is ErrorCode.EXTERNAL_FAILED and "DeletedVault" in e.message and "Nothing was set up" in e.message
    assert _roots(empty) == [] and not base.exists()
    assert empty.query("SELECT 1 FROM ChangeLog WHERE target_type = 'storage_root'") == []

    monkeypatch.setattr(_setup, "_write_check", real)

    def record_fails(ctx, chosen):  # type: ignore[no-untyped-def]
        raise OSError("disk went away")
    monkeypatch.setattr(_setup, "_record", record_fails)
    (base / "PhotoVault").mkdir(parents=True)              # there before: left alone
    assert _error(storage.set_up_folders, ctx, _four(base), []).code is ErrorCode.EXTERNAL_FAILED
    assert [p.name for p in base.iterdir()] == ["PhotoVault"] and _roots(empty) == []


def test_setup_replaces_an_archive_that_is_gone_but_not_one_that_holds_photos(empty, ctx, tmp_path):
    gone = tmp_path / "PhotoDB"
    gone.mkdir()
    rid = storage.create_storage_root(ctx, {"kind": "archive", "name": "Photos"})["root_id"]
    storage.set_root_location(ctx, rid, str(gone))
    assert not storage.get_setup(ctx)["needed"]
    gone.rmdir()
    assert storage.get_setup(ctx, str(tmp_path / "New"))["needed"]                 # folder gone, nothing archived
    made = storage.set_up_folders(ctx, _four(tmp_path / "New"), [])
    assert storage.get_storage_root(ctx, rid)["status"] == "retired"
    assert [r["kind"] for r in storage.list_storage_roots(ctx)["items"] if r["status"] == "active"] == list(NAMES)
    assert len(made) == 4
    e = _error(storage.set_up_folders, ctx, _four(tmp_path / "Again"), [])
    assert e.code is ErrorCode.CONFLICT and not (tmp_path / "Again").exists()


# -- an import never files into a missing archive folder ---------------------------------------


def test_import_refuses_when_the_archive_folder_is_not_there(empty, ctx, tmp_path, monkeypatch):
    from core.imports import _sources
    monkeypatch.setattr(_sources.exiftool, "available", lambda: True)
    e = _sources._no_archive()
    assert e.details == {"needs": "setup"}
    storage.set_up_folders(ctx, _four(tmp_path / "Base"), [])
    shutil.rmtree(tmp_path / "Base" / "PhotoVault")
    e = _sources._no_archive()
    assert e.code is ErrorCode.PRECONDITION_FAILED and e.details["needs"] == "archive_folder"
    assert e.message == (f"The PhotoVault folder {tmp_path / 'Base' / 'PhotoVault'} isn't there. Connect the disk "
                         "or choose its place in Settings, Archive and disks")
    assert not _sources._archive_has_room()


def test_filing_into_a_missing_archive_folder_fails_loudly_and_makes_nothing(empty, ctx, tmp_path):
    from core.archive import _store
    storage.set_up_folders(ctx, _four(tmp_path / "Base"), [])
    archive = tmp_path / "Base" / "PhotoVault"
    rid = empty.query_one("SELECT id FROM StorageRoots WHERE kind = 'archive' AND status = 'active'")[0]
    source = tmp_path / "IMG_1.jpg"
    source.write_bytes(b"photo")
    tmp = _store.copy_to_part(empty, source, rid, "2019/06/14", None)          # there: works
    tmp.unlink()
    shutil.rmtree(archive)
    e = _error(_store.copy_to_part, empty, source, rid, "2019/06/14", None)
    assert e.code is ErrorCode.EXTERNAL_FAILED and "PhotoVault folder" in e.message and "isn't there" in e.message
    assert not archive.exists()                                                  # never made again silently


def test_a_whole_import_into_a_missing_archive_folder_reports_each_file_failed(tmp_path, monkeypatch):
    """Even when the check before the import is passed (the disk unplugged just after), filing fails each
    file with the reason and never makes the archive folder again."""
    from core.imports import _sources
    from core.imports import service as imports
    from tests import photo_factory, real_import
    real_import.start(tmp_path)
    try:
        ctx = RequestContext.new("test")
        card = tmp_path / "card"
        card.mkdir()
        photo_factory.make_photo(card / "IMG_0001.jpg")
        archive = tmp_path / "archive"
        archive.rmdir()
        with pytest.raises(ServiceError) as refused:
            imports.start_import(ctx, {"sources": [{"root_id": imports.add_import_source(
                ctx, str(card), name="Card", kind="card")["root_id"]}]})
        assert refused.value.details["needs"] == "archive_folder" and "isn't there" in refused.value.message
        monkeypatch.setattr(_sources, "_archive_has_room", lambda: True)
        rid = runtime.db().query_one("SELECT id FROM StorageRoots WHERE kind = 'source'")[0]
        job = imports.start_import(ctx, {"sources": [{"root_id": rid}]})
        runtime.jobs().wait(job, timeout=120)
        rows = runtime.db().query("SELECT step, problem FROM ImportStaging")
        assert [r["step"] for r in rows] == ["failed"] and "isn't there" in rows[0]["problem"]
        assert runtime.db().query("SELECT 1 FROM UniquePhotos WHERE root_id IS NOT NULL") == []
        result = runtime.db().query_one("SELECT result FROM Jobs WHERE id = ?", (job,))[0]
        assert '"failed"' in result and "isn't there" in result
        assert not archive.exists()
    finally:
        runtime.stop_engine()
