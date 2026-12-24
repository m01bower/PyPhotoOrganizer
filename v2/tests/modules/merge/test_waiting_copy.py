"""Keep another copy of a photo still waiting for approval (CC-004 item 19, built in CC-094): the chosen copy
waits in its place, the other is no longer kept, approval files the chosen one, and the originals are only read.
Real import of made-up files, Wait for my approval on."""
from __future__ import annotations

import hashlib

import pytest

from core.archive import service as archive
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.merge import service as merge
from core.settings import service as settings
from core.shared import exiftool, runtime, storage
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="needs ExifTool")


@pytest.fixture
def ctx():
    return RequestContext.new("test")


def _sha(p) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_another_copy_of_a_waiting_photo_waits_in_its_place(tmp_path, monkeypatch, ctx):
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    try:
        settings.set_feature(ctx, "review_before_archive", True)
        a = make_photo(tmp_path / "card" / "A" / "IMG_1.JPG", taken="2019-06-14 10:00:00", seed="same")
        b = make_photo(tmp_path / "card" / "B" / "IMG_1.JPG", taken="2019-06-14 10:00:00", seed="same",
                       title="the other copy")
        originals = {a: _sha(a), b: _sha(b)}
        real_import.run(ctx, tmp_path / "card")
        db = runtime.db()
        pid = db.query_one("SELECT photo_id FROM ImportStaging WHERE status = 'Queued' AND is_kept = 1")[0]
        copies = merge.list_copies(ctx, pid)
        assert len(copies) == 2
        kept = next(c for c in copies if c["kept"])
        other = next(c for c in copies if not c["kept"])
        old_rel = db.query_one("SELECT staging_root_id, staging_relative_path FROM ImportStaging WHERE id = ?",
                               (kept["copy_id"],))
        old_file = storage.resolve(db, old_rel[0], old_rel[1])
        assert old_file.is_file()

        after = merge.set_kept_copy(ctx, pid, other["copy_id"])          # was: NotBuilt "not built yet"

        assert [(c["copy_id"], c["kept"]) for c in after if c["kept"]] == [(other["copy_id"], True)]
        row = db.query_one("SELECT * FROM ImportStaging WHERE id = ?", (other["copy_id"],))
        assert row["status"] == "Queued" and row["keep_reason"] == "operator"
        new_file = storage.resolve(db, row["staging_root_id"], row["staging_relative_path"])
        assert _sha(new_file) == row["file_hash"]                         # the chosen copy, read back
        assert not old_file.exists()                                       # the app's own staged copy only
        assert db.query_one("SELECT status FROM ImportStaging WHERE id = ?", (kept["copy_id"],))[0] == "NotKept"
        assert {p: _sha(p) for p in originals} == originals               # originals never touched
        assert merge.set_kept_copy(ctx, pid, other["copy_id"]) == after   # again: nothing changes

        job = archive.approve_waiting_photos(ctx, [pid])
        assert runtime.jobs().wait(job) == "succeeded"
        real_import.wait_for_background_jobs()
        u = db.query_one("SELECT source_path FROM UniquePhotos WHERE photo_id = ? ORDER BY rowid LIMIT 1", (pid,))
        assert u[0] == row["source_path"]                                  # the chosen copy was filed
        with pytest.raises(ServiceError) as err:                           # no longer waiting, file archived:
            archive.run_replace_waiting_file(ctx, pid, kept["copy_id"])
        assert err.value.code is ErrorCode.CONFLICT
    finally:
        runtime.stop_engine()
