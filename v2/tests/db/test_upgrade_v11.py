"""Schema 10 to 11 (CC-093): SimilarGroups.made_with and SimilarCorrections are added in one transaction,
rows are kept, a safety copy is made first."""
from __future__ import annotations

import sqlite3

from core.db import SCHEMA_VERSION, create_database, open_database


def _as_schema_10(path) -> None:
    create_database(path).close()
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("DROP TABLE SimilarCorrections")
    con.execute("INSERT INTO SimilarGroups (kind, status, created_timestamp) VALUES ('similar', 'open', 'then')")
    con.execute("ALTER TABLE SimilarGroups DROP COLUMN made_with")
    con.execute("PRAGMA user_version = 10")
    con.execute("UPDATE DatabaseMetadata SET schema_version = 10")
    con.close()


def test_schema_10_is_upgraded_with_rows_kept(tmp_path):
    path = tmp_path / "lib.db"
    _as_schema_10(path)
    db = open_database(path)
    try:
        assert SCHEMA_VERSION >= 11 and db.query_one("PRAGMA user_version")[0] == SCHEMA_VERSION
        assert db.query_one("SELECT schema_version FROM DatabaseMetadata")[0] == SCHEMA_VERSION
        assert [tuple(r) for r in db.query("SELECT kind, made_with FROM SimilarGroups")] == [("similar", None)]
        assert db.query("SELECT * FROM SimilarCorrections") == []
        assert db.query_one("SELECT 1 FROM sqlite_master WHERE name = 'idx_similar_corrections_group'") is not None
    finally:
        db.close()
    assert len(list(tmp_path.glob(f"lib.before-schema-{SCHEMA_VERSION}-*.db"))) == 1
