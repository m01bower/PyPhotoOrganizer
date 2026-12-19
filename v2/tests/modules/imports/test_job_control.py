"""Pause, Stop, a restart in the middle, Try again, and a step that stops moving files."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import closing

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.copies import service as copies
from core.db.connection import open_database
from core.imports import _job, _read, _scan, _workers, service as imports
from core.jobs import service as jobs
from core.shared import runtime
from tests.modules.imports.conftest import OTHER_MODULES
from tests.photo_factory import make_photo

REQUEST = {"skip_folder_names": ["@eaDir"]}


class Gate:
    """Hold the first call of a step until the test lets it go."""

    def __init__(self) -> None:
        self.entered, self.go, self.handler_done = threading.Event(), threading.Event(), threading.Event()

    def hold(self) -> None:
        if not self.entered.is_set():
            self.entered.set()
            assert self.go.wait(10)


@pytest.fixture
def gate(monkeypatch) -> Gate:
    g = Gate()
    original = _job.handle

    def handle(job):  # type: ignore[no-untyped-def]
        try:
            return original(job)
        finally:
            g.handler_done.set()
    monkeypatch.setattr(_job, "handle", handle)
    return g


def _one_file_filter(gate: Gate):  # type: ignore[no-untyped-def]
    """A filter step that moves one file per call, so the job calls it again and again."""
    def run(ctx, session_id, limit=100):  # type: ignore[no-untyped-def]
        gate.hold()
        db = runtime.db()
        row = db.query_one("SELECT id FROM ImportStaging WHERE session_id = ? AND step = 'read' LIMIT 1", (session_id,))
        if row:
            db.write(lambda c: c.execute("UPDATE ImportStaging SET step = 'filtered' WHERE id = ?", (row[0],)))
        left = db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND step = 'read'",
                            (session_id,))[0]
        return {"done": 1 if row else 0, "remaining": left, "failed": []}
    return run


def _stop_at_gate(ctx, gate: Gate, stop) -> tuple[int, str]:  # type: ignore[no-untyped-def]
    job_id = imports.start_import(ctx, {"sources": [{"root_id": _source_id(ctx)}], **REQUEST})
    assert gate.entered.wait(10)
    stop(ctx, job_id)
    gate.go.set()
    assert gate.handler_done.wait(10)
    gate.handler_done.clear()
    sid = runtime.db().query_one("SELECT session_id FROM ImportSession WHERE job_id = ?", (job_id,))[0]
    return job_id, sid


def _source_id(ctx) -> int:  # type: ignore[no-untyped-def]
    return imports.list_import_sources(ctx)["items"][0]["root_id"]


def _steps(sid: str) -> dict[str, int]:
    return {r[0]: r[1] for r in runtime.db().query(
        "SELECT step, COUNT(*) FROM ImportStaging WHERE session_id = ? AND status = 'Staged' GROUP BY step", (sid,))}


def test_pause_and_resume(engine, source, ctx, gate, monkeypatch):
    monkeypatch.setattr(copies, "run_filter_step", _one_file_filter(gate))
    job_id, sid = _stop_at_gate(ctx, gate, jobs.pause_job)
    assert jobs.get_job(ctx, job_id)["state"] == "paused"
    assert imports.get_import_session(ctx, sid)["state"] == "paused"
    assert _steps(sid) == {"filtered": 1, "read": 6}
    assert _code(imports.start_import, ctx, {"sources": [{"root_id": source}]}) is ErrorCode.CONFLICT
    jobs.resume_job(ctx, job_id)
    assert runtime.jobs().wait(job_id) == "succeeded"
    assert _steps(sid) == {"filtered": 7}
    assert imports.get_import_session(ctx, sid)["state"] == "finished"
    once = engine.query("SELECT COUNT(*) FROM MetadataEvidence WHERE session_id = ? AND tag_name = 'FileName' "
                        "GROUP BY staging_id", (sid,))
    assert len(once) == 7 and {r[0] for r in once} == {1}        # nothing read twice


def test_cancel(engine, source, ctx, gate, monkeypatch):
    monkeypatch.setattr(copies, "run_filter_step", _one_file_filter(gate))
    job_id, sid = _stop_at_gate(ctx, gate, jobs.cancel_job)
    assert runtime.jobs().wait(job_id) == "cancelled"
    s = imports.get_import_session(ctx, sid)
    assert s["state"] == "cancelled" and s["finished"]
    assert _steps(sid) == {"filtered": 1, "read": 6}


def test_resume_after_a_restart(engine, source, ctx, gate, monkeypatch, tmp_path):
    monkeypatch.setattr(_job, "BATCH_SIZE", 2)
    monkeypatch.setattr(_workers, "worker_count", lambda speed, folder: 1)
    original = _read.read_batch

    def read_batch(files):  # type: ignore[no-untyped-def]
        gate.hold()
        return original(files)
    monkeypatch.setattr(_read, "read_batch", read_batch)
    job_id, sid = _stop_at_gate(ctx, gate, jobs.pause_job)
    assert _steps(sid) == {"read": 2, "found": 5}

    # the process dies: the job is left 'running' in the database. Written once this engine's runs have
    # ended (stop_engine waits for them), so the paused run's own last write cannot overwrite it.
    runtime.stop_engine()
    with closing(sqlite3.connect(tmp_path / "c1.db")) as conn, conn:
        conn.execute("UPDATE Jobs SET state = 'running' WHERE id = ?", (job_id,))
    runtime.start_engine(open_database(tmp_path / "c1.db"), standins=set(OTHER_MODULES))
    assert jobs.get_job(ctx, job_id)["state"] == "interrupted"
    assert imports.get_import_session(ctx, sid)["state"] == "interrupted"
    assert runtime.jobs().resume_interrupted() == [job_id]          # registered at engine start
    assert runtime.jobs().wait(job_id) == "succeeded"
    assert _steps(sid) == {"read": 7}
    once = runtime.db().query("SELECT COUNT(*) FROM MetadataEvidence WHERE session_id = ? AND tag_name = 'FileName' "
                              "GROUP BY staging_id", (sid,))
    assert len(once) == 7 and {r[0] for r in once} == {1}
    assert imports.get_import_session(ctx, sid)["state"] == "finished"


def test_try_again_after_a_file_went_missing(engine, source, card, ctx, monkeypatch):
    victim = card / "2019-06-14 Beach day" / "IMG_0002.jpg"
    original = _scan.write_plan

    def write_plan(session_id, root_id, root, files):  # type: ignore[no-untyped-def]
        n = original(session_id, root_id, root, files)
        victim.rename(victim.with_suffix(".away"))            # the card is pulled before step 2
        return n
    monkeypatch.setattr(_scan, "write_plan", write_plan)
    job_id = imports.start_import(ctx, {"sources": [{"root_id": source}], **REQUEST})
    assert runtime.jobs().wait(job_id) == "succeeded"
    job = jobs.get_job(ctx, job_id)
    [sid] = job["result"]["session_ids"]
    [failed] = imports.list_import_files(ctx, sid, failed_only=True)["items"]
    assert failed["file_name"] == "IMG_0002.jpg" and failed["problem"] and failed["status"] == "Staged"
    assert [f["id"] for f in job["errors"]] == [failed["file_id"]]
    s = imports.get_import_session(ctx, sid)
    assert s["state"] == "finished" and s["totals"]["failed"] == 1

    victim.with_suffix(".away").rename(victim)
    ok = imports.list_import_files(ctx, sid, status="Staged", text="img_0001")["items"][0]
    assert _code(imports.start_retry_import_files, ctx, sid, []) is ErrorCode.INVALID_INPUT
    assert _code(imports.start_retry_import_files, ctx, sid, [1], which="all") is ErrorCode.INVALID_INPUT
    assert _code(imports.start_retry_import_files, ctx, "nope", [1]) is ErrorCode.NOT_FOUND
    retry = imports.start_retry_import_files(ctx, sid, [failed["file_id"], ok["file_id"], 999_999])
    assert runtime.jobs().wait(retry) == "succeeded"
    result = jobs.get_job(ctx, retry)["result"]
    assert sorted(f["code"] for f in result["failed"]) == ["CONFLICT", "NOT_FOUND"]
    assert result["changed"] == 0                         # the stand-in steps file nothing
    assert imports.list_import_files(ctx, sid, failed_only=True)["items"] == []
    assert _steps(sid) == {"read": 7}
    filtered = imports.start_retry_import_files(ctx, sid, [ok["file_id"]], which="filtered")
    assert runtime.jobs().wait(filtered) == "succeeded"
    assert [f["code"] for f in jobs.get_job(ctx, filtered)["result"]["failed"]] == ["CONFLICT"]
    assert imports.get_import_session(ctx, sid)["job_id"] == filtered


def test_a_step_that_stops_moving_files_fails_the_import(engine, source, ctx, monkeypatch):
    monkeypatch.setattr(copies, "run_hash_step", lambda ctx, sid, limit=100: {"done": 0, "remaining": 3, "failed": []})
    job_id = imports.start_import(ctx, {"sources": [{"root_id": source}], **REQUEST})
    assert runtime.jobs().wait(job_id) == "failed"
    assert "moved none" in jobs.get_job(ctx, job_id)["errors"][0]["reason"]
    sid = engine.query_one("SELECT session_id FROM ImportSession WHERE job_id = ?", (job_id,))[0]
    assert imports.get_import_session(ctx, sid)["state"] == "failed"


def test_step_failures_are_reported_and_the_import_goes_on(engine, source, ctx, monkeypatch):
    def run(ctx, sid, limit=100):  # type: ignore[no-untyped-def]
        rows = runtime.db().query("SELECT id FROM ImportStaging WHERE session_id = ? AND step = 'read'", (sid,))
        bad, rest = rows[0][0], [r[0] for r in rows[1:]]
        runtime.db().write(lambda c: c.execute("UPDATE ImportStaging SET step = 'failed', problem = 'odd' "
                                               "WHERE id = ?", (bad,)))
        runtime.db().write(lambda c: c.executemany("UPDATE ImportStaging SET step = 'filtered' WHERE id = ?",
                                                   [(i,) for i in rest]))
        return {"done": len(rest), "remaining": 0, "failed": [{"id": bad, "code": "EXTERNAL_FAILED", "reason": "odd"}]}
    monkeypatch.setattr(copies, "run_filter_step", run)
    job_id = imports.start_import(ctx, {"sources": [{"root_id": source}], **REQUEST})
    assert runtime.jobs().wait(job_id) == "succeeded"
    job = jobs.get_job(ctx, job_id)
    assert [e["reason"] for e in job["errors"]] == ["odd"]
    [sid] = job["result"]["session_ids"]
    assert imports.get_import_session(ctx, sid)["totals"]["failed"] == 1


def test_two_sources_make_two_sessions(engine, source, ctx, tmp_path):
    make_photo(tmp_path / "Phone" / "DCIM" / "IMG_5000.jpg")
    phone = imports.add_import_source(ctx, str(tmp_path / "Phone"), kind="phone")["root_id"]
    job_id = imports.start_import(ctx, {"sources": [{"root_id": source}, {"root_id": phone}], **REQUEST})
    assert runtime.jobs().wait(job_id) == "succeeded"
    sids = jobs.get_job(ctx, job_id)["result"]["session_ids"]
    assert len(sids) == 2
    assert [s["session_id"] for s in imports.list_import_sessions(ctx, source_root_id=phone)["items"]] == [sids[1]]
    assert len(imports.list_import_sessions(ctx, state="finished")["items"]) == 2
    first = imports.list_import_sessions(ctx, page_size=1)
    second = imports.list_import_sessions(ctx, cursor=first["next_cursor"], page_size=1)
    assert first["next_cursor"] and second["next_cursor"] == ""
    assert {first["items"][0]["session_id"], second["items"][0]["session_id"]} == set(sids)
    assert _code(imports.list_import_sessions, ctx, state="lost") is ErrorCode.INVALID_INPUT
    assert _code(imports.remove_import_source, ctx, 999) is ErrorCode.NOT_FOUND


def _code(fn, *args, **kw):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code

