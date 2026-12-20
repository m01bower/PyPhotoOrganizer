"""A change asked for while a write job runs is written by the next run, which starts by itself (CC-084); one
left by a stopped app is written at the next start. Real imports of made-up photos."""
from __future__ import annotations

import json
import threading

import pytest

from core.contracts.context import RequestContext
from core.filewriter import _job, service as fw
from core.filewriter import jobs as fw_jobs
from core.ratings import service as ratings
from core.review import service as review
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


@pytest.fixture
def held(monkeypatch):
    """ExifTool waits inside the first write until let go."""
    entered, go = threading.Event(), threading.Event()
    real = exiftool.write_tags

    def write(*a, **kw):
        if not entered.is_set():
            entered.set()
            assert go.wait(60)
        return real(*a, **kw)
    monkeypatch.setattr(exiftool, "write_tags", write)
    yield entered, go
    go.set()


def _pending(ctx) -> int:
    return fw.get_pending_writes_summary(ctx)["photos"]


def _tags(pid: int) -> dict:
    r = runtime.db().query_one("SELECT root_id, relative_path FROM UniquePhotos WHERE photo_id = ? AND relative_path "
                               "IS NOT NULL", (pid,))
    return exiftool.read_tags([storage.resolve(runtime.db(), r[0], r[1])])[0]


def _limit(n: int) -> None:
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET filter_defaults = ? WHERE id = 1",
                                           (json.dumps({"immediate_write_limit": n}),)))


def test_after_an_import_nothing_is_left_waiting(ids, ctx):
    assert _pending(ctx) == 0
    assert all(_tags(p)["XMP-pyphoto:PhotoID"] == p for p in ids)


def test_decisions_made_one_after_another_all_reach_the_files(ids, ctx, held):
    entered, go = held
    ratings.set_photo_text(ctx, [ids[0]], title="First")
    assert entered.wait(60)                                     # the write of the first photo is under way
    for i, pid in enumerate(ids[1:], 1):
        review.set_taken_date(ctx, [pid], {"value": f"2001-02-0{i}", "precision": "day"})
        ratings.set_photo_text(ctx, [pid], title=f"Title {i}")
    go.set()
    real_import.wait_for_background_jobs()
    assert _pending(ctx) == 0
    for i, pid in enumerate(ids[1:], 1):
        tags = _tags(pid)
        assert tags["XMP-dc:Title"] == f"Title {i}" and tags["XMP-photoshop:DateCreated"].startswith(f"2001:02:0{i}")


def test_a_change_to_the_photo_being_written_is_written_next(ids, ctx, held):
    entered, go = held
    t = threading.Thread(target=lambda: ratings.set_photo_text(ctx, [ids[0]], title="Old"))
    t.start()
    assert entered.wait(60)
    ratings.set_photo_text(ctx, [ids[0]], title="New")
    go.set()
    t.join(60)
    real_import.wait_for_background_jobs()
    assert _pending(ctx) == 0 and _tags(ids[0])["XMP-dc:Title"] == "New"


def test_a_cancelled_run_still_lets_later_changes_through_and_a_paused_one_keeps_them(ids, ctx, held):
    entered, go = held
    ratings.set_photo_text(ctx, [ids[0]], title="One")
    assert entered.wait(60)
    job = runtime.db().query_one("SELECT id FROM Jobs WHERE type = 'write_to_files' AND state = 'running'")[0]
    ratings.set_photo_text(ctx, [ids[1]], title="Two")
    runtime.jobs().pause_job(ctx, job)
    go.set()
    with runtime.jobs()._job_locks[job]:
        pass                                                    # the paused run has ended
    assert _pending(ctx) >= 1
    runtime.jobs().resume_job(ctx, job)
    real_import.wait_for_background_jobs()
    assert _pending(ctx) == 0 and _tags(ids[1])["XMP-dc:Title"] == "Two"


def _as_one_job(pids: list[int]) -> None:
    """A background job that changes one photo after another, as an import files batch after batch."""
    runtime.jobs().register("test", lambda h: [fw.run_queue_writes(h.ctx, [p], ["title", "photo_id"]) for p in pids]
                            and None, resumable=False)
    runtime.db().write(lambda c: c.executemany("UPDATE PhotoFields SET title = 'Batch' WHERE photo_id = ?",
                                               [(p,) for p in pids]))
    job = runtime.jobs().submit(RequestContext.new("screen"), "test", {})
    assert runtime.jobs().wait(job) == "succeeded"


@pytest.mark.parametrize("limit, written", [(1, 0), (2, 2)])
def test_a_jobs_changes_count_together_also_when_each_batch_is_small(ids, ctx, limit, written):
    """F6: 230 imported photos were written at once, in four jobs, because each batch was small (CC-089)."""
    _limit(limit)
    _as_one_job(ids[:2])
    real_import.wait_for_background_jobs()
    assert _pending(ctx) == 2 - written
    assert sum(_tags(p).get("XMP-dc:Title") == "Batch" for p in ids[:2]) == written


def test_a_whole_import_bigger_than_the_limit_waits_for_run_now(tmp_path, monkeypatch, ctx):
    from core.imports import _job as import_job
    monkeypatch.setattr(import_job, "BATCH", 2, raising=False)
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    try:
        _limit(3)
        for i in range(4):
            make_photo(tmp_path / "card" / f"P{i}.jpg", taken=f"2019-06-1{i} 10:00:00")
        got = real_import.run(ctx, tmp_path / "card")
        assert _pending(ctx) == 4 and not any(_tags(p).get("XMP-pyphoto:PhotoID") for p in got.values())
        fw.start_write_to_files(ctx, {"kind": "pending"})
        real_import.wait_for_background_jobs()
        assert _pending(ctx) == 0 and all(_tags(p)["XMP-pyphoto:PhotoID"] == p for p in got.values())
    finally:
        runtime.stop_engine()


def test_an_import_bigger_than_the_limit_waits_for_the_schedule_but_a_decision_does_not(ids, ctx, held):
    _limit(1)
    entered, go = held
    ratings.set_photo_text(ctx, [ids[0]], title="One")
    assert entered.wait(60)
    _as_one_job(ids[1:3])
    ratings.set_photo_text(ctx, [ids[3]], title="Mine")
    go.set()
    real_import.wait_for_background_jobs()
    assert _tags(ids[3])["XMP-dc:Title"] == "Mine"
    assert _pending(ctx) == 2


def test_a_file_that_cannot_be_written_is_tried_once_not_for_ever(ids, ctx, monkeypatch):
    tried = []

    def broken(path, *a, **kw):
        tried.append(path)
        raise OSError("disk error")
    monkeypatch.setattr(exiftool, "write_tags", broken)
    ratings.set_photo_text(ctx, [ids[0]], title="X")
    real_import.wait_for_background_jobs()
    assert len(tried) == 1 and _pending(ctx) == 1


def test_changes_left_by_a_stopped_app_are_written_at_the_next_start(ids, ctx):
    db = runtime.db()
    # the app was killed: the change is queued, and its job never began
    db.write(lambda c: c.execute("INSERT INTO PendingFileWrites (photo_id, field, queued_timestamp) "
                                 "VALUES (?, 'title_caption', '2026-01-01T00:00:00Z')", (ids[0],)))
    db.write(lambda c: c.execute("UPDATE PhotoFields SET title = 'Kept' WHERE photo_id = ?", (ids[0],)))
    db.write(lambda c: c.execute("INSERT INTO Jobs (type, state, params, priority, user_id, source, request_id, "
                                 "created_timestamp) VALUES ('write_to_files', 'queued', ?, 'low', 1, 'screen', 'r', "
                                 "'2026-01-01T00:00:00Z')", (json.dumps({"scope": {"kind": "pending"},
                                                                         "photo_ids": []}),)))
    runtime.engine().jobs.shutdown()
    runtime.start_engine(db, standins=set(), resume=True)
    real_import.wait_for_background_jobs()                        # the job left in the queue is not stuck for ever
    fw_jobs.catch_up_small_writes()
    real_import.wait_for_background_jobs()
    assert _pending(ctx) == 0 and _tags(ids[0])["XMP-dc:Title"] == "Kept"
    assert _job._active(db) is None


@pytest.mark.parametrize("cut", ["running", "queued"])
def test_a_run_now_cut_off_by_a_kill_goes_on_by_itself(ids, ctx, monkeypatch, cut):      # CC-091, as CC-084 says
    """The app was killed partway through a big Run now: at the next start the rest stayed waiting."""
    db = runtime.db()
    db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET filter_defaults = '{\"immediate_write_limit\": 1}'"))  # 4 photos are a big batch
    db.write(lambda c: [c.execute("INSERT INTO PendingFileWrites (photo_id, field, queued_timestamp) VALUES "
                                  "(?, 'title_caption', '2026-01-01T00:00:00Z')", (p,)) for p in ids])
    db.write(lambda c: c.execute("UPDATE PhotoFields SET title = 'Kept'"))
    db.write(lambda c: c.execute(
        "INSERT INTO Jobs (type, state, params, priority, user_id, source, request_id, created_timestamp, started_timestamp, "
        "runner_id) VALUES ('write_to_files', ?, ?, 'low', 1, 'screen', 'r', '2026-01-01T00:00:00Z', ?, 'gone')",
        (cut, json.dumps({"scope": {"kind": "pending"}, "photo_ids": ids}),
         "2026-01-01T00:00:00Z" if cut == "running" else None)))
    runtime.engine().jobs.shutdown()
    runtime.start_engine(db, standins=set())                       # as the app starts: nothing is asked to resume
    runtime.start_catch_ups()
    real_import.wait_for_background_jobs()
    assert _pending(ctx) == 0 and all(_tags(p)["XMP-dc:Title"] == "Kept" for p in ids)
