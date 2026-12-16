"""Import anyway: the operator overrides the photo filter for some files (today's override skip).

The override is C2's decision and is recorded in the audit; the import job (C1) does
the work, taking the files past the filter.
"""
from __future__ import annotations

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.contracts.shapes import JobId, SessionId
from core.copies._common import require_session
from core.db.connection import Database
import core.imports.service as imports
from core.shared.audit_route import record_change


def start(ctx: RequestContext, db: Database, session_id: SessionId, file_ids: list[int]) -> JobId:
    require_session(db, session_id)
    if not isinstance(file_ids, list) or not file_ids:
        raise invalid("file_ids", "at least one file is needed")
    job_id = imports.start_retry_import_files(ctx, session_id, file_ids, which="filtered")
    db.write(lambda conn: record_change(ctx, conn, "import_session", session_id, "import_anyway",
                                        None, sorted(set(file_ids))))
    return job_id
