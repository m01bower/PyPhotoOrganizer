"""Paging rules shared by every list_ and find_ call (Spec 5, Lists and pages).

What: page size limits and an opaque cursor.
Why: nothing returns an unbounded list; a 38,000-photo library must page.
Outcome: every list behaves the same; callers pass back next_cursor untouched.
"""
from __future__ import annotations

import base64
import json
from typing import Any

from core.contracts.errors import ErrorCode, ServiceError

DEFAULT_PAGE_SIZE = 200
MAX_PAGE_SIZE = 1000


def check_page_size(size: int | None) -> int:
    """Return the page size to use: the default when None, INVALID_INPUT outside 1..1000."""
    if size is None:
        return DEFAULT_PAGE_SIZE
    if not isinstance(size, int) or size < 1 or size > MAX_PAGE_SIZE:
        raise ServiceError(ErrorCode.INVALID_INPUT, f"page size must be 1 to {MAX_PAGE_SIZE}",
                           {"field": "page_size"})
    return size


def encode_cursor(position: dict[str, Any]) -> str:
    """Make an opaque cursor from a module's own position data (keyset values, never an offset into changing data)."""
    raw = json.dumps(position, separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    """Read a cursor made by encode_cursor; None or '' means the first page. A damaged cursor is INVALID_INPUT."""
    if not cursor:
        return None
    try:
        pad = "=" * (-len(cursor) % 4)
        value = json.loads(base64.urlsafe_b64decode(cursor + pad))
        if not isinstance(value, dict):
            raise ValueError
        return value
    except (ValueError, json.JSONDecodeError):
        raise ServiceError(ErrorCode.INVALID_INPUT, "the page cursor is not valid", {"field": "cursor"}) from None
