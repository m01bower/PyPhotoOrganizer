"""Board state for Needs review › Problems: two camera batches whose clock was wrong.

What: two made-up camera cards, filed in the archive and waiting in review at level 4 (Problems):
- "D:/Cards/Florence": twelve Canon EOS 80D photos whose camera clock was nine years behind; each
  photo's GPS time says 14 June 2019, its camera says 14 June 2010 ("Move forward 9 years");
- "D:/Cards/Vineyard": four Nikon D90 photos one year behind ("Move forward 1 year").
Each photo has the rows a real import leaves (PhotoIds, UniquePhotos, PhotoFields, PhotoFolders,
ImportStaging, MetadataEvidence with the date, camera and GPS tags, UnreliableDates Pending,
PhotoIssues dates_disagree) and a painted picture in the archive, so the dates engine finds
the clock correction itself (core.dates find_clock_shift_batches) and Needs review shows the
batch with every date crossed out and moved.
Why: the sample library has no camera batch with a wrong clock, so the ReviewProblems board's
"Move all of them by the same amount" could not be reached. Photos waiting in review are not in
the ordinary photo lists, so no other board's grid changes.
"""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from tests.visual import scenes

SESSION = "2019-06-30_180000"
STAMP = "2019-06-30T18:00:00Z"
FIRST_ID = 200
BATCHES = [
    # folder, make, model, file prefix, scene, photos, camera year, real year, first time (minutes after 10:00)
    ("D:/Cards/Florence", "Canon", "Canon EOS 80D", "IMG_", "town", 12, 2010, 2019, 2),
    ("D:/Cards/Vineyard", "Nikon", "NIKON D90", "DSC_", "tuscany", 4, 2018, 2019, 300),
]


def _hm(minutes: int) -> str:
    return f"{10 + minutes // 60:02d}:{minutes % 60:02d}:00"


def add(conn: sqlite3.Connection) -> None:
    from tests.sample_library import FILES_NAME, LOCATIONS
    run = Path(conn.execute("PRAGMA database_list").fetchone()[2]).parent
    archive = run / FILES_NAME / LOCATIONS[1]
    conn.execute("INSERT INTO ImportSession (session_id, start_timestamp, end_timestamp, status, source_device, "
                 "originals_mode, total_files_scanned) VALUES (?, ?, ?, 'completed', 'Camera cards', 'copy', 16)",
                 (SESSION, STAMP, STAMP))
    pid = FIRST_ID
    for folder, make, model, prefix, kind, count, cam_year, real_year, start in BATCHES:
        for i in range(count):
            minutes = start + 17 * i
            camera = f"{cam_year}-06-14T{_hm(minutes)}"
            real = f"{real_year}-06-14T{_hm(minutes)}"
            name = f"{prefix}{4100 + i}.JPG"
            rel = f"{cam_year}/06/14/{name}"
            path = archive / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            pic = scenes.vary(scenes.paint(kind, f"clock-{folder}", (480, 360)), 3 + i % 4, f"clock-{pid}")
            pic.save(path, "JPEG", quality=88)
            file_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            source = f"{folder}/{name}"
            conn.execute("INSERT INTO PhotoIds (photo_id, first_hash, thumbnail_version, created_timestamp) "
                         "VALUES (?, ?, 1, ?)", (pid, file_hash, STAMP))
            conn.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, source_path, create_datetime, "
                         "create_year, create_month, create_day, relative_path, storage_type, date_source, "
                         "date_reliable, metadata_quality_score, photo_id, root_id, date_score, date_level, "
                         "date_precision, import_session_id) VALUES (?, ?, ?, ?, ?, ?, '06', '14', ?, 'photo', "
                         "'camera', 0, 22, ?, 1, 22, 4, 'time', ?)",
                         (file_hash, path.stat().st_size, name, source, camera, str(cam_year), rel, pid, SESSION))
            conn.execute("INSERT INTO PhotoFields (photo_id, media_kind, camera_make, camera_model, width, height, "
                         "taken_local) VALUES (?, 'photo', ?, ?, 480, 360, ?)", (pid, make, model, camera))
            conn.execute("INSERT INTO PhotoFolders (photo_id, folder_path, is_original, import_session_id, "
                         "added_timestamp) VALUES (?, ?, 1, ?, ?)", (pid, folder, SESSION, STAMP))
            staging = conn.execute(
                "INSERT INTO ImportStaging (session_id, source_path, original_filename, media_kind, file_size, "
                "file_hash, photo_id, is_kept, date_score, date_level, status, status_timestamp, step) "
                "VALUES (?, ?, ?, 'photo', ?, ?, ?, 1, 22, 4, 'Archived', ?, 'filed')",
                (SESSION, source, name, path.stat().st_size, file_hash, pid, STAMP)).lastrowid
            tags = [("ExifIFD", "DateTimeOriginal", camera.replace("-", ":").replace("T", " ")),
                    ("IFD0", "Make", make), ("IFD0", "Model", model),
                    ("GPS", "GPSDateStamp", real[:10].replace("-", ":")), ("GPS", "GPSTimeStamp", real[11:])]
            for group, tag, value in tags:
                conn.execute("INSERT INTO MetadataEvidence (session_id, staging_id, photo_id, source_path, file_hash, "
                             "origin, tag_group, tag_name, value, read_timestamp) VALUES (?, ?, ?, ?, ?, 'file', ?, "
                             "?, ?, ?)", (SESSION, staging, pid, source, file_hash, group, tag, value, STAMP))
            conn.execute("INSERT INTO UnreliableDates (file_hash, source_path, original_archive_path, "
                         "relative_archive_path, original_date, flag_reason, photo_id, root_id, date_score, date_level, "
                         "suggested_date, suggested_precision, suggested_is_limit, review_status, date_source) "
                         "VALUES (?, ?, ?, ?, ?, 'date_level_4', ?, 1, 22, 4, ?, 'time', 0, 'Pending', 'camera')",
                         (file_hash, source, rel, rel, camera, pid, camera))
            for family, label, writer, value, points, conflict in (
                    ("camera", "Camera date", "camera", camera, 22, 1),
                    ("gps", "GPS date (UTC)", "camera", real, 60, 0)):
                conn.execute("INSERT INTO DateEvidence (photo_id, staging_id, source_path, family, source_label, "
                             "writer, date_value, precision, role, standalone_value, points, is_conflict, "
                             "rules_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'candidate', ?, ?, ?, 1)",
                             (pid, staging, source, family, label, writer, value,
                              "time", points, points, conflict))
            conn.execute("INSERT OR IGNORE INTO PhotoIssues (photo_id, issue, created_timestamp) VALUES (?, "
                         "'dates_disagree', ?)", (pid, STAMP))
            pid += 1
