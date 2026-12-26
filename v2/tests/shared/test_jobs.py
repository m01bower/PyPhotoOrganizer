from __future__ import annotations

import threading

import pytest

from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.jobs import service as jobs_service
from core.shared import runtime
from core.shared.jobs import JobRunner


@pytest.fixture
def runner(db):
    r = JobRunner(db, workers=2)
    yield r
    r.shutdown()


def test_job_runs_and_reports_progress(runner, ctx):
    def handler(h):
        for i in range(3):
            h.progress(i + 1, 3)
        return {"changed": 3, "failed": []}
    runner.register("test", handler)
    jid = runner.submit(ctx, "test", {"n": 3})
    assert runner.wait(jid) == "succeeded"
    job = runner.get_job(ctx, jid)
    assert job["progress_done"] == 3 and job["result"]["changed"] == 3 and job["errors"] == []


def test_failure_is_recorded(runner, ctx):
    runner.register("test", lambda h: (_ for _ in ()).throw(invalid("x", "bad")))
    jid = runner.submit(ctx, "test", {})
    assert runner.wait(jid) == "failed"
    assert runner.get_job(ctx, jid)["errors"][0]["code"] == "INVALID_INPUT"


def test_bug_in_handler_fails_the_job_not_the_runner(runner, ctx):
    runner.register("test", lambda h: 1 / 0)
    assert runner.wait(runner.submit(ctx, "test", {})) == "failed"
    runner.register("test", lambda h: {})
    assert runner.wait(runner.submit(ctx, "test", {})) == "succeeded"


def test_cancel_running_job_stops_at_next_batch(runner, ctx):
    started, go = threading.Event(), threading.Event()

    def handler(h):
        started.set(); go.wait(5)
        h.stop_if_asked()
        return {"done": True}
    runner.register("test", handler)
    jid = runner.submit(ctx, "test", {})
    started.wait(5)
    assert runner.cancel_job(ctx, jid)["state"] == "cancelling"
    go.set()
    assert runner.wait(jid) == "cancelled"
    with pytest.raises(ServiceError) as e:
        runner.cancel_job(ctx, jid)
    assert e.value.code is ErrorCode.CONFLICT


def test_pause_and_resume_from_checkpoint(runner, ctx):
    started, go = threading.Event(), threading.Event()
    seen = []

    def handler(h):
        seen.append(h.checkpoint)
        if h.checkpoint is None:
            h.save_checkpoint({"next": 50})
            started.set(); go.wait(5)
            h.stop_if_asked()
        return {"from": h.checkpoint["next"]}
    runner.register("test", handler, resumable=True)
    jid = runner.submit(ctx, "test", {})
    started.wait(5)
    assert runner.pause_job(ctx, jid)["state"] == "paused"
    go.set()
    import time; time.sleep(0.2)
    assert runner.get_job(ctx, jid)["state"] == "paused"
    runner.resume_job(ctx, jid)
    assert runner.wait(jid) == "succeeded"
    assert seen == [None, {"next": 50}]
    assert runner.get_job(ctx, jid)["result"] == {"from": 50}


def test_restart_marks_running_jobs_interrupted_and_resumes(db, ctx):
    db.write(lambda c: c.execute("INSERT INTO Jobs (type, state, params, user_id, source, request_id, created_timestamp)"
                                 " VALUES ('test', 'running', '{}', 1, 'test', 'r', 'now')"))
    r = JobRunner(db)
    try:
        assert r.mark_interrupted() == 1
        r.register("test", lambda h: {"ok": 1}, resumable=True)
        [jid] = r.resume_interrupted()
        assert r.wait(jid) == "succeeded"
    finally:
        r.shutdown()


def test_unknown_type_and_other_users_jobs(runner, ctx):
    with pytest.raises(ServiceError) as e:
        runner.submit(ctx, "test", {})
    assert e.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(ValueError):
        runner.register("no_such_type", lambda h: None)
    runner.register("test", lambda h: {})
    jid = runner.submit(ctx, "test", {})
    other = type(ctx)(user_id=2, request_id="x", source="test")
    with pytest.raises(ServiceError) as e:
        runner.get_job(other, jid)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_jobs_service_lists_with_paging(impl, ctx):
    runtime.jobs().register("test", lambda h: {})
    ids = [runtime.jobs().submit(ctx, "test", {}) for _ in range(5)]
    for j in ids:
        runtime.jobs().wait(j)
    page = jobs_service.list_jobs(ctx, page_size=3)
    assert [j["job_id"] for j in page["items"]] == ids[::-1][:3] and page["next_cursor"]
    rest = jobs_service.list_jobs(ctx, cursor=page["next_cursor"], page_size=3)
    assert [j["job_id"] for j in rest["items"]] == ids[::-1][3:] and rest["next_cursor"] == ""


def test_list_jobs_reads_a_result_that_stored_a_count(impl, ctx, db):
    """26 Dec 2026: the date recheck job stored "failed": 0 and every jobs/list_jobs call failed with
    "'int' object is not iterable"; the job list (and the import's progress) never showed."""
    runtime.jobs().register("test", lambda h: {"sent_to_review": 1, "kept": 2, "failed": 0, "errors": 3})
    jid = runtime.jobs().submit(ctx, "test", {})
    assert runtime.jobs().wait(jid) == "succeeded"
    page = jobs_service.list_jobs(ctx, page_size=10)
    job = next(j for j in page["items"] if j["job_id"] == jid)
    assert job["errors"] == [] and job["result"]["failed"] == 0
    assert runtime.jobs().get_job(ctx, jid)["errors"] == []


def test_list_jobs_keeps_listed_failures(impl, ctx):
    fail = {"id": 7, "code": "NOT_FOUND", "reason": "gone"}
    runtime.jobs().register("test", lambda h: {"changed": 0, "failed": [fail, 5]})
    jid = runtime.jobs().submit(ctx, "test", {})
    runtime.jobs().wait(jid)
    assert runtime.jobs().get_job(ctx, jid)["errors"] == [fail]
