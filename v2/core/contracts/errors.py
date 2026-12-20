"""The one error type every service function raises for expected problems.

What: ServiceError with a code, a plain message and details.
Why: callers on the desktop, in a browser, on a phone or over MCP all handle
errors the same way, and the web layer (C17) maps each code to one web code
(Spec 5, Errors).
Outcome: functions never crash on expected problems; anything that is not a
ServiceError is a bug.
"""
from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    NOT_FOUND = "NOT_FOUND"
    """The ID does not exist, or who is asking may not see it."""
    INVALID_INPUT = "INVALID_INPUT"
    """A missing or wrong input."""
    CONFLICT = "CONFLICT"
    """The change clashes with the current state, such as deleting a protected album."""
    PRECONDITION_FAILED = "PRECONDITION_FAILED"
    """Something must happen first, such as signing in to Google."""
    PERMISSION_DENIED = "PERMISSION_DENIED"
    """Who is asking may not do this."""
    BUSY = "BUSY"
    """The database stayed busy after the wait-and-retry."""
    EXTERNAL_FAILED = "EXTERNAL_FAILED"
    """ExifTool, Google or a disk failed."""
    NOT_AVAILABLE = "NOT_AVAILABLE"
    """The feature is switched off on the Features page."""


HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.INVALID_INPUT: 400,
    ErrorCode.CONFLICT: 409,
    ErrorCode.PRECONDITION_FAILED: 412,
    ErrorCode.PERMISSION_DENIED: 403,
    ErrorCode.BUSY: 503,
    ErrorCode.EXTERNAL_FAILED: 502,
    ErrorCode.NOT_AVAILABLE: 409,
}


class ServiceError(Exception):
    def __init__(self, code: ErrorCode, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = ErrorCode(code)
        self.message = message
        self.details: dict[str, Any] = details or {}

    def to_dict(self) -> dict[str, Any]:
        """The JSON body the web layer sends: {code, message, details}."""
        return {"code": str(self.code), "message": self.message, "details": self.details}

    def __repr__(self) -> str:
        return f"ServiceError({self.code!s}, {self.message!r}, {self.details!r})"


def not_found(kind: str, id_: object) -> ServiceError:
    """Shorthand for the most common error: '<kind> <id> was not found'."""
    return ServiceError(ErrorCode.NOT_FOUND, f"{kind} {id_} was not found", {"kind": kind, "id": id_})


def invalid(field: str, why: str) -> ServiceError:
    """Shorthand for a bad input naming the field and why."""
    return ServiceError(ErrorCode.INVALID_INPUT, f"{field}: {why}", {"field": field})


def feature_off(feature: str) -> ServiceError:
    """Raised when a call needs a feature switched off on the Features page."""
    name = {"review_before_archive": "Wait for my approval"}.get(feature, feature.replace("_", " "))   # as on screen
    return ServiceError(ErrorCode.NOT_AVAILABLE, f"{name[:1].upper()}{name[1:]} is off. Turn it on in Settings › Features",
                        {"feature": feature})
