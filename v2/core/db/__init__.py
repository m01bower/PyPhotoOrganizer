"""A1: the database and its access layer.

What: the frozen version 2 schema (schema.sql), connections with the agreed
SQLite settings, transactions with wait-and-retry, and batched writes.
Why: every module reaches SQLite the same way, so WAL, the busy wait and the
batch size are set once (Spec 3, Database: SQLite only; Stack decisions SD-02).
Outcome: modules import core.db for connections and never open sqlite3 directly.

Only engine modules use this package. The web layer (C17) and the screens
never import it; tests/architecture enforces that.
"""
from core.db.connection import (Database, open_database, create_database, SCHEMA_VERSION,
                                BATCH_SIZE, utc_now)

__all__ = ["Database", "open_database", "create_database", "SCHEMA_VERSION", "BATCH_SIZE", "utc_now"]
