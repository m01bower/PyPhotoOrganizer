"""New PhotoIssues kinds without a new schema version (CC-103).

What: widen() rebuilds PhotoIssues, rows kept as they are, when the table's CHECK in the database lacks a kind the
shipped schema.sql lists (such as 'damaged_file'). Run by open_database after the version upgrades, every open;
it is a no-op once the table matches.
Why: a new kind of question in Needs review is only a longer list of allowed words. A schema version step for each
would make every such change a new version; the CHECK is SQLite's own and can only change by rebuilding the table.
Outcome: one transaction (foreign keys off for the rebuild, checked before it commits); interrupted, the database is
left as it was and the next open does it again.
"""
from __future__ import annotations

import re
import sqlite3

TABLE = "PhotoIssues"
_KIND = re.compile(r"'([a-z0-9_]+)'")


def kinds(create_sql: str) -> set[str]:
    """The words a PhotoIssues CREATE TABLE allows as issue (comments left out)."""
    text = "\n".join(line.split("--", 1)[0] for line in create_sql.splitlines())
    at = text.find("CHECK (issue IN (")
    if at < 0:
        return set()
    return set(_KIND.findall(text[at:text.find("))", at)]))


def needs_widening(conn: sqlite3.Connection, schema_sql: str) -> bool:
    from core.db.upgrade_v6 import _part
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (TABLE,)).fetchone()
    if row is None or not row[0]:
        return False
    return not kinds(_part(schema_sql, TABLE)[0]) <= kinds(row[0])


def widen(conn: sqlite3.Connection, schema_sql: str) -> bool:
    """Rebuild PhotoIssues with the shipped CHECK when the database's lacks a kind. True when it was rebuilt."""
    from core.db.upgrade_v6 import _rebuild
    if not needs_widening(conn, schema_sql):
        return False
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if needs_widening(conn, schema_sql):     # another process may have done it while this one waited
                _rebuild(conn, schema_sql, TABLE)
                if conn.execute(f"PRAGMA foreign_key_check({TABLE})").fetchone() is not None:
                    raise sqlite3.IntegrityError("the issue list rebuild found broken links")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    return True
