"""State for the Utilities and map boards: a weekly archive check whose last run found problems
(UtilCheck), Find similar photos running (UtilRunning), and a phone track on 16 June 2019 that
places photos 16 to 18, taken without GPS, along a drive (MapLocations).

The running job's runner is this process (the shooter, alive for the whole run), so the engine
sees another engine's live job and leaves it running instead of marking it interrupted.
"""
from __future__ import annotations

import json
import os
import sqlite3

from core.shared.jobs import process_start
from core.shared.storage import machine_id


def add(conn: sqlite3.Connection) -> None:
    failed = [{"id": "2019/06-June/14/2019-06-14-104000.jpg", "code": "CHANGED",
               "reason": "2019/06-June/14/2019-06-14-104000.jpg: changed since import: the file no longer matches "
                         "its fingerprint. A previous version is in the revision archive."},
              {"id": "0000/00/00/IMG_4104.jpg", "code": "MISSING",
               "reason": "0000/00/00/IMG_4104.jpg: missing: the file is not on disk Archive disk A any more."}]
    job = conn.execute(
        "INSERT INTO Jobs (type, state, params, progress_done, progress_total, message, result, user_id, source, "
        "request_id, created_timestamp, started_timestamp, finished_timestamp) VALUES "
        "('check_archive', 'succeeded', '{}', 48, 48, 'Checked every file', ?, 1, 'scheduler', 'boards-check', "
        "'2026-12-13T02:00:00Z', '2026-12-13T02:00:00Z', '2026-12-13T05:12:00Z')",
        (json.dumps({"checked": 46, "failed": failed}),)).lastrowid
    conn.execute("INSERT INTO Schedules (utility, options, time_of_day, days, enabled, next_run, last_run, last_job_id) "
                 "VALUES ('check_archive', '{}', '02:00', '[6]', 1, '2026-12-20T02:00:00Z', '2026-12-13T02:00:00Z', ?)",
                 (job,))
    runner = f"{machine_id()}/{os.getpid()}/{process_start(os.getpid())}#boards"
    conn.execute(
        "INSERT INTO Jobs (type, state, params, progress_done, progress_total, message, user_id, source, request_id, "
        "created_timestamp, started_timestamp, runner_id) VALUES ('find_similar', 'running', '{\"scope\": \"all\"}', "
        "20, 48, 'Comparing photos', 1, 'user', 'boards-similar', '2026-12-16T09:00:00Z', '2026-12-16T09:00:00Z', ?)",
        (runner,))

    _track(conn)


def _track(conn: sqlite3.Connection) -> None:
    """A phone track Siena -> Pienza, 16 June 2019 14:30 to 17:30 local (12:30 to 15:30 UTC), one point
    every 10 minutes; photos 16 to 18 lose their camera position and get one suggested from it."""
    start, end = (43.318, 11.331), (43.077, 11.678)
    track = conn.execute("INSERT INTO Tracks (source, name, point_count, starts, ends, added_timestamp) VALUES "
                         "('app', 'Phone track, Tuscany drive', 19, '2019-06-16T12:30:00Z', '2019-06-16T15:30:00Z', "
                         "'2026-12-01T12:00:00Z')").lastrowid
    for i in range(19):
        t = i / 18
        conn.execute("INSERT INTO TrackPoints (track_id, source, source_name, timestamp, latitude, longitude, accuracy_m) "
                     "VALUES (?, 'app', 'Phone', ?, ?, ?, 15)",
                     (track, f"2019-06-16T{12 + (30 + 10 * i) // 60:02d}:{(30 + 10 * i) % 60:02d}:00Z",
                      start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t))
    for pid, hour in ((16, 13), (17, 14), (18, 15)):
        t = (hour - 12.5) / 3
        conn.execute("UPDATE PhotoGPS SET latitude = ?, longitude = ?, precision = 'estimated', status = 'suggested', "
                     "method = 'track', reliability = 'high', reason = ? WHERE photo_id = ? AND method = 'camera'",
                     (start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t,
                      f"On the track 'Phone track, Tuscany drive' at {hour}:00 UTC", pid))
