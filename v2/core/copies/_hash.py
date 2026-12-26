"""Step 4a: fingerprint every file that passed the filter (file, content and perceptual hash).

Files are read outside the write transaction, side by side on the import's worker pool
(core.shared.workers); one transaction per batch saves the hashes and sets step 'hashed'.
A file that cannot be read fails alone; one that is damaged or cut off goes on, as it may be the only copy there
is, and is named as a problem of the import (read_error, CC-089).
"""
from __future__ import annotations

import sqlite3

from core.contracts.context import RequestContext
from core.contracts.shapes import Failure, SessionId, StepProgress
from core.copies._common import INACTIVE_SQL, SOURCE_COLUMNS, fail_file, require_session, source_file
from core.copies._hashing import Fingerprints, fingerprint
from core.db.connection import Database
from core.shared import damage, features, workers

_WAITING = f"session_id = ? AND step = 'filtered' AND status NOT IN {INACTIVE_SQL}"


def run(ctx: RequestContext, db: Database, session_id: SessionId, limit: int) -> StepProgress:
    require_session(db, session_id)
    want_perceptual = features.is_on(db, "similar_photos")
    rows = db.query(f"SELECT id, {SOURCE_COLUMNS}, media_kind FROM ImportStaging WHERE {_WAITING} ORDER BY id LIMIT ?",
                    (session_id, limit))

    def one(r: sqlite3.Row) -> tuple[int, Fingerprints | OSError]:
        try:
            return r["id"], fingerprint(source_file(r), r["media_kind"] == "video", want_perceptual)
        except OSError as e:
            return r["id"], e
    results = workers.map(one, rows)

    def write(conn: sqlite3.Connection) -> list[Failure]:
        failures: list[Failure] = []
        for file_id, fp in results:
            if isinstance(fp, OSError):
                failures.append(fail_file(conn, file_id, damage.why(fp)))
            else:
                # A cut-off picture is worse news than details that could not be read (CC-103): its words win.
                conn.execute("UPDATE ImportStaging SET file_hash = ?, content_hash = ?, perceptual_hash = ?, "
                             "read_error = CASE WHEN read_error IS NULL OR (read_error = ? AND ? IS NOT NULL) "
                             "THEN ? ELSE read_error END, step = 'hashed' WHERE id = ?",
                             (fp.file_hash, fp.content_hash, fp.perceptual_hash, damage.WEAKER, fp.damage, fp.damage,
                              file_id))
        return failures

    failures = db.write(write) if rows else []
    remaining = db.query_one(f"SELECT COUNT(*) FROM ImportStaging WHERE {_WAITING}", (session_id,))[0]
    return {"done": len(rows) - len(failures), "remaining": remaining, "failed": failures}
