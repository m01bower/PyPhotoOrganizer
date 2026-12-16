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
