"""Schema 11 to 12 (CC-101): a small picture the import kept is a question in Needs review.

What: one transaction that rebuilds PhotoIssues so its issue may be 'small_picture' (a picture whose long
side is under the photo filter's "Ask about" size: keep it or delete it), and sets the schema version.
Why: pictures with a long side from 400 to 799 pixels are no longer left out silently (Spec 3, Step 3).
Outcome: the database at schema 12 with every row kept as it is, or unchanged at schema 11 if anything fails.
"""
from __future__ import annotations

import sqlite3

from core.db.upgrade_v6 import _rebuild


def upgrade(conn: sqlite3.Connection, schema_sql: str, to_version: int = 12) -> None:
    """Bring a schema 11 database to schema 12 in one transaction."""
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _rebuild(conn, schema_sql, "PhotoIssues")
            if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise sqlite3.IntegrityError("the database upgrade found broken links")
            conn.execute(f"PRAGMA user_version = {int(to_version)}")
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'DatabaseMetadata'").fetchone():
                conn.execute("UPDATE DatabaseMetadata SET schema_version = ? WHERE id = 1", (int(to_version),))
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
