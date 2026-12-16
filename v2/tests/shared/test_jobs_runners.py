"""Two engines on one database (CC-004 item 27): each job records its runner, and a restart
marks as interrupted only the jobs whose runner has gone."""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

from core.shared import jobs as shared_jobs
from core.shared.jobs import JobRunner, runner_gone

V2 = Path(__file__).resolve().parents[2]

OTHER_ENGINE = textwrap.dedent("""
    import sys, time
    from pathlib import Path
    from core.contracts.context import RequestContext
    from core.db import open_database
    from core.shared.jobs import JobRunner

    db = open_database(Path(sys.argv[1]))
    release = Path(sys.argv[2])
    runner = JobRunner(db)

    def wait_for_release(handle):
        while not release.exists():
            time.sleep(0.02)
        return {"done": 1}

    runner.register("test", wait_for_release)
    print(runner.submit(RequestContext.new("test"), "test", {}), flush=True)
    runner.shutdown(wait=True)
""")


def _running(db, job_id, timeout=20.0):  # type: ignore[no-untyped-def]
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if db.query_one("SELECT state FROM Jobs WHERE id = ?", (job_id,))[0] == "running":
            return True
        time.sleep(0.02)
    return False


def test_job_records_its_runner(db, ctx):
    r = JobRunner(db)
    try:
        r.register("test", lambda h: {"ok": 1})
        jid = r.submit(ctx, "test", {})
        assert r.wait(jid) == "succeeded"
        assert db.query_one("SELECT runner_id FROM Jobs WHERE id = ?", (jid,))[0] == r.runner_id
    finally:
        r.shutdown()


def test_runner_gone_rules(db):
    r = JobRunner(db)
    assert not runner_gone(r.runner_id)
    machine, pid, rest = r.runner_id.split("/", 2)
    assert runner_gone(None) and runner_gone("") and runner_gone("not an id")
    assert runner_gone(f"another-machine/{pid}/{rest}")
    assert runner_gone(f"{machine}/{pid}/a-different-start#1")
    r.shutdown()
    assert runner_gone(r.runner_id)


def test_second_runner_in_one_process_leaves_the_first_runners_jobs(db, ctx):
    first, second = JobRunner(db), JobRunner(db)
    release = __import__("threading").Event()
    try:
        first.register("test", lambda h: release.wait(10) and {"ok": 1})
        jid = first.submit(ctx, "test", {})
        assert _running(db, jid)
        assert second.mark_interrupted() == 0
        release.set()
        assert first.wait(jid) == "succeeded"
    finally:
        release.set()
        first.shutdown()
        second.shutdown()


def test_two_engine_processes_on_one_database(db, tmp_path):
    """Another engine's running job is left alone while that engine runs, and marked
    interrupted once its process has gone."""
    release = tmp_path / "release"
    env = {**os.environ, "PYTHONPATH": str(V2)}
    other = subprocess.Popen([sys.executable, "-c", OTHER_ENGINE, db.path, str(release)], cwd=V2, env=env,
                             stdout=subprocess.PIPE, text=True)
    try:
        jid = int(other.stdout.readline())  # type: ignore[union-attr]
        assert _running(db, jid)
        here = JobRunner(db)
        try:
            assert here.mark_interrupted() == 0
            assert db.query_one("SELECT state FROM Jobs WHERE id = ?", (jid,))[0] == "running"
            other.kill()
            other.wait(10)
            assert here.mark_interrupted() == 1
            assert db.query_one("SELECT state FROM Jobs WHERE id = ?", (jid,))[0] == "interrupted"
        finally:
            here.shutdown()
    finally:
        release.touch()
        if other.poll() is None:
            other.kill()
        other.wait(10)
        if other.stdout:
            other.stdout.close()


def test_a_queued_job_runs_once_with_two_runners(db, ctx):
    first, second = JobRunner(db), JobRunner(db)
    calls: list[str] = []
    try:
        for r in (first, second):
            r.register("test", lambda h, r=r: calls.append(r.runner_id) or {"ok": 1})
        jid = first.submit(ctx, "test", {})
        second._run(jid)                     # the other engine tries the same job: it is already claimed
        assert first.wait(jid) == "succeeded"
        assert len(calls) == 1
    finally:
        first.shutdown()
        second.shutdown()


def test_process_start_of_a_missing_process():
    assert shared_jobs.process_start(os.getpid()) is not None
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert shared_jobs.process_start(proc.pid) is None
