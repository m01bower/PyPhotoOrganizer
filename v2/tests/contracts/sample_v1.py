"""A small, made-up version 1 database and archive for the migration (L9) tests.

What: build(folder) writes today's live schema (sample_v1_schema.sql, dumped
from the version 1 code) into folder/PhotoDB.db, fills every carried table
with a few rows, and makes the archive, prior-revision, video, vault and
album folders with small real files from tests/photo_factory.py. The
auto-import watcher's tables go into .autoimport_state.db beside it, as today.
Why: the migration must be tested on a real version 1 database, never on the
operator's own; this one has the cases that matter: a revision chain, a photo
with no date, a video, a row from before relative paths, a photo in the
delete vault, album copies, an import sub-album, corrected review dates.
Outcome: a Sample with the database's place, its folders and each photo's hash.
"""
from __future__ import annotations

import hashlib
import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from tests.photo_factory import make_photo, make_video

SCHEMA = Path(__file__).with_name("sample_v1_schema.sql")
WATCHER_SCHEMA = """
CREATE TABLE ProcessedFiles (id INTEGER PRIMARY KEY AUTOINCREMENT, file_path TEXT NOT NULL UNIQUE,
    file_size INTEGER, file_mtime REAL, first_seen TEXT, processed_at TEXT, status TEXT, result_hash TEXT,
    error_message TEXT, watch_directory TEXT);
CREATE INDEX idx_processed_path ON ProcessedFiles(file_path);
CREATE TABLE ImportRuns (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT UNIQUE, start_time TEXT, end_time TEXT,
    files_scanned INTEGER, files_imported INTEGER, files_duplicate INTEGER, files_filtered INTEGER,
    files_failed INTEGER, report_sent INTEGER DEFAULT 0);
"""
"""auto_import/watcher.py's _ensure_state_table, as written there."""

# name -> (folder kind, relative path, create_datetime, storage_type)
PHOTOS = {
    "p1": ("archive", "2019/06/14/IMG_0001.jpg", "2019-06-14", "archive"),
    "p2_old": ("prior", "2019/06/15/IMG_0002_1a2b3c4d.jpg", "2019-06-15", "prior_revision"),
    "p2": ("archive", "2019/06/15/IMG_0002.jpg", "2019-06-15", "archive"),
    "p3": ("archive", "1000/01/01/IMG_0003.jpg", "1000-01-01", "archive"),
    "v4": ("videos", "2020/01/02/MOV_0004.mp4", "2020-01-02", "video_archive"),
    "p5": ("archive", "2018/12/25/IMG_0005.jpg", "2018-12-25", None),       # before relative paths
    "p6": ("archive", "2017/07/04/IMG_0006.jpg", "2017-07-04 12:30:00", "archive"),
    "p7": ("vault", "2016/05/05/IMG_0007.jpg", "2016-05-05", "archive"),   # deleted to the vault
}


@dataclass
class Sample:
    db: Path
    folder: Path
    hashes: dict[str, str] = field(default_factory=dict)

    def place(self, kind: str) -> Path:
        return self.folder / kind


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(folder: Path, *, name: str = "PhotoDB.db", blocked: bool = False) -> Sample:
    """Make the sample. blocked: an unfinished crash recovery and two uploads waiting."""
    folder.mkdir(parents=True, exist_ok=True)
    s = Sample(folder / name, folder)
    for key, (kind, rel, taken, _) in PHOTOS.items():
        path = s.place(kind) / rel
        if key == "v4":
            make_video(path)
        elif key == "p2":       # the rotated revision of p2_old: same picture, other bytes
            make_photo(path, taken=taken + " 09:00:00", seed="p2", size=(90, 120))
        else:
            make_photo(path, taken=None if key == "p3" else taken[:10] + " 10:00:00", seed=key, size=(120, 90))
        s.hashes[key] = _sha(path)
    album = s.place("albums/Italy")
    album.mkdir(parents=True)
    shutil.copyfile(s.place("archive") / PHOTOS["p1"][1], album / "IMG_0001.jpg")
    (s.place("sources/card")).mkdir(parents=True)
    (s.place("backup")).mkdir()

    conn = sqlite3.connect(s.db)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    _fill(conn, s, blocked)
    conn.commit()
    conn.execute("PRAGMA journal_mode = WAL")       # today's app keeps its database in WAL mode
    conn.close()
    watcher = sqlite3.connect(folder / ".autoimport_state.db")
    watcher.executescript(WATCHER_SCHEMA)
    watcher.executemany("INSERT INTO ProcessedFiles (file_path, file_size, status, result_hash, watch_directory) "
                        "VALUES (?, ?, ?, ?, ?)",
                        [(str(s.place("sources/card/a.jpg")), 100, "imported", s.hashes["p1"], str(s.place("sources"))),
                         (str(s.place("sources/card/b.jpg")), 200, "duplicate", None, str(s.place("sources")))])
    watcher.execute("INSERT INTO ImportRuns (run_id, start_time, files_scanned, files_imported) "
                    "VALUES ('run-1', '2024-01-01T08:00:00', 2, 1)")
    watcher.commit()
    watcher.close()
    return s


def _fill(c: sqlite3.Connection, s: Sample, blocked: bool) -> None:
    h, f = s.hashes, s.folder
    c.execute("INSERT INTO DatabaseMetadata (id, database_name, description, archive_location, video_archive_location, "
              "prior_revision_archive_location, separate_video_archive, created_date, schema_version, total_photos, "
              "delete_vault_location, backup_location, thumbnail_cache_dir, filename_template, enable_file_rename) "
              "VALUES (1, 'Family photos', 'made for the tests', ?, ?, ?, 1, '2015-03-01T10:00:00', 9, 8, ?, ?, ?, "
              "'{original_name}', 0)",
              (str(f / "archive"), str(f / "videos"), str(f / "prior"), str(f / "vault"), str(f / "backup"),
               str(f / "thumbs")))
    for key, (kind, rel, taken, storage_type) in PHOTOS.items():
        y, m, d = taken[:4], taken[5:7], taken[8:10]
        base = f / ("archive" if key == "p7" else kind)
        revised = (h["p2_old"], "rotation", "2020-02-02T10:00:00") if key == "p2" else (None, None, None)
        c.execute("INSERT INTO UniquePhotos (file_hash, partial_hash, partial_hash_bytes, file_size, file_name, "
                  "source_path, revised_photo, revision_reason, revision_timestamp, create_datetime, create_year, "
                  "create_month, create_day, content_hash, relative_path, storage_type, date_source, date_reliable, "
                  "metadata_quality_score) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (h[key], "partial-" + key, 16384, 1000, str(base / rel),
                   None if key == "p2" else str(f / "sources/card/DCIM" / rel.rsplit("/", 1)[1]), *revised,
                   taken, y, m, d, "content-" + key, None if key == "p5" else rel, storage_type,
                   "fallback" if key == "p3" else "exif", 0 if key == "p3" else 1, 50))
    c.execute("INSERT INTO ImportSession (session_id, start_timestamp, end_timestamp, status, source_directories, "
              "destination_directory, total_files_scanned) VALUES ('s1', '2019-07-01T09:00:00', "
              "'2019-07-01T09:05:00', 'completed', ?, ?, 7)", (str(f / "sources/card"), str(f / "archive")))
    for key in ("p1", "p3", "p5", "p6", "v4", "p2_old", "p7"):
        c.execute("INSERT INTO FileProcessingLog (session_id, source_path, destination_path, file_hash, partial_hash, "
                  "operation, status, process_timestamp) VALUES ('s1', ?, ?, ?, ?, 'copy', 'success', "
                  "'2019-07-01T09:01:00')", (f"card/{key}.jpg", f"archive/{key}.jpg", h[key], "partial-" + key))
    c.execute("INSERT INTO DuplicateMapping (original_hash, original_path, duplicate_source_path, first_seen_session, "
              "first_seen_timestamp) VALUES (?, ?, 'card/copy-of-p1.jpg', 's1', '2019-07-01T09:02:00')",
              (h["p1"], str(f / "archive" / PHOTOS["p1"][1])))
    arch = lambda k: str(f / "archive" / PHOTOS[k][1])  # noqa: E731
    c.executemany("INSERT INTO UnreliableDates (file_hash, source_path, archive_path, original_archive_path, "
                  "original_date, date_source, flag_reason, corrected_date, correction_timestamp, "
                  "needs_reorganization, relative_archive_path) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  [(h["p3"], "card/p3.jpg", arch("p3"), arch("p3"), "1000-01-01", "fallback", "year_1000", None,
                    None, 0, PHOTOS["p3"][1]),
                   (h["p5"], "card/p5.jpg", arch("p5"), arch("p5"), "2018-12-25", "os_metadata", "no_exif",
                    "2018-12-24", "2020-01-01T10:00:00", 1, PHOTOS["p5"][1]),
                   (h["p6"], "card/p6.jpg", arch("p6"), str(f / "archive/2017/07/05/IMG_0006.jpg"), "2017-07-05",
                    "exif", "suspicious", "2017-07-04", "2020-01-01T10:00:00", 0, PHOTOS["p6"][1])])
    c.executemany("INSERT INTO TriageActions (file_hash, action_type, marked_timestamp, unmarked_timestamp) "
                  "VALUES (?,?,?,?)", [(h["p1"], "favorite", "2021-01-01T10:00:00", None),
                                       (h["p6"], "delete", "2021-01-01T10:00:00", "2021-01-02T10:00:00")])
    c.executemany("INSERT INTO Albums (id, album_name, album_description, storage_location, created_timestamp, "
                  "photo_count, sync_deletions) VALUES (?,?,?,?,?,?,?)",
                  [(1, "Italy", "summer 2019", str(f / "albums/Italy"), "2019-08-01T10:00:00", 2, 1),
                   (2, "Card", None, str(f / "albums/Card"), "2019-08-01T10:00:00", 0, 0),
                   (3, "Card - Beach", None, str(f / "albums/Card/Beach"), "2019-08-01T10:00:00", 0, 0)])
    c.executemany("INSERT INTO AlbumPhotos (album_id, file_hash, album_file_path, added_timestamp, "
                  "relative_album_path) VALUES (?,?,?,?,?)",
                  [(1, h["p1"], str(f / "albums/Italy/IMG_0001.jpg"), "2019-08-01T10:00:00", "IMG_0001.jpg"),
                   (1, h["p6"], str(f / "albums/Italy/IMG_0006.jpg"), "2019-08-01T10:00:00", None)])
    c.execute("INSERT INTO SourceDirectories (id, path, order_index, added_date, album_id, enable_sub_albums) "
              "VALUES (1, ?, 0, '2019-06-01T10:00:00', 2, 1)", (str(f / "sources/card"),))
    c.execute("INSERT INTO SourceDirectorySubAlbums (source_directory_id, parent_album_id, sub_album_id, "
              "relative_subdir_path, created_timestamp) VALUES (1, 2, 3, 'Beach', '2019-07-01T09:00:00')")
    c.execute("INSERT INTO SavedQueries (name, query_json, created_date) VALUES ('Summer', '{\"month\": [6, 7, 8]}', "
              "'2020-01-01T10:00:00')")
    c.execute("INSERT INTO DeletedFiles (file_hash, original_archive_path, delete_vault_path, deletion_timestamp, "
              "deletion_reason, file_size, relative_archive_path, relative_vault_path, archive_storage_type) "
              "VALUES (?, ?, ?, '2022-02-02T10:00:00', 'blurry', 1000, ?, ?, 'archive')",
              (h["p7"], arch("p7"), str(f / "vault" / PHOTOS["p7"][1]), PHOTOS["p7"][1], PHOTOS["p7"][1]))
    c.execute("INSERT INTO FileRenameHistory (file_hash, original_filename, renamed_filename, rename_timestamp) "
              "VALUES (?, 'DSC_1.jpg', 'IMG_0006.jpg', '2018-01-01T10:00:00')", (h["p6"],))
    c.execute("INSERT INTO MetadataUpgradeHistory (upgrade_timestamp, session_id, original_file_hash, "
              "incoming_file_hash, archive_path, prior_revision_path) VALUES ('2020-02-02T10:00:00', 's1', ?, ?, ?, ?)",
              (h["p2_old"], h["p2"], arch("p2"), str(f / "prior" / PHOTOS["p2_old"][1])))
    c.execute("INSERT INTO QuickBackups (backup_path, backup_reason, created_timestamp) VALUES (?, 'before import', "
              "'2019-07-01T08:59:00')", (str(f / "backup/PhotoDB-1.db"),))
    c.execute("INSERT INTO AuditRetentionSettings (id) VALUES (1)")
    c.executemany("INSERT INTO ThumbnailCache (file_hash, thumbnail_path, thumbnail_size, created_timestamp, "
                  "last_accessed_timestamp) VALUES (?, ?, 256, '2021-01-01', '2021-01-01')",
                  [(h["p1"], str(f / "thumbs/p1.jpg")), (h["p6"], str(f / "thumbs/p6.jpg"))])
    c.execute("INSERT INTO FavoritesArchive (id, archive_location, auto_copy_enabled) VALUES (1, ?, 0)",
              (str(f / "favourites"),))
    c.execute("INSERT INTO CloudSyncStatus (file_hash, storage_location, cloud_provider, upload_status) "
              "VALUES (?, 'archive', 's3', 'completed')", (h["p1"],))
    c.execute("INSERT INTO FileLocations (file_hash, location_type, storage_backend, relative_path) "
              "VALUES (?, 'archive', 'local', ?)", (h["p1"], PHOTOS["p1"][1]))
    if blocked:
        c.execute("INSERT INTO PendingOperations (operation_id, operation_type, source_path, target_path, file_hash, "
                  "status, created_timestamp) VALUES ('op1', 'rotate', 'a', 'b', ?, 'pending', '2024-01-01')",
                  (h["p1"],))
        c.executemany("INSERT INTO CloudUploadQueue (file_hash, local_path, target_storage, target_path) "
                      "VALUES (?, ?, 'archive', ?)", [(h["p1"], arch("p1"), "a"), (h["p6"], arch("p6"), "b")])
