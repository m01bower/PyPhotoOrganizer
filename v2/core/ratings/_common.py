"""What every C10 function shares: checking photo IDs, which photos are live, a photo's
current file, and queueing the write into files.

A photo is live when it has a PhotoIds row and is not in the delete vault (a DeletedFiles
row not restored). Photos waiting for approval are live: they can be rated and tagged.
"""
from __future__ import annotations

import sqlite3
from typing import Any, get_args

import core.filewriter.service as filewriter
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.shapes import DateSource, Failure, PhotoId, PhotoSummary

MAX_IDS = 10_000
COLOURS = ("Red", "Yellow", "Green", "Blue", "Purple")
_DATE_SOURCES = set(get_args(DateSource))

IN_VAULT = "EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = {col} AND COALESCE(d.is_restored, 0) = 0)"


def check_ids(photo_ids: Any) -> list[Any]:
    """The IDs without repeats, in the order given. INVALID_INPUT for an empty or too long list."""
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    return list(dict.fromkeys(p if isinstance(p, int) and not isinstance(p, bool) else str(p) for p in photo_ids))


def live_photos(conn: sqlite3.Connection, ids: list[Any]) -> set[int]:
    wanted = [p for p in ids if isinstance(p, int)]
    found: set[int] = set()
    for i in range(0, len(wanted), 500):
        chunk = wanted[i:i + 500]
        found |= {r[0] for r in conn.execute(
            f"SELECT p.photo_id FROM PhotoIds p WHERE p.photo_id IN ({','.join('?' * len(chunk))}) "
            f"AND NOT {IN_VAULT.format(col='p.photo_id')}", chunk)}
    return found


def failure(pid: Any, code: ErrorCode, reason: str) -> Failure:
    return {"id": pid, "code": str(code), "reason": reason}


def not_found(pid: Any) -> Failure:
    return failure(pid, ErrorCode.NOT_FOUND, f"photo {pid} was not found")


def from_error(pid: Any, e: ServiceError) -> Failure:
    return failure(pid, e.code, e.message)


def current_revision(conn: sqlite3.Connection, pid: PhotoId) -> sqlite3.Row | None:
    """The photo's newest UniquePhotos row (no other row revises it); None while it waits unrecorded."""
    return conn.execute(
        "SELECT * FROM UniquePhotos u WHERE u.photo_id = ? AND NOT EXISTS "
        "(SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash) ORDER BY u.rowid DESC LIMIT 1",
        (pid,)).fetchone()


def queue_writes(ctx: RequestContext, photo_ids: list[int], fields: list[str]) -> None:
    """Hand changed photos to C6: their fields wait for the write job, which starts at once for a
    small change (up to immediate_write_limit photos, videos excluded; C6 decides)."""
    for i in range(0, len(photo_ids), MAX_IDS):
        filewriter.run_queue_writes(ctx, photo_ids[i:i + MAX_IDS], fields)


def summary(conn: sqlite3.Connection, pid: PhotoId) -> PhotoSummary:
    """A grid cell for one photo."""
    cur = current_revision(conn, pid)
    f = conn.execute("SELECT media_kind, taken_local FROM PhotoFields WHERE photo_id = ?", (pid,)).fetchone()
    marks = conn.execute("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (pid,)).fetchone()
    flags = {r[0] for r in conn.execute("SELECT action_type FROM TriageActions WHERE photo_id = ? "
                                        "AND unmarked_timestamp IS NULL", (pid,))}
    review = conn.execute("SELECT review_status FROM UnreliableDates WHERE photo_id = ? ORDER BY id DESC LIMIT 1",
                          (pid,)).fetchone()
    version = conn.execute("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,)).fetchone()
    in_vault = conn.execute(f"SELECT {IN_VAULT.format(col='?')}", (pid,)).fetchone()[0]
    taken = None
    if f is not None and f["taken_local"]:
        value = f["taken_local"]
        precision = (cur["date_precision"] if cur is not None else None) or \
            ("time" if "T" in value else {4: "year", 7: "month"}.get(len(value), "day"))
        source = cur["date_source"] if cur is not None and cur["date_source"] in _DATE_SOURCES else "camera"
        taken = {"value": value, "precision": precision, "source": source}
    name = ""
    if cur is not None:
        name = (cur["relative_path"] or cur["file_name"] or "").rsplit("/", 1)[-1]
    return {  # type: ignore[typeddict-item]
        "photo_id": pid, "file_name": name, "media_kind": (f["media_kind"] if f is not None else None) or "photo",
        "taken": taken, "rating": marks["rating"] if marks else 0,
        "colour_label": marks["color_label"] if marks else None,
        "favourite": "favorite" in flags, "red_x": "delete" in flags,
        "review_status": review[0] if review else None,
        "date_level": cur["date_level"] if cur is not None else None,
        "stage": "in_vault" if in_vault else "archived" if cur is not None else "queued",
        "thumbnail_version": version[0] if version else 1,
        "file_hash": cur["file_hash"] if cur is not None else "",
    }
