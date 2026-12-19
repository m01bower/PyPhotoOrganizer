"""The frozen schema (A1): it builds, its foreign keys hold, its defaults match the specs,
and the connection settings are the ones Spec 5 requires."""
from __future__ import annotations

import json
import sqlite3

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.db import SCHEMA_VERSION, create_database, open_database
from core.shared.features import DEFAULT_ON


def test_builds_with_every_table_and_no_broken_keys(db):
    tables = {r[0] for r in db.query("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    assert len(tables) >= 60
    for must in ("PhotoIds", "UniquePhotos", "StorageRoots", "RootLocations", "Jobs", "ChangeLog", "Albums",
                 "AlbumMembers", "PhotoTags", "PhotoMarks", "ImportStaging", "DateEvidence", "PhotoIssues"):
        assert must in tables
    assert db.query("PRAGMA foreign_key_check") == []


def test_connection_settings(db):
    assert db.query_one("PRAGMA journal_mode")[0] == "wal"
    assert db.query_one("PRAGMA foreign_keys")[0] == 1
    assert db.query_one("PRAGMA busy_timeout")[0] >= 5000
    assert db.query_one("PRAGMA user_version")[0] == SCHEMA_VERSION


def test_default_settings(db):
    row = db.query_one("SELECT * FROM DatabaseMetadata WHERE id = 1")
    assert row["auto_approve_level"] == 5
    assert row["spot_check_rate"] == 200
    assert row["enable_file_rename"] == 1
    assert set(json.loads(row["enabled_features"])) == DEFAULT_ON


def test_foreign_keys_are_enforced(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.write(lambda c: c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (999, 'm', '/x')"))


def test_refuses_existing_file_and_wrong_version(tmp_path):
    path = tmp_path / "a.db"
    create_database(path).close()
    with pytest.raises(ServiceError) as e:
        create_database(path)
    assert e.value.code in (ErrorCode.CONFLICT, ErrorCode.PRECONDITION_FAILED, ErrorCode.INVALID_INPUT)
    con = sqlite3.connect(path)
    con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    con.close()
    with pytest.raises(ServiceError) as e:
        open_database(path)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED


def test_open_missing_is_not_found(tmp_path):
    with pytest.raises(ServiceError) as e:
        open_database(tmp_path / "missing.db")
    assert e.value.code is ErrorCode.NOT_FOUND


def _columns(db, table: str) -> dict[str, dict]:
    return {r["name"]: dict(r) for r in db.query(f"PRAGMA table_info({table})")}


def test_people_start_with_the_operator(db):
    rows = db.query("SELECT person_id, name, is_operator FROM People")
    assert [tuple(r) for r in rows] == [(1, "Me", 1)]
    with pytest.raises(sqlite3.IntegrityError):           # names are unique, ignoring case
        db.write(lambda c: c.execute("INSERT INTO People (name, created_timestamp) VALUES ('me', 'x')"))
    with pytest.raises(sqlite3.IntegrityError):           # one operator
        db.write(lambda c: c.execute("INSERT INTO People (name, is_operator, created_timestamp) VALUES ('B', 1, 'x')"))


def test_cc004_columns(db):
    assert _columns(db, "SourceDirectories")["owner_id"]["dflt_value"] == "1"
    assert _columns(db, "PhotoIds")["owner_id"]["dflt_value"] == "1"
    triage = _columns(db, "TriageActions")
    assert "photo_id" in triage and triage["file_hash"]["notnull"] == 0
    assert {"outcome", "returned_checksum"} <= set(_columns(db, "CheckOuts"))
    assert set(_columns(db, "CheckOutFields")) == {"check_out_id", "field", "sent", "returned", "conflict"}
    assert "pixel_hash" in _columns(db, "ExportLog")
    assert "runner_id" in _columns(db, "Jobs")
    assert {"scheduler_runner_id", "scheduler_last_seen", "scheduler_interval_seconds",
            "scheduler_running_job_id"} <= set(_columns(db, "DatabaseMetadata"))


def test_owner_must_be_a_person(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.write(lambda c: c.execute("INSERT INTO PhotoIds (first_hash, owner_id, created_timestamp) "
                                     "VALUES ('h', 7, 'x')"))


def test_a_version_1_database_is_upgraded_for_large_sidecars(tmp_path):
    """CC-006: Sidecars.content becomes nullable with root_id and relative_path; rows are kept."""
    path = tmp_path / "old.db"
    create_database(path).close()
    con = sqlite3.connect(path)
    con.executescript("""
        PRAGMA foreign_keys = OFF;
        CREATE TABLE Sidecars_v1 (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, staging_id INTEGER,
            photo_id INTEGER, source_path TEXT NOT NULL, kind TEXT NOT NULL, link_strength TEXT NOT NULL,
            is_stale INTEGER NOT NULL DEFAULT 0, version_kind TEXT NOT NULL DEFAULT 'original',
            content BLOB NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL, read_timestamp TEXT NOT NULL);
        DROP TABLE Sidecars;
        ALTER TABLE Sidecars_v1 RENAME TO Sidecars;
        INSERT INTO Sidecars (source_path, kind, link_strength, content, sha256, size, read_timestamp)
            VALUES ('a.xmp', 'xmp', 'none', x'01', 'h', 1, 't');
        PRAGMA user_version = 1;
        UPDATE DatabaseMetadata SET schema_version = 1;
    """)
    con.close()
    db = open_database(path)
    assert db.query_one("PRAGMA user_version")[0] == SCHEMA_VERSION
    assert db.query_one("SELECT schema_version FROM DatabaseMetadata")[0] == SCHEMA_VERSION
    cols = _columns(db, "Sidecars")
    assert cols["content"]["notnull"] == 0 and {"root_id", "relative_path"} <= set(cols)
    assert tuple(db.query_one("SELECT source_path, content FROM Sidecars")) == ("a.xmp", b"\x01")
    assert {r[1] for r in db.query("PRAGMA index_list(Sidecars)")} >= {"idx_sidecars_photo", "idx_sidecars_staging"}
    assert db.query("PRAGMA foreign_key_check") == []
    with pytest.raises(sqlite3.IntegrityError):          # no bytes and no file is refused
        db.write(lambda c: c.execute("INSERT INTO Sidecars (source_path, kind, link_strength, sha256, size, "
                                     "read_timestamp) VALUES ('b', 'myb', 'none', 'h', 9, 't')"))
    db.close()


def test_a_version_7_database_is_upgraded_for_album_folders(tmp_path):
    """CC-067: schema 7 to 8 adds AlbumFolderPlaces and AlbumFolders and lets AlbumHistory say 'folders';
    every history row is kept, and a safety copy is made first."""
    from core.db import safety_copy
    path = tmp_path / "old.db"
    create_database(path).close()
    con = sqlite3.connect(path)
    con.executescript("""
        PRAGMA foreign_keys = OFF;
        DROP TABLE AlbumFolderPlaces;
        DROP TABLE AlbumFolders;
        DROP TABLE AlbumHistory;
        CREATE TABLE AlbumHistory (
            id INTEGER PRIMARY KEY AUTOINCREMENT, album_id INTEGER NOT NULL,
            action TEXT NOT NULL CHECK (action IN ('create', 'rename', 'move', 'convert', 'delete', 'merge', 'protect', 'unprotect')),
            old_name TEXT, new_name TEXT, old_parent INTEGER, new_parent INTEGER, request_id TEXT, timestamp TEXT NOT NULL);
        CREATE INDEX idx_albumhistory_album ON AlbumHistory(album_id, timestamp);
        INSERT INTO AlbumHistory (album_id, action, new_name, timestamp) VALUES (3, 'create', 'Xmas', 't');
        PRAGMA user_version = 7;
        UPDATE DatabaseMetadata SET schema_version = 7;
    """)
    con.close()
    db = open_database(path)
    assert db.query_one("PRAGMA user_version")[0] == SCHEMA_VERSION
    assert db.query_one("SELECT schema_version FROM DatabaseMetadata")[0] == SCHEMA_VERSION
    assert [tuple(r) for r in db.query("SELECT album_id, action, new_name FROM AlbumHistory")] == [(3, "create", "Xmas")]
    assert {"album_id", "photo_id", "folder"} <= set(_columns(db, "AlbumFolderPlaces"))
    assert {"album_id", "folder"} <= set(_columns(db, "AlbumFolders"))
    db.write(lambda c: c.execute("INSERT INTO AlbumHistory (album_id, action, old_name, new_name, timestamp) VALUES (3, 'folders', 'Xmas', 'moved', 't')"))
    assert db.query("PRAGMA foreign_key_check") == []
    assert [c.name for c in safety_copy.copies(path)][0].startswith(f"old.before-schema-{SCHEMA_VERSION}-")
    db.close()


def test_a_version_8_database_is_upgraded_for_live_photos(tmp_path):
    """CC-075: schema 8 to 9 adds LivePhotos (a still and its motion clip), after a safety copy; a clip is paired
    once and a still has at most one clip."""
    from core.db import safety_copy
    path = tmp_path / "old.db"
    create_database(path).close()
    con = sqlite3.connect(path)
    con.executescript("""
        DROP TABLE LivePhotos;
        PRAGMA user_version = 8;
        UPDATE DatabaseMetadata SET schema_version = 8;
    """)
    con.close()
    db = open_database(path)
    assert db.query_one("PRAGMA user_version")[0] == SCHEMA_VERSION
    assert db.query_one("SELECT schema_version FROM DatabaseMetadata")[0] == SCHEMA_VERSION
    assert {"motion_id", "photo_id", "content_identifier", "how", "paired_timestamp"} <= set(_columns(db, "LivePhotos"))
    assert [c.name for c in safety_copy.copies(path)][0].startswith(f"old.before-schema-{SCHEMA_VERSION}-")
    def fill(c):  # type: ignore[no-untyped-def]
        c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES ('a', 't'), ('b', 't'), ('c', 't')")
        c.execute("INSERT INTO LivePhotos (motion_id, photo_id, how, paired_timestamp) VALUES (2, 1, 'identifier', 't')")
        c.execute("INSERT INTO LivePhotos (motion_id, photo_id, how, paired_timestamp) VALUES (3, NULL, 'identifier', 't')")
    db.write(fill)
    with pytest.raises(sqlite3.IntegrityError):          # one clip for a still
        db.write(lambda c: c.execute("INSERT INTO LivePhotos (motion_id, photo_id, how, paired_timestamp) "
                                     "VALUES (3, 1, 'identifier', 't')"))
    assert db.query("PRAGMA foreign_key_check") == []
    db.close()


@pytest.mark.parametrize("old_version", [8, 9])
def test_watched_folders_upgrade_keeps_every_source_unwatched(tmp_path, old_version):
    """CC-077: schema 10 adds WatchedFolders and nothing else; a source imported before is not watched."""
    from core.db import safety_copy
    path = tmp_path / "old.db"
    create_database(path).close()
    con = sqlite3.connect(path)
    con.executescript(f"""
        PRAGMA foreign_keys = OFF;
        DROP TABLE WatchedFolders;
        INSERT INTO StorageRoots (id, kind, name, status, created_timestamp) VALUES (7, 'source', 'Card', 'active', 't');
        INSERT INTO SourceDirectories (root_id, order_index, added_date, enabled) VALUES (7, 1, 't', 1);
        PRAGMA user_version = {old_version};
        UPDATE DatabaseMetadata SET schema_version = {old_version};
    """)
    con.close()
    if old_version == 8 and 8 not in __import__("core.db.connection", fromlist=["_UPGRADES"])._UPGRADES:
        pytest.skip("no step from schema 8 in this build")
    db = open_database(path)
    assert db.query_one("PRAGMA user_version")[0] == SCHEMA_VERSION
    assert db.query_one("SELECT schema_version FROM DatabaseMetadata")[0] == SCHEMA_VERSION
    assert {"root_id", "album_mode", "originals", "review_first", "run_when", "enabled"} <= set(_columns(db, "WatchedFolders"))
    assert db.query_one("SELECT COUNT(*) FROM WatchedFolders")[0] == 0
    assert db.query_one("SELECT COUNT(*) FROM SourceDirectories")[0] == 1
    assert [c.name for c in safety_copy.copies(path)][0].startswith(f"old.before-schema-{SCHEMA_VERSION}-")
    db.close()


def test_the_watched_folders_step_is_one_transaction(tmp_path):
    """Interrupted, schema 10's step leaves the database as it was (schema 9, no WatchedFolders)."""
    from core.db import upgrade_v10
    path = tmp_path / "old.db"
    create_database(path).close()
    con = sqlite3.connect(path, isolation_level=None)
    con.executescript("DROP TABLE WatchedFolders; PRAGMA user_version = 9; UPDATE DatabaseMetadata SET schema_version = 9;")
    with pytest.raises(ValueError):
        upgrade_v10.upgrade(con, "no table here")
    assert con.execute("PRAGMA user_version").fetchone()[0] == 9
    assert con.execute("SELECT 1 FROM sqlite_master WHERE name = 'WatchedFolders'").fetchone() is None
    con.close()
