"""CC-026: every archive has a delete vault and a prior revisions folder, a place chosen by hand gets
its own named folder, and a vault set up by hand before that can be tidied into its own folder."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.shared import fakes, runtime
from core.shared import storage as shared_storage
from core.storage import _defaults
from core.storage import _find
from core.storage import service as storage
from core.vault import service as vault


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


@pytest.fixture
def sample(tmp_path, sample_library_template):
    """The sample library (archive disk A at library/archive-a, the delete vault at library/vault)."""
    from tests import sample_library
    fakes.reset()
    db = sample_library.install(sample_library_template, tmp_path)
    runtime.start_engine(db, standins={"ratings"})
    yield db
    runtime.stop_engine()


def _archive(ctx, folder: Path) -> int:  # type: ignore[no-untyped-def]
    folder.mkdir(parents=True, exist_ok=True)
    rid = storage.create_storage_root(ctx, {"kind": "archive", "name": "Photos"})["root_id"]
    storage.set_root_location(ctx, rid, str(folder))
    return rid


def _where(db, root_id: int) -> Path:  # type: ignore[no-untyped-def]
    return shared_storage.root_location(db, root_id)


def _active(ctx, kind: str) -> list:  # type: ignore[no-untyped-def]
    return [r for r in storage.list_storage_roots(ctx, kind=kind)["items"] if r["status"] == "active"]


# -- a fresh archive ------------------------------------------------------------------------------


def test_a_fresh_archive_gets_a_delete_vault_and_prior_revisions_beside_it(empty, ctx, tmp_path):
    _archive(ctx, tmp_path / "disk" / "Photos")
    vaults, priors = _active(ctx, "delete_vault"), _active(ctx, "prior_revision")
    assert [r["name"] for r in vaults] == ["Delete vault"] and [r["name"] for r in priors] == ["Prior revisions"]
    assert _where(empty, vaults[0]["root_id"]) == tmp_path / "disk" / "Photos - Delete vault"
    assert _where(empty, priors[0]["root_id"]) == tmp_path / "disk" / "Photos - Prior revisions"
    assert list((tmp_path / "disk" / "Photos").iterdir()) == []            # nothing inside the archive folder
    made = {r["field"] for r in empty.query("SELECT field FROM ChangeLog WHERE target_type = 'storage_root' "
                                            "AND target_id = ?", (str(vaults[0]["root_id"]),))}
    assert made == {"created", "location"}
    again = storage.get_root_in_use(ctx, "delete_vault")
    assert not again["created"] and again["root"]["root_id"] == vaults[0]["root_id"] and not again["untidy"]
    _archive(ctx, tmp_path / "disk2" / "More")                             # a second disk makes no more
    assert len(_active(ctx, "delete_vault")) == 1 and not (tmp_path / "disk2" / "More - Delete vault").exists()


def test_a_read_only_place_beside_the_archive_asks_to_choose_a_folder(empty, ctx, tmp_path):
    disk = tmp_path / "disk"
    (disk / "Photos").mkdir(parents=True)
    os.chmod(disk, 0o555)
    try:
        _archive(ctx, disk / "Photos")                                     # the archive is set up anyway
        e = _error(storage.get_root_in_use, ctx, "delete_vault")
        assert e.code is ErrorCode.PRECONDITION_FAILED and e.details["needs"] == "choose_folder"
        assert _active(ctx, "delete_vault") == [] and not (disk / "Photos - Delete vault").exists()
    finally:
        os.chmod(disk, 0o755)
    (tmp_path / "elsewhere").mkdir()
    chosen = storage.set_root_place(ctx, "delete_vault", str(tmp_path / "elsewhere"))
    assert chosen["created"] and _where(empty, chosen["root"]["root_id"]) == tmp_path / "elsewhere" / "Delete vault"
    assert storage.get_root_in_use(ctx, "delete_vault")["root"]["root_id"] == chosen["root"]["root_id"]


def test_no_archive_folder_here_asks_to_choose(empty, ctx):
    e = _error(storage.get_root_in_use, ctx, "prior_revision")
    assert e.code is ErrorCode.PRECONDITION_FAILED and e.details == {"needs": "choose_folder", "kind": "prior_revision"}


# -- an older database without a delete vault -------------------------------------------------------


def test_first_delete_makes_the_vault_moves_the_photos_and_undo_brings_them_back(sample, ctx, tmp_path):
    sample.write(lambda c: c.execute("UPDATE StorageRoots SET status = 'retired' WHERE kind = 'delete_vault'"))
    files = {pid: shared_storage.resolve(sample, r["root_id"], r["relative_path"])
             for pid in (1, 2) for r in [sample.query_one("SELECT * FROM UniquePhotos WHERE photo_id = ?", (pid,))]}
    r = vault.run_send_to_vault(ctx, [1, 2], "deleted")
    assert r == {"changed": 2, "failed": []}
    made = _active(ctx, "delete_vault")
    assert len(made) == 1 and _where(sample, made[0]["root_id"]) == tmp_path / "library" / "archive-a - Delete vault"
    for pid, f in files.items():
        rec = sample.query_one("SELECT * FROM DeletedFiles WHERE photo_id = ? ORDER BY id DESC", (pid,))
        assert not f.exists() and rec["vault_root_id"] == made[0]["root_id"]
        assert shared_storage.resolve(sample, made[0]["root_id"], rec["relative_vault_path"]).is_file()
    assert vault.restore_deleted_photos(ctx, [1, 2])["changed"] == 2
    assert all(f.is_file() for f in files.values())


def test_an_unknown_place_is_never_replaced_silently(sample, ctx):
    sample.write(lambda c: c.execute("DELETE FROM RootLocations WHERE root_id = 5"))
    e = _error(storage.get_root_in_use, ctx, "delete_vault")
    assert e.code is ErrorCode.PRECONDITION_FAILED and e.details["needs"] == "locate" and e.details["root_id"] == 5
    assert len(_active(ctx, "delete_vault")) == 1


# -- a place chosen by hand ------------------------------------------------------------------------


def test_a_chosen_place_gets_its_own_named_folder(sample, ctx, tmp_path):
    place = tmp_path / "Backup stuff"
    place.mkdir()
    (place / "notes.txt").write_text("mine")
    assert storage.preview_root_place(ctx, "delete_vault", str(place)) == str(place / "Delete vault")
    assert storage.preview_root_place(ctx, "prior_revision", str(place)) == str(place / "Prior revisions")
    r = storage.set_root_place(ctx, "delete_vault", str(place))
    assert r["created"] and not r["untidy"] and (place / "Delete vault").is_dir()
    assert _where(sample, r["root"]["root_id"]) == place / "Delete vault"
    assert storage.get_storage_root(ctx, 5)["status"] == "retired"          # the old vault keeps its files
    assert not storage.set_root_place(ctx, "delete_vault", str(place))["created"]
    assert not storage.set_root_place(ctx, "delete_vault", str(place / "Delete vault"))["created"]
    assert vault.restore_deleted_photos(ctx, [9001])["changed"] == 1     # from the retired vault


def test_an_empty_folder_with_the_name_is_used_as_it_is(sample, ctx, tmp_path):
    named = tmp_path / "DELETE VAULT"
    named.mkdir()
    assert storage.preview_root_place(ctx, "delete_vault", str(named)) == str(named)
    (named / "x.txt").write_text("x")                                     # not empty: a folder inside it
    assert storage.preview_root_place(ctx, "delete_vault", str(named)) == str(named / "Delete vault")
    (named / "x.txt").unlink()
    r = storage.set_root_place(ctx, "delete_vault", str(named))
    assert _where(sample, r["root"]["root_id"]) == named and not (named / "Delete vault").exists()


def test_chosen_place_refusals(sample, ctx, tmp_path):
    archive = _where(sample, 1)
    assert _error(storage.set_root_place, ctx, "delete_vault", str(archive)).code is ErrorCode.INVALID_INPUT
    assert _error(storage.set_root_place, ctx, "delete_vault", "relative").code is ErrorCode.INVALID_INPUT
    assert _error(storage.set_root_place, ctx, "archive", str(tmp_path)).code is ErrorCode.INVALID_INPUT
    assert _error(storage.set_root_place, ctx, "delete_vault", str(tmp_path / "no")).code is ErrorCode.EXTERNAL_FAILED
    assert not list(archive.glob("Delete vault"))


# -- tidying a vault set up by hand ----------------------------------------------------------------


def _untidy(sample, ctx):  # type: ignore[no-untyped-def]
    """The sample vault (library/vault) with a photo sent in (year folders), and the operator's own files."""
    assert vault.run_send_to_vault(ctx, [1], "deleted")["changed"] == 1
    place = _where(sample, 5)
    (place / "notes.txt").write_text("mine")
    (place / "2019").mkdir(exist_ok=True)
    (place / "2019" / "own.jpg").write_bytes(b"mine")
    return place


def test_tidy_moves_only_the_vault_files_and_restore_still_works(sample, ctx):
    place = _untidy(sample, ctx)
    sent = sample.query_one("SELECT relative_vault_path FROM DeletedFiles WHERE photo_id = 1")[0]
    year = place / sent.split("/")[0]
    others = sorted(p for p in place.rglob("*") if p.is_file() and p.relative_to(place).as_posix() != sent
                    and p.name != _find.MARKER)
    assert storage.get_root_in_use(ctx, "delete_vault")["untidy"]
    p = storage.preview_vault_own_folder(ctx, 5)
    assert p["needed"] and p["files"] == 3 and p["missing"] == 0           # 9001, 9002 and photo 1; 9003 was erased
    assert (p["place"], p["folder"]) == (str(place), str(place / "Delete vault"))
    storage.set_vault_own_folder(ctx, 5)
    assert _where(sample, 5) == place / "Delete vault" and (place / "Delete vault" / sent).is_file()
    assert (place / "notes.txt").read_text() == "mine" and (place / "2019" / "own.jpg").read_bytes() == b"mine"
    left = sorted(p for p in place.rglob("*") if p.is_file() and "Delete vault" not in p.parts)
    assert left == sorted(o for o in others if o.name in ("notes.txt", "own.jpg"))      # the vault's mark went too
    assert _find._read_mark(place / "Delete vault")["root_id"] == 5
    assert year == place / "2019" or not year.exists()                     # an emptied year folder is gone
    tidied = sample.query("SELECT target_id, new_value FROM ChangeLog WHERE field = 'vault_tidied'")
    assert sorted(int(t[0]) for t in tidied) == [1, 9001, 9002]
    assert json.loads(tidied[0][1])["folder"] == str(place / "Delete vault")
    assert not storage.preview_vault_own_folder(ctx, 5)["needed"]
    assert storage.get_root_in_use(ctx, "delete_vault")["untidy"] is False
    assert _error(storage.set_vault_own_folder, ctx, 5).code is ErrorCode.CONFLICT
    assert vault.restore_deleted_photos(ctx, [1, 9001])["changed"] == 2
    assert vault.run_send_to_vault(ctx, [2], "deleted")["changed"] == 1   # new deletes go into its own folder
    rel = sample.query_one("SELECT relative_vault_path FROM DeletedFiles WHERE photo_id = 2")[0]
    assert (place / "Delete vault" / rel).is_file()


def test_a_failure_midway_puts_every_file_back(sample, ctx, monkeypatch):
    place = _untidy(sample, ctx)
    before = sorted(p.relative_to(place).as_posix() for p in place.rglob("*"))
    real, calls = shutil.move, []

    def failing(src, dst):  # type: ignore[no-untyped-def]
        calls.append(src)
        if len(calls) == 2:
            raise OSError(5, "Input/output error")
        return real(src, dst)
    monkeypatch.setattr(_defaults.shutil, "move", failing)
    e = _error(storage.set_vault_own_folder, ctx, 5)
    monkeypatch.setattr(_defaults.shutil, "move", real)
    assert e.code is ErrorCode.EXTERNAL_FAILED and "put back" in e.message
    assert sorted(p.relative_to(place).as_posix() for p in place.rglob("*")) == before
    assert _where(sample, 5) == place
    assert sample.query_one("SELECT COUNT(*) FROM ChangeLog WHERE field = 'vault_tidied'")[0] == 0
    assert vault.restore_deleted_photos(ctx, [1])["changed"] == 1


def test_tidy_refusals(sample, ctx):
    assert _error(storage.preview_vault_own_folder, ctx, 4).code is ErrorCode.INVALID_INPUT
    assert _error(storage.preview_vault_own_folder, ctx, 999_999).code is ErrorCode.NOT_FOUND
    sample.write(lambda c: c.execute("DELETE FROM RootLocations WHERE root_id = 5"))
    assert _error(storage.set_vault_own_folder, ctx, 5).code is ErrorCode.PRECONDITION_FAILED
