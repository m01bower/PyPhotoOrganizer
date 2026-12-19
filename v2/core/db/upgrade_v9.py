"""Schema 8 to 9 (CC-075): Live Photos, a still and its motion clip shown as one item.

What: one transaction that creates LivePhotos and its index.
Why: a Live Photo is two files (the still and a short .MOV); the library shows them as one, and the
clip follows the still. Which clips belong to which stills is worked out after the upgrade, at engine
start (core.images._live.pair_at_start), from what was read at import; nothing is paired here.
Outcome: the database at schema 9, or unchanged at schema 8 if anything fails.
"""
from __future__ import annotations

import sqlite3


def _part(schema_sql: str, table: str) -> tuple[str, list[str]]:
    start = schema_sql.index(f"CREATE TABLE {table} (")
    create = schema_sql[start:schema_sql.index("\n);", start) + 3]
    indexes = [line.split(";", 1)[0] for line in schema_sql.splitlines()
               if line.startswith(("CREATE INDEX", "CREATE UNIQUE INDEX")) and f" ON {table}(" in line]
    return create, indexes


def upgrade(conn: sqlite3.Connection, schema_sql: str) -> None:
    """Bring a schema 8 database to schema 9 in one transaction."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'PhotoIds'").fetchone():
            create, indexes = _part(schema_sql, "LivePhotos")
            conn.execute(create.replace("CREATE TABLE LivePhotos (", "CREATE TABLE IF NOT EXISTS LivePhotos (", 1))
            for index in indexes:
                conn.execute(index.replace("INDEX ", "INDEX IF NOT EXISTS ", 1))
        conn.execute("PRAGMA user_version = 9")
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'DatabaseMetadata'").fetchone():
            conn.execute("UPDATE DatabaseMetadata SET schema_version = 9 WHERE id = 1")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
