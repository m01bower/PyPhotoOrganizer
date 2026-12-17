"""A job's final write is retried; a job whose final write never lands is interrupted at the next start."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.shared import jobs as jobs_module
from core.shared.jobs import JobRunner


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(jobs_module, "FINISH_WAITS", (0.01, 0.02, 0.04))


class FlakyDb:
    """The database, but its writes that set a job's final state fail while `failing` is above 0."""

    def __init__(self, db, failing: int):
        self._db, self.failing = db, failing

    def __getattr__(self, name):
        return getattr(self._db, name)

    def write(self, fn):
        if getattr(fn, "__name__", "") == "write" and self.failing > 0:
            self.failing -= 1
            raise ServiceError(ErrorCode.BUSY, "the database stayed busy; try again")
        return self._db.write(fn)


def test_a_busy_final_write_is_tried_again(db, ctx):
    flaky = FlakyDb(db, failing=2)
    r = JobRunner(flaky)  # type: ignore[arg-type]
    try:
        r.register("test", lambda h: {"ok": 1})
        jid = r.submit(ctx, "test", {})
        assert r.wait(jid, timeout=10) == "succeeded"
        assert flaky.failing == 0 and r.get_job(ctx, jid)["result"] == {"ok": 1}
    finally:
        r.shutdown()


def test_a_final_write_that_never_lands_is_interrupted_at_the_next_start(db, ctx):
    flaky = FlakyDb(db, failing=1000)
    r = JobRunner(flaky)  # type: ignore[arg-type]
    r.register("test", lambda h: {"ok": 1}, resumable=False)
    jid = r.submit(ctx, "test", {})
    r._pool.shutdown(wait=True)                       # the job has run; its final write failed every try
    assert db.query_one("SELECT state FROM Jobs WHERE id = ?", (jid,))[0] == "running"
    assert jid in r._unfinished
    r.shutdown()                                      # one more try at shutdown, which fails too
    nxt = JobRunner(db)                               # the next start
    try:
        assert nxt.mark_interrupted() == 1
        assert nxt.get_job(ctx, jid)["state"] == "interrupted"
    finally:
        nxt.shutdown()


def test_a_kept_final_write_lands_before_the_next_job(db, ctx):
    flaky = FlakyDb(db, failing=4)                    # the first job's four tries all fail
    r = JobRunner(flaky, workers=1)  # type: ignore[arg-type]
    try:
        r.register("test", lambda h: {"ok": h.params["n"]})
        first = r.submit(ctx, "test", {"n": 1})
        second = r.submit(ctx, "test", {"n": 2})
        assert r.wait(second, timeout=10) == "succeeded"
        assert r.get_job(ctx, first)["state"] == "succeeded" and r.get_job(ctx, first)["result"] == {"ok": 1}
        assert r._unfinished == {}
    finally:
        r.shutdown()
