"""C17, CC-004: Google's sign-in comes back to GET /oauth/google (item 23), and `python -m api`
runs the in-engine scheduler and stops it at shutdown (item 26)."""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import core.albumexport.service as albumexport
import core.settings.service as settings
from api.app import build_app
from api.security import Guard
from core.contracts.context import RequestContext
from core.db import create_database
from core.shared import fakes, runtime

V2 = Path(__file__).resolve().parents[2]
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"


def test_google_redirect_finishes_sign_in(tmp_path):
    fakes.reset()
    runtime.start_engine(create_database(tmp_path / "api.db"), standins={"all"})
    try:
        ctx = RequestContext.new("test")
        settings.set_feature(ctx, "google_photos_export", True)
        link = albumexport.create_google_sign_in(ctx)
        # The browser comes from Google's page: no key, a cross-site navigation.
        browser = TestClient(build_app(Guard.local(PORT)), base_url=BASE)
        cross_site = {"sec-fetch-site": "cross-site"}
        r = browser.get("/oauth/google", params={"state": "wrong", "code": "c"}, headers=cross_site)
        assert r.status_code == 400 and "text/html" in r.headers["content-type"]
        r = browser.get("/oauth/google", params={"state": link["state"], "code": "c"}, headers=cross_site)
        assert r.status_code == 200 and "Signed in to Google Photos" in r.text
        assert albumexport.get_google_account(ctx)["signed_in"] is True
        r = browser.get("/oauth/google", params={"error": "access_denied"}, headers=cross_site)
        assert r.status_code == 400 and "access_denied" in r.text
        assert browser.post("/oauth/google").status_code == 403   # only Google's GET skips the key
        assert browser.post("/api/v1/albumexport/get_google_account", headers=cross_site).status_code == 403
    finally:
        runtime.stop_engine()


def _heartbeat(path: Path) -> tuple[str | None, str | None]:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT scheduler_runner_id, scheduler_last_seen FROM DatabaseMetadata").fetchone()
    finally:
        conn.close()


def test_engine_runs_the_scheduler_and_stops_it(tmp_path):
    db_path = tmp_path / "run.db"
    create_database(db_path).close()
    proc = subprocess.Popen([sys.executable, "-m", "api", "--db", str(db_path), "--standins", "all"],
                            cwd=V2, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        assert json.loads(proc.stdout.readline())["event"] == "ready"  # type: ignore[union-attr]
        end = time.monotonic() + 20
        while _heartbeat(db_path)[0] is None and time.monotonic() < end:
            time.sleep(0.05)
        runner_id, last_seen = _heartbeat(db_path)
        assert runner_id and last_seen
    finally:
        proc.terminate()
        proc.wait(timeout=20)
        if proc.stdout:
            proc.stdout.close()
    assert _heartbeat(db_path)[0] is None          # stopped with the engine


@pytest.mark.parametrize("step", ["build_app", "runtime.start_catch_ups"])
def test_a_stop_during_start_up_is_a_clean_stop(tmp_path, step):
    """SIGTERM between the scheduler's start and serving: the heartbeat is cleared, exit code 0."""
    db_path = tmp_path / "early.db"
    create_database(db_path).close()
    code = f"""
import os, signal, sys
import api.__main__ as entry
real = entry.{step}
def stopped_here(*a, **k):
    os.kill(os.getpid(), signal.SIGTERM)
    return real(*a, **k)
entry.{step} = stopped_here
sys.exit(entry.main(["--db", {str(db_path)!r}, "--standins", "all"]))
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=V2, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert _heartbeat(db_path)[0] is None


def test_engine_knows_its_own_address_for_the_google_return(tmp_path, monkeypatch, capsys):
    """CC-005 item 7: `python -m api` tells the engine the port it really listens on."""
    import api.__main__ as entry
    seen = {}

    class Server:                                  # stands in for uvicorn: nothing is served
        def __init__(self, config):
            pass

        def run(self, sockets):
            seen["address"] = runtime.engine().address
            seen["port"] = sockets[0].getsockname()[1]
            sockets[0].close()

    monkeypatch.setattr(entry.uvicorn, "Server", Server)
    monkeypatch.setattr(entry.runtime, "start_scheduler", lambda: False)
    monkeypatch.setattr(entry.signal, "signal", lambda *a: None)
    create_database(tmp_path / "addr.db").close()
    assert entry.main(["--db", str(tmp_path / "addr.db"), "--standins", "all"]) == 0
    ready = json.loads(capsys.readouterr().out.splitlines()[0])
    assert seen["address"] == f"http://127.0.0.1:{seen['port']}" and ready["port"] == seen["port"]
