"""Schema 11 to 12 (CC-101): PhotoIssues may be 'small_picture'; the table is rebuilt with every row kept, in one
transaction, after a safety copy."""
from __future__ import annotations

import sqlite3

import pytest

from core.db import SCHEMA_VERSION, create_database, open_database
from core.db.connection import _schema_sql
from core.db.upgrade_v12 import upgrade


def _as_schema_11(path) -> None:
    create_database(path).close()
    con = sqlite3.connect(path, isolation_level=None)
    create = _schema_sql()
    start = create.index("CREATE TABLE PhotoIssues (")
    table = create[start:create.index("\n);", start) + 3].replace(", 'small_picture'", "")
    con.execute("PRAGMA foreign_keys = OFF")
    con.execute("DROP TABLE PhotoIssues")
    con.execute(table)
    con.execute("CREATE INDEX idx_issues_issue ON PhotoIssues(issue)")
    con.execute("INSERT INTO PhotoIds (photo_id, first_hash, created_timestamp) VALUES (7, 'h', 'then')")
    con.execute("INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) VALUES (7, 'no_date', 'd', 'then')")
    con.execute("PRAGMA user_version = 11")
    con.execute("UPDATE DatabaseMetadata SET schema_version = 11")
    con.close()


def test_schema_11_is_upgraded_with_rows_kept(tmp_path):
    path = tmp_path / "lib.db"
    _as_schema_11(path)
    con = sqlite3.connect(path)
    with pytest.raises(sqlite3.IntegrityError):         # schema 11 refuses the new kind
        con.execute("INSERT INTO PhotoIssues VALUES (7, 'small_picture', NULL, 'now')")
    con.close()
    db = open_database(path)
    try:
        assert SCHEMA_VERSION == 12 and db.query_one("PRAGMA user_version")[0] == 12
        assert db.query_one("SELECT schema_version FROM DatabaseMetadata")[0] == 12
        assert [tuple(r) for r in db.query("SELECT photo_id, issue, detail FROM PhotoIssues")] == [(7, "no_date", "d")]
        db.write(lambda c: c.execute("INSERT INTO PhotoIssues VALUES (7, 'small_picture', NULL, 'now')"))
        assert db.query_one("SELECT 1 FROM sqlite_master WHERE name = 'idx_issues_issue'") is not None
    finally:
        db.close()
    assert len(list(tmp_path.glob("lib.before-schema-12-*.db"))) == 1


def test_a_failed_upgrade_leaves_schema_11(tmp_path):
    path = tmp_path / "lib.db"
    _as_schema_11(path)
    con = sqlite3.connect(path, isolation_level=None)
    with pytest.raises(sqlite3.Error):
        upgrade(con, _schema_sql().replace("CREATE TABLE PhotoIssues (", "CREATE TABLE PhotoIssues (issue TEXT,", 1))
    assert con.execute("PRAGMA user_version").fetchone()[0] == 11
    assert con.execute("SELECT COUNT(*) FROM PhotoIssues").fetchone()[0] == 1
    con.close()
