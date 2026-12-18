"""Schema 5 to 6 (CC-058): sidecars are absorbed, never kept in the archive; edits made on an iPhone.

What: one transaction that
- rebuilds Sidecars with the new column dropped (what was not kept of a large sidecar), the kind
  'iphone_render' (Apple's IMG_E1234.* edited copy) and a CHECK that also lets a row keep only its
  parsed fields (no bytes, no place, a dropped note);
- rebuilds PhotoIssues so its issue may be 'iphone_edits' (a question about iPhone edits);
- creates IPhoneEdits and its index.
Every row is kept as it is. Rows recorded by place (CC-006) are absorbed later, at engine start, by
core.imports (_absorb), which needs the disks and the other modules, not just the database.
Why: the archive holds images only (Spec 3, "Sidecars are absorbed, not copied").
Outcome: the database at schema 6, or unchanged at schema 5 if anything fails.
"""
from __future__ import annotations

import sqlite3

TABLES = ("Sidecars", "PhotoIssues")


def _part(schema_sql: str, table: str) -> tuple[str, list[str]]:
    start = schema_sql.index(f"CREATE TABLE {table} (")
    create = schema_sql[start:schema_sql.index("\n);", start) + 3]
    indexes = [line.split(";", 1)[0] for line in schema_sql.splitlines()
               if line.startswith("CREATE INDEX") and f" ON {table}(" in line]
    return create, indexes


def _rebuild(conn: sqlite3.Connection, schema_sql: str, table: str) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is None:
        return
    create, indexes = _part(schema_sql, table)
    cols = ", ".join(r[1] for r in conn.execute(f"PRAGMA table_info({table})"))
    conn.execute(create.replace(f"CREATE TABLE {table} (", f"CREATE TABLE {table}_new (", 1))
    conn.execute(f"INSERT INTO {table}_new ({cols}) SELECT {cols} FROM {table}")
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"ALTER TABLE {table}_new RENAME TO {table}")
    for index in indexes:
        conn.execute(index)


def upgrade(conn: sqlite3.Connection, schema_sql: str) -> None:
    """Bring a schema 5 database to schema 6 in one transaction."""
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            for table in TABLES:
                _rebuild(conn, schema_sql, table)
            create, indexes = _part(schema_sql, "IPhoneEdits")
            conn.execute(create.replace("CREATE TABLE IPhoneEdits (", "CREATE TABLE IF NOT EXISTS IPhoneEdits (", 1))
            for index in indexes:
                conn.execute(index.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1))
            if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise sqlite3.IntegrityError("the database upgrade found broken links")
            conn.execute("PRAGMA user_version = 6")
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'DatabaseMetadata'").fetchone():
                conn.execute("UPDATE DatabaseMetadata SET schema_version = 6 WHERE id = 1")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
