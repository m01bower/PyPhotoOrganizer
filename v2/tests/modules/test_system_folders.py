"""CC-078: every place the engine takes a folder refuses system and hidden folders in plain words, even when
a screen sends one (a GTK picker handing back the highlighted "$Windows.~WS"), and nothing is made there."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.albumexport import _settings as album_export
from core.backup import _api as backup_api
from core.backup import service as backup
from core.backup._fs import FS
from core.checkout import _common as checkout
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.imports import service as imports
from core.shared import fakes, runtime
from core.storage import service as storage

NAMES = {"archive": "PhotoVault", "video": "VideoVault", "prior_revision": "PhotoRevisions",
         "delete_vault": "DeletedVault"}


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def disk(tmp_path):
    """A Windows disk as Linux shows it: its own folders, the hidden ones first."""
    d = tmp_path / "Windows-SSD"
    for name in ("$Windows.~WS", "$Recycle.Bin", ".Trash-1000", "System Volume Information", "Windows", "Users"):
        (d / name).mkdir(parents=True)
    return d


@pytest.fixture
def engine(tmp_path):
    fakes.reset()
    db = create_database(tmp_path / "new.db")
    runtime.start_engine(db, standins=set())
    yield db
    runtime.stop_engine()
    backup_api.FS_FACTORY = FS
    for j in list(backup_api._journals.values()):
        j.close()
    backup_api._journals.clear()


def _refused(fn, *args, **kwargs) -> ServiceError:  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args, **kwargs)
    assert e.value.code is ErrorCode.INVALID_INPUT, e.value
    assert "system folder" in e.value.message, e.value.message
    return e.value


def _untouched(disk: Path) -> None:
    for p in disk.iterdir():
        assert list(p.iterdir()) == [], p                               # nothing was made in any of them


@pytest.mark.parametrize("bad", ["$Windows.~WS", "$Recycle.Bin", ".Trash-1000", "System Volume Information"])
def test_setup_refuses_them_for_the_four_folders_and_the_database(engine, ctx, disk, bad):
    four = [{"kind": k, "name": n, "path": str(disk / bad / n)} for k, n in NAMES.items()]
    checks = storage.preview_setup(ctx, four)
    assert all(c["problem"] and "system folder" in c["problem"] for c in checks)
    with pytest.raises(ServiceError):
        storage.set_up_folders(ctx, four, [])
    assert storage.preview_database_place(ctx, str(disk / bad))["problem"]
    _untouched(disk)


def test_a_root_location_is_refused_there(engine, ctx, disk):
    root = storage.create_storage_root(ctx, {"kind": "backup", "name": "Backup"})
    _refused(storage.set_root_location, ctx, root["root_id"], str(disk / "$Windows.~WS"))
    _refused(storage.set_root_location, ctx, root["root_id"], str(disk / ".Trash-1000"))
    _untouched(disk)


def test_import_sources_and_watched_folders_are_refused_there(engine, ctx, disk):
    _refused(imports.add_import_source, ctx, str(disk / "$Recycle.Bin"), None, "folder")
    _refused(imports.add_watched_folder, ctx, str(disk / "$Windows.~WS"))
    _refused(imports.add_watched_folder, ctx, str(disk / ".Trash-1000"))
    assert imports.list_watched_folders(ctx)["folders"] == []
    _untouched(disk)


def test_export_targets_are_refused_there(engine, ctx, disk):
    _refused(album_export._check_folder, str(disk / "$Windows.~WS" / "Frame"))
    _refused(checkout.export_root, ctx, runtime.db(), str(disk / "System Volume Information" / "Export"))
    _untouched(disk)


def test_backup_is_refused_there(engine, ctx, disk):
    _refused(backup.set_backup_folder, ctx, str(disk / "$Windows.~WS"))
    assert "system folder" in backup.check_backup_place(ctx, str(disk / "$Recycle.Bin"))["problem"]
    with pytest.raises(ServiceError):
        backup.set_backup_place(ctx, str(disk / "$Windows.~WS"), True)
    _untouched(disk)
