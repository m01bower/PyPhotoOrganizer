"""This machine's thumbnail cache: files on disk, one ThumbnailCache row each.

What: find, store, drop and evict cached images, and the machine's cache limit.
Why: the grid of 38,000 photos must scroll without decoding originals; the
cache is per machine and rebuilt, never migrated (D-09); its limit is a
machine-only setting kept in the settings folder, not the database (D-38).
Outcome: files live under the cache folder at <hash[:2]>/<hash>_v<version>_<size>.<ext>;
ThumbnailCache.thumbnail_path is relative to that folder. Past the limit, the
images used longest ago are dropped. A row whose file is missing (another
machine, a cleared folder) counts as a miss and is replaced.

ThumbnailCache.file_modified_timestamp holds the photo's edit state key (the
orientation and edit instructions the image was drawn with), so a change made
without a version raise is still noticed.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.db.connection import Database, utc_now
from core.shared.storage import app_settings_dir, machine_id

CACHE_ENV = "PYPHOTO_THUMB_CACHE"
"""Overrides the cache folder (tests, or a faster disk)."""
SETTINGS_FILE = "cache_settings.json"
DEFAULT_LIMIT_MB = 2000
MB = 1024 * 1024
TOUCH_AFTER = timedelta(minutes=10)  # last-used time is refreshed at most this often per image


def folder() -> Path:
    path = Path(os.environ.get(CACHE_ENV) or app_settings_dir() / "thumbnails")
    path.mkdir(parents=True, exist_ok=True)
    return path


def limit_mb() -> int:
    try:
        value = json.loads((folder() / SETTINGS_FILE).read_text(encoding="utf-8")).get("limit_mb")
    except (FileNotFoundError, ValueError, AttributeError):
        return DEFAULT_LIMIT_MB
    return value if isinstance(value, int) and not isinstance(value, bool) else DEFAULT_LIMIT_MB


def save_limit_mb(value: int) -> None:
    _write_atomic(folder() / SETTINGS_FILE, json.dumps({"limit_mb": value}).encode())


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _unlink(rel: str) -> None:
    (folder() / rel).unlink(missing_ok=True)


def forget(db: Database, file_hashes: list[str]) -> int:
    """Drop every cached image of these files (every machine's rows, this machine's files): the photo was
    forgotten completely (CC-041). Returns how many rows went."""
    marks = ",".join("?" * len(file_hashes))

    def write(c: sqlite3.Connection) -> list[str]:
        mine = [r[0] for r in c.execute(f"SELECT thumbnail_path FROM ThumbnailCache WHERE machine_id = ? "
                                        f"AND file_hash IN ({marks})", (machine_id(), *file_hashes))]
        gone = c.execute(f"DELETE FROM ThumbnailCache WHERE file_hash IN ({marks})", file_hashes).rowcount
        return [*mine, str(gone)]
    *files, gone = db.write(write) if file_hashes else ["0"]
    for rel in files:
        _unlink(rel)
    return int(gone)


def lookup(db: Database, file_hash: str, version: int) -> dict[int, sqlite3.Row]:
    """The cached rows of one photo version, by thumbnail_size."""
    rows = db.query("SELECT id, thumbnail_size, thumbnail_path, file_modified_timestamp, last_accessed_timestamp "
                    "FROM ThumbnailCache WHERE machine_id = ? AND file_hash = ? AND thumbnail_version = ?",
                    (machine_id(), file_hash, version))
    return {r["thumbnail_size"]: r for r in rows}


def read(db: Database, row: sqlite3.Row) -> bytes | None:
    """The cached bytes, or None when the file is gone. Refreshes the last-used time."""
    try:
        data = (folder() / row["thumbnail_path"]).read_bytes()
    except OSError:
        return None
    stale = (datetime.now(timezone.utc) - TOUCH_AFTER).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if row["last_accessed_timestamp"] < stale:
        db.write(lambda c: c.execute("UPDATE ThumbnailCache SET last_accessed_timestamp = ? WHERE id = ?",
                                     (utc_now(), row["id"])))
    return data


def store(db: Database, file_hash: str, version: int, pixels: int, ext: str, data: bytes, state: str) -> None:
    """Save one image and its row, dropping this photo's older versions."""
    rel = f"{file_hash[:2]}/{file_hash}_v{version}_{pixels}.{ext}"
    _write_atomic(folder() / rel, data)
    now = utc_now()
    me = machine_id()

    def write(c: sqlite3.Connection) -> list[str]:
        old = [r[0] for r in c.execute("SELECT thumbnail_path FROM ThumbnailCache WHERE machine_id = ? AND file_hash = ? "
                                       "AND thumbnail_version < ?", (me, file_hash, version))]
        c.execute("DELETE FROM ThumbnailCache WHERE machine_id = ? AND file_hash = ? AND thumbnail_version < ?",
                  (me, file_hash, version))
        c.execute("INSERT INTO ThumbnailCache (file_hash, thumbnail_path, thumbnail_size, created_timestamp, "
                  "last_accessed_timestamp, file_size_bytes, file_modified_timestamp, thumbnail_version, machine_id) "
                  "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(machine_id, file_hash, thumbnail_size, thumbnail_version) "
                  "DO UPDATE SET "
                  "thumbnail_path = excluded.thumbnail_path, created_timestamp = excluded.created_timestamp, "
                  "last_accessed_timestamp = excluded.last_accessed_timestamp, "
                  "file_size_bytes = excluded.file_size_bytes, "
                  "file_modified_timestamp = excluded.file_modified_timestamp",
                  (file_hash, rel, pixels, now, now, len(data), state, version, me))
        return old

    for rel_old in db.write(write):
        _unlink(rel_old)


def drop(db: Database, file_hash: str) -> None:
    """Remove every cached image of a file (Rebuild thumbnails remakes them)."""
    rows = db.write(lambda c: c.execute("DELETE FROM ThumbnailCache WHERE machine_id = ? AND file_hash = ? "
                                        "RETURNING thumbnail_path", (machine_id(), file_hash)).fetchall())
    for r in rows:
        _unlink(r[0])


def usage(db: Database) -> tuple[int, int]:
    """(bytes used, files) of this machine's cache."""
    row = db.query_one("SELECT COALESCE(SUM(file_size_bytes), 0), COUNT(*) FROM ThumbnailCache WHERE machine_id = ?",
                       (machine_id(),))
    return int(row[0]), int(row[1])  # type: ignore[index]


def evict(db: Database) -> int:
    """Drop the images used longest ago until the cache is within its limit. Returns how many."""
    limit = limit_mb() * MB
    used, _ = usage(db)
    dropped = 0
    while used > limit:
        rows = db.query("SELECT id, thumbnail_path, COALESCE(file_size_bytes, 0) AS bytes FROM ThumbnailCache "
                        "WHERE machine_id = ? ORDER BY last_accessed_timestamp, id LIMIT 200", (machine_id(),))
        if not rows:
            break
        chosen = []
        for r in rows:
            if used <= limit:
                break
            chosen.append(r)
            used -= r["bytes"]
        db.write(lambda c: c.executemany("DELETE FROM ThumbnailCache WHERE id = ?", [(r["id"],) for r in chosen]))
        for r in chosen:
            _unlink(r["thumbnail_path"])
        dropped += len(chosen)
    return dropped
