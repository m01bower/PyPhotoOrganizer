"""State for the Import boards (ImportRunning): an import that is part way through.

What: an import Jobs row in state running, 166 of 272 done on "Judging dates", with its
ImportSession. Its runner_id names a process that keeps running (PID 1, with its real start
time), so the engine treats it as another engine's running job and leaves it alone: it neither
marks it interrupted nor resumes it, and it never moves on.
Why: a real import finishes in a second on the sample library; the Running view needs one that
stays at a known point for the screenshot.
"""
from __future__ import annotations

import sqlite3

SESSION = "2026-12-16_140200"
STARTED = "2026-12-16T14:02:00Z"


def add(conn: sqlite3.Connection) -> None:
    from core.shared.jobs import process_start
    from core.shared.storage import machine_id

    start = process_start(1)
    if start is None:                 # no PID 1 to point at: the Running board shows no import
        return
    cur = conn.execute(
        "INSERT INTO Jobs (type, state, params, progress_done, progress_total, message, priority, user_id, source, "
        "request_id, created_timestamp, started_timestamp, runner_id) VALUES ('import', 'running', '{}', 166, 272, "
        "'Canon SD card: Judging dates', 'normal', 1, 'screens', 'boards-import', ?, ?, ?)",
        (STARTED, STARTED, f"{machine_id()}/1/{start}#1"))
    conn.execute(
        "INSERT INTO ImportSession (session_id, start_timestamp, status, source_device, review_before_archive, "
        "originals_mode, import_speed, total_files_scanned, job_id) VALUES (?, ?, 'running', 'Canon SD card', 0, "
        "'copy', 'normal', 272, ?)", (SESSION, STARTED, cur.lastrowid))
