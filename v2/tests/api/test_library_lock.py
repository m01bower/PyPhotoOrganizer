"""One engine per library: the `<database>.lock` lock taken by `python -m api` before it opens the database."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from api.library_lock import ALREADY_OPEN, EXIT_ALREADY_OPEN, lock_path_for
from api.security import KEY_HEADER
from core.db import create_database

V2 = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL and fcntl paths; Windows uses msvcrt")


def _start(db: Path) -> subprocess.Popen[str]:
    return subprocess.Popen([sys.executable, "-m", "api", "--db", str(db), "--standins", "all"],
                            cwd=V2, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _ready(proc: subprocess.Popen[str]) -> dict:
    line = proc.stdout.readline()  # type: ignore[union-attr]
    assert line, proc.stderr.read()  # type: ignore[union-attr]
    return json.loads(line)


def _answers(ready: dict) -> bool:
    api = ready["url"] + "api/v1/jobs/list_jobs"
    for _ in range(200):                     # the port is bound before uvicorn starts answering
        try:
            return httpx.post(api, headers={KEY_HEADER: ready["key"]}, json={}, timeout=5).status_code == 200
        except httpx.ConnectError:
            time.sleep(0.05)
    return False


def _second(db: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "api", "--db", str(db), "--standins", "all"],
                          cwd=V2, capture_output=True, text=True, timeout=60)


def _stop(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is None:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def test_a_second_engine_is_refused_and_the_first_keeps_working(tmp_path):
    db = tmp_path / "lib.db"
    create_database(db).close()
    first = _start(db)
    try:
        ready = _ready(first)
        note = lock_path_for(db).read_text(encoding="utf-8")
        assert f"pid {first.pid}\n" in note and "host " in note and "started " in note

        r = _second(db)
        assert r.returncode == EXIT_ALREADY_OPEN
        assert r.stderr.splitlines()[0] == ALREADY_OPEN
        assert f"pid {first.pid}" in r.stderr          # the holder, for the log
        assert lock_path_for(db).read_text(encoding="utf-8") == note, "the holder's lock is left alone"
        assert first.poll() is None and _answers(ready)
    finally:
        _stop(first)


def test_after_a_kill_a_new_engine_starts(tmp_path):
    db = tmp_path / "lib.db"
    create_database(db).close()
    first = _start(db)
    try:
        _ready(first)
        first.send_signal(signal.SIGKILL)
        first.wait(timeout=10)
    finally:
        _stop(first)
    assert lock_path_for(db).exists()              # left behind, with no holder
    again = _start(db)
    try:
        assert _answers(_ready(again))
        assert f"pid {again.pid}\n" in lock_path_for(db).read_text(encoding="utf-8")
    finally:
        _stop(again)


def test_a_stale_lock_file_does_not_block(tmp_path):
    db = tmp_path / "lib.db"
    create_database(db).close()
    lock_path_for(db).write_text("pid 999999\nhost elsewhere\nstarted 2020-01-01T00:00:00\n", encoding="utf-8")
    proc = _start(db)
    try:
        assert _answers(_ready(proc))
        assert f"pid {proc.pid}\n" in lock_path_for(db).read_text(encoding="utf-8")
    finally:
        _stop(proc)


def test_a_missing_database_makes_no_lock_file(tmp_path):
    r = _second(tmp_path / "none.db")
    assert r.returncode == 1 and "no database" in r.stderr
    assert not lock_path_for(tmp_path / "none.db").exists()


def test_the_lock_is_taken_before_the_database_is_opened(tmp_path):
    """A refused engine never reaches open_database, so no safety copy or upgrade can run."""
    db = tmp_path / "lib.db"
    create_database(db).close()
    holder = subprocess.Popen([sys.executable, "-c",
                               "import sys,time; from api.library_lock import lock_library; "
                               f"lock_library({str(db)!r}); print('held', flush=True); time.sleep(60)"],
                              cwd=V2, stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"  # type: ignore[union-attr]
        before = sorted(os.listdir(tmp_path))
        mtime = db.stat().st_mtime_ns
        r = _second(db)
        assert r.returncode == EXIT_ALREADY_OPEN and ALREADY_OPEN in r.stderr
        assert sorted(os.listdir(tmp_path)) == before and db.stat().st_mtime_ns == mtime
    finally:
        holder.kill()
        holder.wait(timeout=10)
