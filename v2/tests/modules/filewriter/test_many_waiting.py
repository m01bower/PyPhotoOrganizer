"""More than immediate_write_limit (200) changes waiting at start: no file is written until Run now (CC-089,
tested by CC-094). The limit is lowered to 3 here so 4 made-up photos are "many"; the default is checked apart."""
from __future__ import annotations

import hashlib
import json

import pytest

from core.contracts.context import RequestContext
from core.filewriter import _pending, service as fw
from core.shared import exiftool, runtime, storage
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="needs ExifTool")


@pytest.fixture
def ctx():
    return RequestContext.new("test")


@pytest.fixture
def ids(tmp_path, monkeypatch, ctx):
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    for i in range(4):
        make_photo(tmp_path / "card" / f"P{i}.jpg", taken=f"2019-06-1{i} 10:00:00")
    got = real_import.run(ctx, tmp_path / "card")
    yield [got[f"P{i}.jpg"] for i in range(4)]
    runtime.stop_engine()


def _file(pid: int):
    r = runtime.db().query_one("SELECT root_id, relative_path FROM UniquePhotos WHERE photo_id = ? AND relative_path "
                               "IS NOT NULL ORDER BY rowid DESC LIMIT 1", (pid,))
    return storage.resolve(runtime.db(), r[0], r[1])


def _hashes(ids: list[int]) -> dict[int, str]:
    return {p: hashlib.sha256(_file(p).read_bytes()).hexdigest() for p in ids}


def _restart_with_waiting(ids: list[int], limit: int) -> None:
    """The app was stopped with a title change waiting in every photo; it starts again."""
    db = runtime.db()
    db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET filter_defaults = ? WHERE id = 1",
                                 (json.dumps({"immediate_write_limit": limit}),)))
    db.write(lambda c: [c.execute("INSERT INTO PendingFileWrites (photo_id, field, queued_timestamp) VALUES "
                                  "(?, 'title_caption', '2026-01-01T00:00:00Z')", (p,)) for p in ids])
    db.write(lambda c: c.execute("UPDATE PhotoFields SET title = 'Waiting'"))
    runtime.engine().jobs.shutdown()
    runtime.start_engine(db, standins=set())
    runtime.start_catch_ups()
    real_import.wait_for_background_jobs()


def test_the_default_limit_is_200(ids):
    assert _pending.DEFAULT_IMMEDIATE_LIMIT == 200
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET filter_defaults = '{}' WHERE id = 1"))
    assert _pending.immediate_limit(runtime.db()) == 200


def test_more_than_the_limit_waits_for_run_now(ids, ctx):
    real_import.wait_for_background_jobs()
    before = _hashes(ids)
    _restart_with_waiting(ids, limit=3)
    assert _hashes(ids) == before                                       # nothing written by itself
    assert fw.get_pending_writes_summary(ctx)["photos"] == 4
    assert runtime.db().query_one("SELECT COUNT(*) FROM Jobs WHERE type = 'write_to_files' AND state IN "
                                  "('queued', 'running')")[0] == 0
    job = fw.start_write_to_files(ctx, {"kind": "pending"})             # Run now
    assert runtime.jobs().wait(job) == "succeeded"
    real_import.wait_for_background_jobs()
    assert fw.get_pending_writes_summary(ctx)["photos"] == 0
    assert all(exiftool.read_tags([_file(p)])[0].get("XMP-dc:Title") == "Waiting" for p in ids)


def test_up_to_the_limit_is_written_at_start(ids, ctx):
    real_import.wait_for_background_jobs()
    _restart_with_waiting(ids, limit=4)
    assert fw.get_pending_writes_summary(ctx)["photos"] == 0
    assert all(exiftool.read_tags([_file(p)])[0].get("XMP-dc:Title") == "Waiting" for p in ids)
