"""The request context passed first to every service function.

What: who is asking, a request ID for the audit, and where the call came from.
Why: every change is audited with who and where, and every read is filtered by
user_id so version 3 sharing needs no contract change (Spec 5, Request context).
Outcome: one small immutable value that every module accepts and passes on.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from typing import Literal

Source = Literal["screen", "job", "import", "web", "mcp", "migration", "test"]
"""Where a call came from. 'screen' is the desktop app, 'web' a browser or phone
reaching a server, 'job' a background job, 'import' the import pipeline,
'mcp' a future MCP server, 'migration' the version 1 migration tool,
'test' the test suite."""

OPERATOR_USER_ID = 1
"""In version 2 every request is made by the operator, user 1."""


@dataclass(frozen=True, slots=True)
class RequestContext:
    user_id: int
    request_id: str
    source: Source
    job_id: int | None = None
    """Set when the call runs inside a background job, so audit rows link to it."""

    @staticmethod
    def new(source: Source, user_id: int = OPERATOR_USER_ID) -> "RequestContext":
        """A fresh context with a new request ID."""
        return RequestContext(user_id=user_id, request_id=uuid.uuid4().hex, source=source)

    def for_job(self, job_id: int) -> "RequestContext":
        """The context a job's work runs under: same user, source 'job', the job's ID."""
        return replace(self, source="job", job_id=job_id)
