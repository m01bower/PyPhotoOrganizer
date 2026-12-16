"""Where a sidecar's bytes are: in the database or in a file (CC-006).

What: a sidecar up to INLINE_LIMIT bytes is kept in Sidecars.content; a larger one
stays a file (content NULL) at Sidecars.root_id + relative_path, and only its SHA-256
and size are recorded. measure() decides for a file without reading a large one into
memory; path_of() and read_bytes() find the bytes again for any row.
Why: an editing app's companion files (.myb, 1-73 MB each) put 6.4 GB into the database
on a real import and slowed every later step.
Outcome: every module that writes or reads Sidecars uses the same limit and the same rule.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import Database
from core.shared import storage

INLINE_LIMIT = 64 * 1024
"""Largest sidecar, in bytes, whose bytes go into Sidecars.content."""

_CHUNK = 1024 * 1024


def file_sha256(path: Path) -> tuple[str, int]:
    """SHA-256 and size of a file, read in chunks."""
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def measure(path: Path) -> tuple[bytes | None, str, int]:
    """(content, sha256, size) of a sidecar file: content only when it is at most INLINE_LIMIT bytes;
    a larger file is hashed in chunks and never held in memory. OSError when it cannot be read."""
    if path.stat().st_size <= INLINE_LIMIT:
        data = path.read_bytes()
        if len(data) <= INLINE_LIMIT:
            return data, hashlib.sha256(data).hexdigest(), len(data)
    sha, size = file_sha256(path)
    return None, sha, size


def path_of(db: Database, row: Any) -> Path:
    """The file of a sidecar kept as a file (content NULL). EXTERNAL_FAILED when its disk is not here."""
    if row["root_id"] is None or not row["relative_path"]:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the sidecar has no stored bytes and no file")
    return storage.resolve(db, row["root_id"], row["relative_path"])


def read_bytes(db: Database, row: Any) -> bytes:
    """A sidecar's bytes: its content, else its file (for callers that need the bytes themselves;
    copy a large one with path_of instead). EXTERNAL_FAILED when the file is missing or changed."""
    if row["content"] is not None:
        return bytes(row["content"])
    try:
        data = path_of(db, row).read_bytes()
    except OSError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the sidecar file cannot be read: {exc.strerror or exc}") from exc
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the sidecar file changed since it was recorded")
    return data
