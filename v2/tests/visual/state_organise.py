"""State for the Import boards: an import part way through, and a waiting import with bursts and copies.

What:
- ImportRunning: an import Jobs row in state running, 166 of 272 done on "Judging dates", with
  its ImportSession and 272 ImportStaging rows: some filed (the "Just copied" strip), some already
  in the archive, a copy found twice, a similar pair, two small icons left out, one problem, three
  doubtful dates, and the rest still on their way. Its runner_id names a process that keeps
  running (PID 1, with its real start time), so the engine treats it as another engine's running
  job and leaves it alone: it neither marks it interrupted nor resumes it, and it never moves on.
- ImportSimilar and ImportCopies: the waiting Canon SD card import gains a burst of seven
  sailing-boat shots (one similar-shots group, the sharpest suggested), a smaller re-sent copy of
  an archived photo ("Looks like one in the archive"), two files found twice in the import, and
  twelve files already in the archive.
Why: a real import finishes in a second on the sample library, and the sample library's waiting
imports hold one similar pair and no copies; the boards need more to show.
Everything is made up and deterministic: the new pictures are painted by tests/visual/scenes.py.
"""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

SESSION = "2026-12-16_140200"
STARTED = "2026-12-16T14:02:00Z"
WAITING = "2024-07-01_090000"         # the Canon SD card import waiting for approval
STAMP = "2024-07-01T09:00:00Z"


def add(conn: sqlite3.Connection) -> None:
    _waiting_extras(conn)
    _running(conn)


# -- ImportRunning ----------------------------------------------------------------------------

def _running(conn: sqlite3.Connection) -> None:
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

    def row(n: int, name: str, status: str, step: str, photo_id: int | None = None, kept: int = 0,
            level: int | None = None, problem: str | None = None) -> None:
        conn.execute(
            "INSERT INTO ImportStaging (session_id, source_path, original_filename, media_kind, file_size, photo_id, "
            "is_kept, date_level, status, status_timestamp, step, problem) VALUES (?, ?, ?, 'photo', 2400000, ?, ?, "
            "?, ?, ?, ?, ?)", (SESSION, f"E:/DCIM/100CANON/{name}", name, photo_id, kept, level, status,
                               f"2026-12-16T14:0{2 + n // 60}:{n % 60:02d}Z", step, problem))

    n = 0
    for pid in range(7, 19):          # filed, newest last: the Just copied strip
        row(n, f"IMG_{6000 + pid}.JPG", "Archived", "filed", pid, 1, 3 if pid in (8, 12, 15) else 1)
        n += 1
    row(n, "IMG_6007 (1).JPG", "NotKept", "chosen", 7)                     # a copy found twice
    for pid in (1, 2, 3):                                                   # already in the archive
        row(n, f"IMG_{6000 + pid}.JPG", "NotKept", "chosen", pid)
    for name in ("favicon.png", "thumb_0001.jpg"):
        row(n, name, "Filtered", "filtered")
    row(n, "IMG_6099.JPG", "Staged", "failed", problem="The file is damaged: it ends early")
    for i in range(272 - 19):                                               # still on their way
        row(n, f"IMG_{6100 + i}.JPG", "Staged", "hashed")
    g = conn.execute("INSERT INTO SimilarGroups (kind, session_id, pick_photo_id, status, created_timestamp) "
                     "VALUES ('similar', ?, 9, 'open', ?)", (SESSION, STARTED)).lastrowid
    conn.executemany("INSERT INTO SimilarGroupMembers (group_id, photo_id, closeness_bits) VALUES (?, ?, ?)",
                     [(g, 9, 0), (g, 10, 4)])


# -- ImportSimilar and ImportCopies -----------------------------------------------------------

def _archive_folder(conn: sqlite3.Connection) -> Path:
    return Path(conn.execute("SELECT path FROM RootLocations WHERE root_id = 1").fetchone()[0])


def _new_photo(conn: sqlite3.Connection, pid: int, name: str, picture, taken: str, level: int,
               source: str) -> None:
    rel = f"_waiting/{WAITING}/{name}"
    path = _archive_folder(conn) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    picture.save(path, "JPEG", quality=88)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    w, h = picture.size
    conn.execute("INSERT INTO PhotoIds (photo_id, first_hash, created_timestamp) VALUES (?, ?, ?)", (pid, digest, STAMP))
    conn.execute("INSERT INTO PhotoFields (photo_id, media_kind, camera_make, camera_model, width, height, taken_local) "
                 "VALUES (?, 'photo', 'Canon', 'EOS 80D', ?, ?, ?)", (pid, w, h, taken))
    conn.execute(
        "INSERT INTO ImportStaging (session_id, source_path, original_filename, media_kind, file_size, file_hash, "
        "group_key, photo_id, is_kept, keep_reason, own_date_score, suggested_date, date_precision, date_score, "
        "date_level, staging_root_id, staging_relative_path, status, status_timestamp, step) VALUES (?, ?, ?, "
        "'photo', ?, ?, ?, ?, 1, 'only_copy', 95, ?, 'time', 95, ?, 1, ?, 'Queued', ?, 'merged')",
        (WAITING, f"G:/DCIM/{source}/{name}", name, path.stat().st_size, digest, digest, pid, taken, level, rel, STAMP))


def _copy_of(conn: sqlite3.Connection, pid: int, name: str, folder: str, size: int, file_hash: str | None) -> None:
    conn.execute(
        "INSERT INTO ImportStaging (session_id, source_path, original_filename, media_kind, file_size, file_hash, "
        "photo_id, is_kept, own_date_score, status, status_timestamp, step) VALUES (?, ?, ?, 'photo', ?, ?, ?, 0, 50, "
        "'NotKept', ?, 'chosen')", (WAITING, f"G:/DCIM/{folder}/{name}", name, size, file_hash, pid, STAMP))


def _waiting_extras(conn: sqlite3.Connection) -> None:
    from PIL import Image

    from tests.visual import scenes

    # A burst of seven sailing-boat shots, two seconds apart at most; the fourth is the sharpest.
    boat = scenes.paint("sea", "burst-boat", (480, 360))
    burst = list(range(9111, 9118))
    for i, pid in enumerate(burst):
        pic = scenes.vary(boat, 0 if i == 3 else 3 + abs(i - 3), f"burst-{i}")
        _new_photo(conn, pid, f"IMG_{5040 + i}.JPG", pic, f"2024-06-30T16:40:{2 + i:02d}", 1, "100CANON")
    g = conn.execute("INSERT INTO SimilarGroups (kind, session_id, pick_photo_id, status, created_timestamp) "
                     "VALUES ('similar', ?, 9114, 'open', ?)", (WAITING, STAMP)).lastrowid
    conn.executemany("INSERT INTO SimilarGroupMembers (group_id, photo_id, closeness_bits) VALUES (?, ?, ?)",
                     [(g, pid, abs(i - 3) * 2) for i, pid in enumerate(burst)])

    # A smaller copy of archived photo 2, sent on by someone: it looks like the one in the archive.
    rel = conn.execute("SELECT relative_path FROM UniquePhotos WHERE photo_id = 2 ORDER BY rowid DESC").fetchone()[0]
    with Image.open(_archive_folder(conn) / rel) as archived:
        small = archived.convert("RGB").resize((archived.width // 2, archived.height // 2))
    _new_photo(conn, 9118, "IMG-20240630-WA0007.jpg", small, "2019-06-14T10:20:00", 1, "WhatsApp")
    g = conn.execute("INSERT INTO SimilarGroups (kind, session_id, pick_photo_id, status, created_timestamp) "
                     "VALUES ('similar', ?, 2, 'open', ?)", (WAITING, STAMP)).lastrowid
    conn.executemany("INSERT INTO SimilarGroupMembers (group_id, photo_id, closeness_bits) VALUES (?, ?, ?)",
                     [(g, 2, 0), (g, 9118, 2)])

    # Copies in this import: two files found twice; the kept one has the better own date.
    for pid, name, folder in ((9103, "Copy of IMG_5010.JPG", "Downloads"), (9111, "IMG_5040 (1).JPG", "100CANON/Shared")):
        kept = conn.execute("SELECT file_size, file_hash FROM ImportStaging WHERE photo_id = ? AND is_kept = 1",
                            (pid,)).fetchone()
        conn.execute("UPDATE ImportStaging SET keep_reason = 'best_own_date', own_date_score = 95 "
                     "WHERE photo_id = ? AND is_kept = 1", (pid,))
        _copy_of(conn, pid, name, folder, kept[0], kept[1])

    # Already in the archive: twelve files exactly the same as archived photos (none marked with the red X).
    for pid in (1, 5, 6, 7, 8, 11, 12, 13, 15, 16, 17, 18):
        u = conn.execute("SELECT file_size, file_hash FROM UniquePhotos WHERE photo_id = ? AND revised_photo IS NULL",
                         (pid,)).fetchone()
        _copy_of(conn, pid, f"IMG_{4930 + pid}.JPG", "100CANON", u[0], u[1])
