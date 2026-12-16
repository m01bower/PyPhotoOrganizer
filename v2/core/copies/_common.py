"""Small parts the copies steps and lists share: the session check, finding a source file,
and recording a failed file.

C2 writes only its own ImportStaging columns (hashes, group_key, photo_id, step
filtered/hashed/grouped, status Filtered, problem on failure) and its own
FileProcessingLog rows.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.contracts.shapes import Failure, SessionId
from core.db.connection import Database, utc_now
from core.shared import runtime, storage

# Rows that never go through steps 3 and 4: sidecars with no photo, files the app does not read,
# and files the filter left out.
INACTIVE_SQL = "('Unpaired', 'Skipped', 'Filtered')"


def require_session(db: Database, session_id: SessionId) -> sqlite3.Row:
    row = db.query_one("SELECT session_id, review_before_archive FROM ImportSession WHERE session_id = ?",
                       (session_id,))
    if row is None:
        raise not_found("import session", session_id)
    return row


SOURCE_COLUMNS = "source_path, source_root_id, source_relative_path"


def source_file(row: sqlite3.Row) -> Path:
    """The file as found: its source root and relative path on this machine (CC-002), else the
    path as read (rows from before the source root columns)."""
    if row["source_relative_path"] and row["source_root_id"] is not None:
        try:
            return storage.resolve(runtime.db(), row["source_root_id"], row["source_relative_path"])
        except ServiceError:
            pass
    return Path(row["source_path"])


def fail_file(conn: sqlite3.Connection, file_id: int, reason: str,
              code: ErrorCode = ErrorCode.EXTERNAL_FAILED) -> Failure:
    """Set a file's step to 'failed' with its problem; the rest of the import goes on."""
    conn.execute("UPDATE ImportStaging SET step = 'failed', problem = ? WHERE id = ?", (reason, file_id))
    return {"id": file_id, "code": str(code), "reason": reason}


def log_file(conn: sqlite3.Connection, session_id: str, source_path: str, operation: str, status: str,
             **columns: object) -> None:
    """Append one FileProcessingLog row (each import step writes its own rows)."""
    names = ["session_id", "source_path", "operation", "status", "process_timestamp", *columns]
    values = [session_id, source_path, operation, status, utc_now(), *columns.values()]
    conn.execute(f"INSERT INTO FileProcessingLog ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                 values)
