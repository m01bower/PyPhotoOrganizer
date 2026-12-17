"""Erase and forget completely (CC-041) on a real import with every module real: the photo's file and
every record of it go, the history keeps one plain entry, and the same file imported again is a new photo."""
from __future__ import annotations

import os
import shutil

import pytest

from core.albums import service as albums
from core.jobs import service as jobs
from core.ratings import service as ratings
from core.shared import exiftool, runtime, storage
from core.vault import service as vault
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")


@pytest.fixture
def lib(tmp_path, ctx):
    """Three photos imported from a card; photo A is in an album, tagged, rated and labelled."""
    db = real_import.start(tmp_path / "real")
    card = tmp_path / "card"
    for i, name in enumerate(("A.JPG", "B.JPG", "C.JPG")):
        make_photo(card / name, taken=f"2021-0{i + 1}-0{i + 1} 10:00:00", seed=name, gps=(43.3, 11.3))
    ids = real_import.run(ctx, card)
    a = ids["A.JPG"]
    album = albums.create_album(ctx, {"name": "Trip"})["album_id"]
    albums.add_to_album(ctx, album, [a])
    ratings.add_tags(ctx, [a], ["Places/Tuscany"])
    ratings.set_rating(ctx, [a], 4)
    ratings.set_colour_label(ctx, [a], "Red")
    yield db, card, ids, album
    runtime.stop_engine()
    db.close()


def _delete(ctx, *pids):
    ratings.toggle_red_x(ctx, list(pids))
    assert ratings.delete_red_x_photos(ctx, list(pids))["changed"] == len(pids)


def _run(ctx, job_id):
    assert runtime.jobs().wait(job_id) == "succeeded"
    return jobs.get_job(ctx, job_id)["result"]


def _vault_file(db, pid):
    rec = db.query_one("SELECT * FROM DeletedFiles WHERE photo_id = ? ORDER BY id DESC LIMIT 1", (pid,))
    return storage.resolve(db, rec["vault_root_id"], rec["relative_vault_path"])


def _leftovers(db, pid, hashes):
    """Every row of any table with a photo ID column (or a file hash column) that still names the photo."""
    found = {}
    tables = [r[0] for r in db.query("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    for t in tables:
        cols = [r[1] for r in db.query(f'PRAGMA table_info("{t}")')]
        for c in cols:
            if c.endswith("photo_id") and c != "photo_id" or c == "photo_id":
                n = db.query_one(f'SELECT COUNT(*) FROM "{t}" WHERE "{c}" = ?', (pid,))[0]
            elif "hash" in c and hashes:
                n = db.query_one(f'SELECT COUNT(*) FROM "{t}" WHERE "{c}" IN ({",".join("?" * len(hashes))})',
                                 hashes)[0]
            else:
                continue
            if n:
                found[f"{t}.{c}"] = n
    return found


def _named_in_history(db, pid):
    return db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE (target_type = 'photo' AND target_id = ?) "
                        "OR old_value LIKE ? OR new_value LIKE ?", (str(pid), f'%"photo_id":{pid}%',
                                                                     f'%"photo_id":{pid}%'))[0]


def test_forget_a_vault_photo_leaves_no_record(lib, ctx):
    db, _card, ids, album = lib
    a, b = ids["A.JPG"], ids["B.JPG"]
    hashes = [r[0] for r in db.query("SELECT file_hash FROM UniquePhotos WHERE photo_id = ?", (a,))]
    totals = db.query("SELECT * FROM ImportSession")
    _delete(ctx, a, b)
    vault_file = _vault_file(db, a)
    assert vault_file.is_file() and _leftovers(db, a, hashes)       # rows of every kind before

    result = _run(ctx, vault.start_forget_deleted_photos(ctx, [a]))
    assert result["changed"] == 1 and result["failed"] == [] and result["bytes_freed"] > 0
    assert not vault_file.exists() and not vault_file.with_name(vault_file.name + ".forgetting").exists()
    assert _leftovers(db, a, hashes) == {}
    assert _named_in_history(db, a) == 0
    forgot = db.query("SELECT * FROM ChangeLog WHERE field = 'vault_forgotten'")
    assert len(forgot) == 1 and forgot[0]["target_type"] == "job"
    assert '"words":"1 photo forgotten completely"' in forgot[0]["new_value"] and "A.JPG" not in forgot[0]["new_value"]
    assert [tuple(r) for r in db.query("SELECT * FROM ImportSession")] == [tuple(r) for r in totals]
    assert [r["photo"]["photo_id"] for r in vault.list_deleted_photos(ctx)["items"]] == [b]   # B untouched
    assert albums.get_album(ctx, album)["photo_count"] == 0
    assert vault.restore_deleted_photos(ctx, [a])["failed"][0]["code"] == "NOT_FOUND"
    assert vault.restore_deleted_photos(ctx, [b])["changed"] == 1


def test_forget_an_erased_record(lib, ctx):
    db, _card, ids, _album = lib
    a = ids["A.JPG"]
    hashes = [r[0] for r in db.query("SELECT file_hash FROM UniquePhotos WHERE photo_id = ?", (a,))]
    _delete(ctx, a)
    _run(ctx, vault.start_purge_deleted_photos(ctx, [a]))
    result = _run(ctx, vault.start_forget_deleted_photos(ctx, [a]))
    assert result["changed"] == 1 and result["bytes_freed"] == 0   # its file was erased already
    assert _leftovers(db, a, hashes) == {} and vault.list_deleted_photos(ctx)["items"] == []


def test_a_file_that_cannot_be_erased_stays_as_it_was(lib, ctx, monkeypatch):
    db, _card, ids, _album = lib
    a, b = ids["A.JPG"], ids["B.JPG"]
    _delete(ctx, a, b)
    stuck = _vault_file(db, a)
    real = os.replace

    def refuse(src, dst):
        if str(src) == str(stuck):
            raise PermissionError("the file is in use")
        return real(src, dst)
    monkeypatch.setattr("core.vault._forget.os.replace", refuse)
    before = db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE target_type = 'photo' AND target_id = ?", (str(a),))[0]
    result = _run(ctx, vault.start_forget_deleted_photos(ctx, [a, b]))
    assert result["changed"] == 1 and [(f["id"], f["code"]) for f in result["failed"]] == [(a, "EXTERNAL_FAILED")]
    assert stuck.is_file()
    assert [r["photo"]["photo_id"] for r in vault.list_deleted_photos(ctx)["items"]] == [a]
    assert db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE target_type = 'photo' AND target_id = ?",
                        (str(a),))[0] == before
    assert vault.restore_deleted_photos(ctx, [a])["changed"] == 1      # still restorable


def test_imported_again_it_is_a_new_photo(lib, ctx):
    db, card, ids, _album = lib
    a = ids["A.JPG"]
    _delete(ctx, a)
    _run(ctx, vault.start_forget_deleted_photos(ctx, [a]))
    card2 = card.parent / "card2"                  # the same files on another card
    card2.mkdir()
    for name in ("A.JPG", "B.JPG"):
        shutil.copy2(card / name, card2 / name)
    real_import.run(ctx, card2)
    new = db.query_one("SELECT photo_id FROM ImportStaging WHERE source_path LIKE ? AND is_kept = 1",
                       (f"%card2%A.JPG",))[0]
    assert new != a
    assert db.query_one("SELECT photo_id FROM ImportStaging WHERE source_path LIKE ?", (f"%card2%B.JPG",))[0] == ids["B.JPG"]
    row = db.query_one("SELECT * FROM UniquePhotos WHERE photo_id = ?", (new,))
    assert row["file_name"] == "A.JPG" and "card2" in row["source_path"]            # filed again, as new
    assert db.query_one("SELECT COUNT(*) FROM DeletedFiles WHERE photo_id = ?", (new,))[0] == 0
    assert ratings.list_photo_tags(ctx, new) == []                                   # nothing carried over


def test_refused_while_a_purge_runs(lib, ctx, monkeypatch):
    from core.contracts.errors import ErrorCode, ServiceError
    db, _card, ids, _album = lib
    a = ids["A.JPG"]
    _delete(ctx, a)
    db.write(lambda c: c.execute("INSERT INTO Jobs (type, state, params, created_timestamp, request_id, user_id, source) "
                                 "VALUES ('purge_vault', 'running', '{}', '2026-01-01T00:00:00Z', 'r', 1, 'test')"))
    with pytest.raises(ServiceError) as e:
        vault.start_forget_deleted_photos(ctx, [a])
    assert e.value.code is ErrorCode.CONFLICT
