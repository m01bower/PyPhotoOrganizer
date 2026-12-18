"""The database snapshot: taken, checked, fingerprinted and test-restored (D-45, rule 3 and 10).

What: SQLite's online backup API copies the open database (WAL included) into a local file
beside the journal; PRAGMA integrity_check must answer ok; its row counts, a digest of every
photo's date and a fingerprint of its content are recorded. test_restore() reads a snapshot back
from the backup folder, checks its SHA-256, runs integrity_check, opens it as a library database
(schema check and upgrade on the copy) and compares the counts and the dates digest.
Why: a backup that has never been restored is not trusted; and a second run with nothing new must
change nothing (the fingerprint leaves out what changes by itself: jobs, the thumbnail cache, the
backup's own bookkeeping).
Outcome: take(), facts(), fingerprint(), test_restore().
"""
from __future__ import annotations

import hashlib
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from core.backup._fs import FS

PAGES_PER_STEP = 4096
SKIP_TABLES = {"Jobs", "ThumbnailCache"}
SKIP_META = {"last_used_date", "last_backup_timestamp", "last_backup_status", "scheduler_runner_id",
             "scheduler_last_seen", "scheduler_interval_seconds", "scheduler_running_job_id",
             "library_generation", "backup_lineage"}


class SnapshotFailed(Exception):
    pass


def take(database_path: Path, dest: Path) -> None:
    """Copy the live database into dest with the online backup API (a consistent copy while it runs)."""
    dest.unlink(missing_ok=True)
    src = sqlite3.connect(database_path, timeout=60)
    out = sqlite3.connect(dest)
    try:
        src.backup(out, pages=PAGES_PER_STEP)
        out.execute("PRAGMA journal_mode = DELETE")
        out.commit()
    finally:
        out.close()
        src.close()


def _tables(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                                       "ORDER BY name")]


def facts(path: Path) -> dict[str, Any]:
    """integrity, row counts, photos, albums and the dates digest of a database file (opened read-only)."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        result = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
        ok = result == ["ok"]
        counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in _tables(conn)} if ok else {}
        dates = hashlib.sha256()
        if ok:
            for row in conn.execute("SELECT file_hash, photo_id, create_datetime, date_precision FROM UniquePhotos "
                                    "ORDER BY file_hash"):
                dates.update(repr(tuple(row)).encode())
        return {"integrity": ok, "integrity_result": result[:5], "counts": counts,
                "photos": counts.get("PhotoIds", 0), "albums": counts.get("Albums", 0),
                "dates_digest": dates.hexdigest()}
    finally:
        conn.close()


def fingerprint(conn: sqlite3.Connection) -> str:
    """A digest of the library's content, without what changes by itself (inside one read transaction)."""
    sha = hashlib.sha256()
    conn.execute("BEGIN")
    try:
        for t in _tables(conn):
            if t in SKIP_TABLES:
                continue
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')]
            if t == "DatabaseMetadata":
                cols = [c for c in cols if c not in SKIP_META]
            sha.update(f"\x00{t}\x00".encode())
            cur = conn.execute(f'SELECT {",".join(chr(34) + c + chr(34) for c in cols)} FROM "{t}"')
            while True:
                rows = cur.fetchmany(2000)
                if not rows:
                    break
                for row in rows:
                    sha.update(repr(tuple(row)).encode())
    finally:
        conn.execute("COMMIT")
    return sha.hexdigest()


def test_restore(fs: FS, target_db: Path, expected_sha: str, expected: dict[str, Any], work: Path) -> dict[str, Any]:
    """Read the snapshot back from the backup folder into work, and prove it."""
    from core.db.connection import open_database
    copy = work / "test-restore.db"
    copy.unlink(missing_ok=True)
    sha = hashlib.sha256()
    fs.drop_cache(target_db)
    with fs.open_read(target_db) as f, open(copy, "wb") as out:
        for chunk in fs.read_chunks(f, target_db):
            sha.update(chunk)
            out.write(chunk)
    if sha.hexdigest() != expected_sha:
        raise SnapshotFailed("the database read back from the backup folder differs from the one written")
    got = facts(copy)
    if not got["integrity"]:
        raise SnapshotFailed("the database read back from the backup folder failed its integrity check")
    if got["counts"] != expected["counts"] or got["dates_digest"] != expected["dates_digest"]:
        raise SnapshotFailed("the database read back from the backup folder has other counts than the library")
    opened = open_database(copy)          # the app can open it (an older schema is upgraded, on the copy only)
    try:
        opened.query_one("SELECT COUNT(*) FROM UniquePhotos")
    finally:
        opened.close()
    for suffix in ("", "-wal", "-shm"):
        Path(str(copy) + suffix).unlink(missing_ok=True)
    return {"integrity": True, "counts_match": True, "photos": got["photos"], "albums": got["albums"]}


def copy_local(src: Path, dest: Path) -> None:
    shutil.copyfile(src, dest)
