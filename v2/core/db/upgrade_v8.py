"""Schema 7 to 8 (CC-067): a folder-tree album's own folders.

What: one transaction that
- creates AlbumFolderPlaces (a photo's place in a folder-tree album after Move to folder) and AlbumFolders
  (empty folders made with New folder here), with their index;
- rebuilds AlbumHistory so its action may be 'folders'; every row is kept as it is.
Why: the operator moves photos between the folders of an imported tree inside the album only; where a photo
was found at import (PhotoFolders) never changes.
Outcome: the database at schema 8, or unchanged at schema 7 if anything fails.
"""
from __future__ import annotations

import sqlite3

NEW_TABLES = ("AlbumFolderPlaces", "AlbumFolders")


def _part(schema_sql: str, table: str) -> tuple[str, list[str]]:
    start = schema_sql.index(f"CREATE TABLE {table} (")
    create = schema_sql[start:schema_sql.index("\n);", start) + 3]
    indexes = [line.split(";", 1)[0] for line in schema_sql.splitlines()
               if line.startswith("CREATE INDEX") and f" ON {table}(" in line]
    return create, indexes


def _exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


def _rebuild_history(conn: sqlite3.Connection, schema_sql: str) -> None:
    if not _exists(conn, "AlbumHistory"):
        return
    create, indexes = _part(schema_sql, "AlbumHistory")
    cols = ", ".join(r[1] for r in conn.execute("PRAGMA table_info(AlbumHistory)"))
    conn.execute(create.replace("CREATE TABLE AlbumHistory (", "CREATE TABLE AlbumHistory_new (", 1))
    conn.execute(f"INSERT INTO AlbumHistory_new ({cols}) SELECT {cols} FROM AlbumHistory")
    conn.execute("DROP TABLE AlbumHistory")
    conn.execute("ALTER TABLE AlbumHistory_new RENAME TO AlbumHistory")
    for index in indexes:
        conn.execute(index)


def upgrade(conn: sqlite3.Connection, schema_sql: str) -> None:
    """Bring a schema 7 database to schema 8 in one transaction."""
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _rebuild_history(conn, schema_sql)
            if _exists(conn, "Albums"):
                for table in NEW_TABLES:
                    create, indexes = _part(schema_sql, table)
                    conn.execute(create.replace(f"CREATE TABLE {table} (", f"CREATE TABLE IF NOT EXISTS {table} (", 1))
                    for index in indexes:
                        conn.execute(index.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1))
            if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise sqlite3.IntegrityError("the database upgrade found broken links")
            conn.execute("PRAGMA user_version = 8")
            if _exists(conn, "DatabaseMetadata"):
                conn.execute("UPDATE DatabaseMetadata SET schema_version = 8 WHERE id = 1")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
