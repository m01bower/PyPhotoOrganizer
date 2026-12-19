"""Schema 9 to 10 (CC-077): watched folders are chosen, one by one, with their own settings.

What: one transaction that creates WatchedFolders (when it is not there yet) and sets the schema version.
Why: Import is one-time; a source is looked at again by itself only when the operator made it a watched folder.
Outcome: the database at schema 10, or unchanged if anything fails. No row is added: every source imported
before stays an Import source and is not watched after the upgrade.
"""
from __future__ import annotations

import sqlite3

TABLE = "WatchedFolders"


def _exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


def _create(schema_sql: str) -> str:
    start = schema_sql.index(f"CREATE TABLE {TABLE} (")
    create = schema_sql[start:schema_sql.index("\n);", start) + 3]
    return create.replace(f"CREATE TABLE {TABLE} (", f"CREATE TABLE IF NOT EXISTS {TABLE} (", 1)


def upgrade(conn: sqlite3.Connection, schema_sql: str, to_version: int = 10) -> None:
    """Bring the database to schema 10 in one transaction (to_version: see connection._upgrade_9_to_10)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        if _exists(conn, "StorageRoots"):
            conn.execute(_create(schema_sql))
        conn.execute(f"PRAGMA user_version = {int(to_version)}")
        if _exists(conn, "DatabaseMetadata"):
            conn.execute("UPDATE DatabaseMetadata SET schema_version = ? WHERE id = 1", (int(to_version),))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
