"""This computer's backup journal: settings, progress and what is known checked (D-45).

What: a small SQLite file in "<database file>.backup/" beside the library's database (never inside
the backup folder, never in the database itself, so a restored database never brings back an old
journal). It holds this computer's backup settings, the files of the backup folder it has read back
and checked (by SHA-256), a cache of this computer's file hashes, the problems seen, and the runs.
Why: rule 6, resumable and idempotent. A run that is interrupted at any instant continues from
what the journal knows; the journal is only ever a shortcut: nothing in it is trusted over the
files themselves. A lost or damaged journal is set aside and rebuilt by reading the backup folder
again (slow, but safe).
Outcome: Journal(path) opens (or rebuilds) it; every write is its own transaction (WAL,
synchronous FULL), so a crash leaves it as it was before or after each step.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from core.db.connection import utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS objects (target TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
    checked TEXT NOT NULL, ctime_ns INTEGER NOT NULL DEFAULT -1, PRIMARY KEY (target, sha256));
CREATE TABLE IF NOT EXISTS unreferenced (target TEXT NOT NULL, sha256 TEXT NOT NULL, since TEXT NOT NULL,
    snapshots INTEGER NOT NULL DEFAULT 0, last_day TEXT NOT NULL DEFAULT '', days INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (target, sha256));
CREATE TABLE IF NOT EXISTS local_hash (root_id INTEGER NOT NULL, rel TEXT NOT NULL, size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL, ino INTEGER NOT NULL, sha256 TEXT NOT NULL, ctime_ns INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (root_id, rel));
CREATE TABLE IF NOT EXISTS suspect (root_id INTEGER NOT NULL, rel TEXT NOT NULL, size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL, sha256 TEXT NOT NULL, first_seen TEXT NOT NULL, PRIMARY KEY (root_id, rel));
CREATE TABLE IF NOT EXISTS problems (key TEXT PRIMARY KEY, kind TEXT NOT NULL, words TEXT NOT NULL,
    what_to_do TEXT NOT NULL, root_id INTEGER, rel TEXT, can_restore INTEGER NOT NULL DEFAULT 0,
    since TEXT NOT NULL, seen TEXT NOT NULL, scope TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, started TEXT NOT NULL,
    finished TEXT, outcome TEXT, snapshot_id TEXT, detail TEXT);
"""

DEFAULTS: dict[str, Any] = {
    "folder": None, "automatic": True, "every_hours": 4, "speed": "background", "keep_all_days": 7,
    "keep_daily_days": 30, "keep_monthly_months": 12, "deleted_grace_days": 30, "full_check_days": 30,
    "remind_after_days": 3,
}
LIMITS: dict[str, tuple[int, int]] = {
    "every_hours": (1, 168), "keep_all_days": (0, 365), "keep_daily_days": (0, 3650),
    "keep_monthly_months": (0, 1200), "deleted_grace_days": (1, 3650), "full_check_days": (1, 365),
    "remind_after_days": (1, 365),
}


def journal_dir(database_path: str | Path) -> Path:
    p = Path(database_path)
    return p.with_name(p.name + ".backup")


class Journal:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "journal.db"
        self._lock = threading.RLock()
        self.conn = self._open()

    def _open(self) -> sqlite3.Connection:
        try:
            conn = self._connect()
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("journal damaged")
            return conn
        except sqlite3.DatabaseError:
            # Set the damaged journal aside (never deleted) and start again: everything in it can be rebuilt.
            for suffix in ("", "-wal", "-shm"):
                old = Path(str(self.path) + suffix)
                if old.exists():
                    old.replace(old.with_name(old.name + f".damaged-{utc_now().replace(':', '')}"))
            return self._connect()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = FULL")
        conn.executescript(SCHEMA)
        # Columns added after the first journals were made (a journal is a cache: defaults are safe).
        for table, column, decl in (("local_hash", "ctime_ns", "INTEGER NOT NULL DEFAULT 0"),
                                    ("objects", "ctime_ns", "INTEGER NOT NULL DEFAULT -1"),
                                    ("unreferenced", "last_day", "TEXT NOT NULL DEFAULT ''"),
                                    ("unreferenced", "days", "INTEGER NOT NULL DEFAULT 0")):
            if column not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
        return conn

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise

    def q(self, sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, tuple(args)).fetchall()

    # -- key/value ------------------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        rows = self.q("SELECT value FROM kv WHERE key = ?", (key,))
        return json.loads(rows[0][0]) if rows else default

    def put(self, key: str, value: Any) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                      (key, json.dumps(value)))

    def settings(self) -> dict[str, Any]:
        return {**DEFAULTS, **self.get("settings", {})}

    # -- the backup folder's files known checked -----------------------------
    def checked_objects(self, target: str) -> dict[str, tuple[int, int]]:
        """(size, ctime_ns) of each backup file read back good, as the folder showed them then."""
        return {r[0]: (r[1], r[2]) for r in self.q("SELECT sha256, size, ctime_ns FROM objects WHERE target = ?",
                                                    (target,))}

    def object_checked(self, target: str, sha: str, size: int, ctime_ns: int) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO objects (target, sha256, size, checked, ctime_ns) VALUES (?, ?, ?, ?, ?) ON "
                      "CONFLICT (target, sha256) DO UPDATE SET size = excluded.size, checked = excluded.checked, "
                      "ctime_ns = excluded.ctime_ns", (target, sha, size, utc_now(), ctime_ns))

    def forget_checked(self, target: str) -> None:
        """Every backup file of target must be read back again before it counts as checked."""
        with self.tx() as c:
            c.execute("DELETE FROM objects WHERE target = ?", (target,))

    def object_gone(self, target: str, sha: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM objects WHERE target = ? AND sha256 = ?", (target, sha))

    # -- this computer's file hashes --------------------------------------------
    def local_hashes(self) -> dict[tuple[int, str], tuple[int, int, int, str, int]]:
        """(size, mtime_ns, ino, sha256, ctime_ns) by (root_id, rel). A hit needs all of size, mtime, inode
        and ctime equal: a file rewritten in place with its size and modified time kept still has a new
        ctime (the system sets it; no program can set it back)."""
        return {(r[0], r[1]): (r[2], r[3], r[4], r[5], r[6]) for r in self.q(
            "SELECT root_id, rel, size, mtime_ns, ino, sha256, ctime_ns FROM local_hash")}

    def put_local_hashes(self, rows: list[tuple[int, str, int, int, int, str, int]]) -> None:
        if not rows:
            return
        with self.tx() as c:
            c.executemany("INSERT INTO local_hash (root_id, rel, size, mtime_ns, ino, sha256, ctime_ns) VALUES "
                          "(?, ?, ?, ?, ?, ?, ?) ON CONFLICT (root_id, rel) DO UPDATE SET size = excluded.size, "
                          "mtime_ns = excluded.mtime_ns, ino = excluded.ino, sha256 = excluded.sha256, "
                          "ctime_ns = excluded.ctime_ns", rows)

    # -- problems -------------------------------------------------------------------
    def set_problem(self, key: str, kind: str, words: str, what_to_do: str, scope: str, *,
                    root_id: int | None = None, rel: str | None = None, can_restore: bool = False) -> None:
        now = utc_now()
        with self.tx() as c:
            c.execute("INSERT INTO problems (key, kind, words, what_to_do, root_id, rel, can_restore, since, seen, scope) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT (key) DO UPDATE SET kind = excluded.kind, "
                      "words = excluded.words, what_to_do = excluded.what_to_do, can_restore = excluded.can_restore, "
                      "seen = excluded.seen, scope = excluded.scope",
                      (key, kind, words, what_to_do, root_id, rel, int(can_restore), now, now, scope))

    def clear_problems(self, scope: str, keep: set[str] | None = None) -> None:
        """Forget the problems of a scope (run, check, folder) that were not seen again."""
        keep = keep or set()
        with self.tx() as c:
            for (key,) in c.execute("SELECT key FROM problems WHERE scope = ?", (scope,)).fetchall():
                if key not in keep:
                    c.execute("DELETE FROM problems WHERE key = ?", (key,))

    def clear_problem(self, key: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM problems WHERE key = ?", (key,))

    def problems(self) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM problems ORDER BY since, key")

    # -- runs -------------------------------------------------------------------------
    def run_started(self, kind: str) -> int:
        with self.tx() as c:
            return int(c.execute("INSERT INTO runs (kind, started) VALUES (?, ?)", (kind, utc_now())).lastrowid)

    def run_finished(self, run_id: int, outcome: str, snapshot_id: str | None = None,
                     detail: dict[str, Any] | None = None) -> None:
        with self.tx() as c:
            c.execute("UPDATE runs SET finished = ?, outcome = ?, snapshot_id = ?, detail = ? WHERE id = ?",
                      (utc_now(), outcome, snapshot_id, json.dumps(detail or {}), run_id))

    def last_run(self, kind: str = "backup") -> sqlite3.Row | None:
        rows = self.q("SELECT * FROM runs WHERE kind = ? AND finished IS NOT NULL ORDER BY id DESC LIMIT 1", (kind,))
        return rows[0] if rows else None
