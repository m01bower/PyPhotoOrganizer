"""Schema 10 to 11 (CC-093): the owner's corrections to similar groups are kept for 4.0 learning.

What: one transaction that adds SimilarGroups.made_with (the similar settings a group was made with),
creates SimilarCorrections and its index (when not there yet), and sets the schema version.
Why: 4.0 learns what "alike" means from what the owner took out, kept or chose; the numbers are only
known at the moment of the correction, so they are written down from 3.0 on.
Outcome: the database at schema 11, or unchanged if anything fails. No row is changed; groups made
before keep made_with empty (their settings were not written down).
"""
from __future__ import annotations

import sqlite3

TABLE = "SimilarCorrections"


def _exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


def _part(schema_sql: str) -> tuple[str, list[str]]:
    start = schema_sql.index(f"CREATE TABLE {TABLE} (")
    create = schema_sql[start:schema_sql.index("\n);", start) + 3]
    create = create.replace(f"CREATE TABLE {TABLE} (", f"CREATE TABLE IF NOT EXISTS {TABLE} (", 1)
    indexes = [line.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1) for line in schema_sql.splitlines()
               if line.startswith("CREATE INDEX") and f" ON {TABLE}(" in line]
    return create, indexes


def upgrade(conn: sqlite3.Connection, schema_sql: str, to_version: int = 11) -> None:
    """Bring the database to schema 11 in one transaction."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        if _exists(conn, "SimilarGroups"):
            cols = {r[1] for r in conn.execute("PRAGMA table_info(SimilarGroups)")}
            if "made_with" not in cols:
                conn.execute("ALTER TABLE SimilarGroups ADD COLUMN made_with TEXT")
            create, indexes = _part(schema_sql)
            conn.execute(create)
            for index in indexes:
                conn.execute(index)
        conn.execute(f"PRAGMA user_version = {int(to_version)}")
        if _exists(conn, "DatabaseMetadata"):
            conn.execute("UPDATE DatabaseMetadata SET schema_version = ? WHERE id = 1", (int(to_version),))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
