"""Connections, transactions and batched writes for the version 2 database.

Rules (Spec 3, Database: SQLite only; Stack decisions SD-02, SD-10):
- WAL journal, always. Readers never wait for the writer.
- Every connection waits up to BUSY_WAIT_MS when the database is busy, then
  retries the whole transaction a few times; if it is still busy the caller
  gets ServiceError(BUSY).
- Long work commits in batches of about BATCH_SIZE photos.
- Foreign keys are on.
- Standard SQL only: no triggers, no stored procedures. Logic lives in services.
- The database must never be opened over a network share; open_database
  refuses a path that is plainly on one.
"""
from __future__ import annotations

import os
import random
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any, TypeVar

from core.contracts.errors import ErrorCode, ServiceError

SCHEMA_VERSION = 12
"""Version of schema.sql. Stored in DatabaseMetadata.schema_version and PRAGMA user_version.
open_database brings an older version 2 database up to date (_UPGRADES).

Before the first step, open_database makes a checked safety copy beside the database (safety_copy.py).
Upgrade notes, one step each, every step one transaction that leaves the database as it was if it fails:
- 1 to 2 (CC-006): Sidecars.content may be NULL (the table rebuilt, rows kept).
- 2 to 3 (CC-020): saved filters become smart albums (upgrade_v3.py).
- 3 to 4 (CC-045): indexes for large archives, no data change (upgrade_v4.py): MetadataEvidence(staging_id),
  EventClues(staging_id), PhotoGPS(photo_id, status), ImportStaging's folder (source_path with forward slashes)
  and UniquePhotos(root_id, relative_path).
- 4 to 5 (CC-030): the library's backup identity, DatabaseMetadata library_id, library_generation and
  backup_lineage (_upgrade_4_to_5).
- 5 to 6 (CC-058): sidecars absorbed, never kept in the archive (Sidecars.dropped, kind iphone_render),
  PhotoIssues 'iphone_edits' and the IPhoneEdits table (upgrade_v6.py).
- 6 to 7 (CC-062): Albums.cover_photo_id.
- 7 to 8 (CC-067): a folder-tree album's own folders, AlbumFolderPlaces and AlbumFolders, and the
  AlbumHistory action 'folders' (upgrade_v8.py).
- 8 to 9 (CC-075): LivePhotos, a Live Photo's still and its motion clip (upgrade_v9.py).
- 9 to 10 (CC-077): WatchedFolders, the folders chosen under Utilities › Watched folders (upgrade_v10.py). No
  row is added: sources imported before stay Import sources and are not watched.
- 10 to 11 (CC-093): SimilarGroups.made_with (the settings a group was made with) and SimilarCorrections, the
  owner's corrections to similar groups kept for 4.0 learning (upgrade_v11.py). Old groups keep made_with NULL.
- 11 to 12 (CC-101): PhotoIssues may be 'small_picture', a small picture the import kept for the owner to keep
  or delete (upgrade_v12.py, the table rebuilt, rows kept).
After the steps, every open: a PhotoIssues kind schema.sql lists that the database's table lacks (CC-103:
'damaged_file') is let in by rebuilding that one table, rows kept (issue_kinds.py); no version change."""
OPERATOR_NAME = "Me"
"""People row 1, written by create_database; the operator can rename it (settings.update_person)."""

BATCH_SIZE = 100
BUSY_WAIT_MS = 5000
BUSY_RETRIES = 3

T = TypeVar("T")


def utc_now() -> str:
    """Current time as ISO 8601 UTC with seconds, the format every timestamp column uses."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _schema_sql() -> str:
    return resources.files("core.db").joinpath("schema.sql").read_text(encoding="utf-8")


def _looks_like_network_share(path: Path) -> bool:
    s = str(path)
    return s.startswith("\\\\") or s.startswith("//")


def _casefold(value: Any) -> Any:
    """SQL casefold(x): text folded for comparing without case in every language ("Åsa" and "åsa", "École" and
    "école"); SQLite's own lower() and NOCASE fold A to Z only (CC-083). Anything else comes back as it is."""
    return value.casefold() if isinstance(value, str) else value


def _collate_casefold(a: str, b: str) -> int:
    x, y = a.casefold(), b.casefold()
    return (x > y) - (x < y)


def _configure(conn: sqlite3.Connection) -> None:
    conn.row_factory = sqlite3.Row
    conn.create_function("casefold", 1, _casefold, deterministic=True)
    conn.create_collation("CASEFOLD", _collate_casefold)
    conn.execute(f"PRAGMA busy_timeout = {BUSY_WAIT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
    if str(mode).lower() not in ("wal", "memory"):
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the database could not switch to WAL mode",
                           {"journal_mode": mode})


def _is_busy(exc: sqlite3.OperationalError) -> bool:
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


class Database:
    """One version 2 database file. Safe to share between threads.

    Each thread gets its own connection (SQLite connections belong to the
    thread that made them). Writes are serialised by SQLite itself; the
    wait-and-retry turns a lasting lock into ServiceError(BUSY).
    """

    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path)
        self.version_copy_problem: str | None = None      # why no safety copy for a new version could be made
        self._local = threading.local()

    # -- connections -------------------------------------------------------
    def connection(self) -> sqlite3.Connection:
        """This thread's connection, opened and configured on first use."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=True)
            _configure(conn)
            self._local.conn = conn
        return conn

    def close(self) -> None:
        """Close this thread's connection, if any."""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    # -- reads -------------------------------------------------------------
    def query(self, sql: str, params: Iterable[Any] | dict[str, Any] = ()) -> list[sqlite3.Row]:
        """Run a read and return every row. Callers page with LIMIT; nothing unbounded."""
        return self._retry(lambda: self.connection().execute(sql, params).fetchall())

    def query_one(self, sql: str, params: Iterable[Any] | dict[str, Any] = ()) -> sqlite3.Row | None:
        return self._retry(lambda: self.connection().execute(sql, params).fetchone())

    # -- writes ------------------------------------------------------------
    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """A write transaction (BEGIN IMMEDIATE ... COMMIT), rolled back on any error.

        Nested use joins the outer transaction, so a service can call the audit
        route inside its own change and both commit together.
        """
        conn = self.connection()
        depth = getattr(self._local, "depth", 0)
        if depth:
            self._local.depth = depth + 1
            try:
                yield conn
            finally:
                self._local.depth -= 1
            return
        self._retry(lambda: conn.execute("BEGIN IMMEDIATE"))
        self._local.depth = 1
        try:
            yield conn
        except BaseException:
            self._local.depth = 0
            conn.execute("ROLLBACK")
            raise
        else:
            self._local.depth = 0
            self._retry(lambda: conn.execute("COMMIT"))

    def write(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Run fn inside one transaction, retrying the whole transaction while busy."""
        def attempt() -> T:
            with self.transaction() as conn:
                return fn(conn)
        return self._retry(attempt)

    def try_write(self, fn: Callable[[sqlite3.Connection], None]) -> bool:
        """Run fn in one transaction only if no other writer holds the database now; False when one does.

        For optional writes made while reading (a count kept for next time), so a read never waits
        behind a long job. Inside an outer transaction it simply joins it.
        """
        conn = self.connection()
        if getattr(self._local, "depth", 0):
            fn(conn)
            return True
        conn.execute("PRAGMA busy_timeout = 0")
        try:
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if _is_busy(exc):
                    return False
                raise
        finally:
            conn.execute(f"PRAGMA busy_timeout = {BUSY_WAIT_MS}")
        self._local.depth = 1
        try:
            fn(conn)
        except BaseException:
            self._local.depth = 0
            conn.execute("ROLLBACK")
            raise
        self._local.depth = 0
        self._retry(lambda: conn.execute("COMMIT"))
        return True

    def write_batches(self, items: Iterable[T], fn: Callable[[sqlite3.Connection, list[T]], None],
                      size: int = BATCH_SIZE) -> int:
        """Write items in transactions of `size` (default about 100). Returns how many were written."""
        batch: list[T] = []
        written = 0
        for item in items:
            batch.append(item)
            if len(batch) >= size:
                current = batch
                self.write(lambda c: fn(c, current))
                written += len(batch)
                batch = []
        if batch:
            current = batch
            self.write(lambda c: fn(c, current))
            written += len(batch)
        return written

    # -- busy handling -----------------------------------------------------
    def _retry(self, fn: Callable[[], T]) -> T:
        for attempt in range(BUSY_RETRIES + 1):
            try:
                return fn()
            except sqlite3.OperationalError as exc:
                if not _is_busy(exc) or getattr(self._local, "depth", 0) > 1:
                    raise
                if attempt == BUSY_RETRIES:
                    raise ServiceError(ErrorCode.BUSY, "the database stayed busy; try again",
                                       {"retries": BUSY_RETRIES}) from exc
                time.sleep(0.05 * (2 ** attempt) + random.random() * 0.05)
        raise AssertionError("unreachable")


def create_database(path: str | os.PathLike[str], *, database_name: str = "Photo archive") -> Database:
    """Create a new, empty version 2 database from the frozen schema.

    Refuses a file that already exists (INVALID_INPUT) and a network share
    (INVALID_INPUT). Writes the single DatabaseMetadata row with every
    setting at its default, and People row 1, the operator (CC-004).
    """
    p = Path(path)
    if _looks_like_network_share(p):
        raise ServiceError(ErrorCode.INVALID_INPUT, "the database cannot live on a network share",
                           {"field": "path"})
    if p.exists():
        raise ServiceError(ErrorCode.INVALID_INPUT, "a file already exists at that place", {"field": "path"})
    db = Database(p)
    conn = db.connection()
    conn.executescript(_schema_sql())
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    from core.db import safety_copy
    safety_copy.note_build(conn)                           # made by this build: nothing to copy at its first start
    now = utc_now()
    def first_rows(c: sqlite3.Connection) -> None:
        c.execute("INSERT INTO DatabaseMetadata (id, database_name, created_date, last_used_date, schema_version) "
                  "VALUES (1, ?, ?, ?, ?)", (database_name, now, now, SCHEMA_VERSION))
        c.execute("INSERT INTO People (person_id, name, is_operator, created_timestamp) VALUES (1, ?, 1, ?)",
                  (OPERATOR_NAME, now))
    db.write(first_rows)
    return db


def open_database(path: str | os.PathLike[str], *, copy_for_new_version: bool = False) -> Database:
    """Open an existing version 2 database.

    Refuses a network share, a missing file (NOT_FOUND) and a database made by
    today's app or by another schema version (PRECONDITION_FAILED: run the
    migration tool). An earlier version 2 schema is upgraded in place first, after a checked safety copy
    (safety_copy.py); when that copy cannot be made the database is left as it is (EXTERNAL_FAILED).
    copy_for_new_version (the app opening its library): the first time this build of the app opens the database
    a safety copy is made too, whatever the schema. When it cannot be made the database opens all the same and
    version_copy_problem says why (CC-091).
    """
    p = Path(path)
    if _looks_like_network_share(p):
        raise ServiceError(ErrorCode.INVALID_INPUT, "the database cannot be opened over a network share",
                           {"field": "path"})
    if not p.exists():
        raise ServiceError(ErrorCode.NOT_FOUND, "no database at that place", {"kind": "database"})
    found = _version_read_only(p)
    if found is None or found in _UPGRADES:     # unreadable without writing (a WAL file in a read-only folder)
        _writable(p)          # before anything opens it for writing (WAL makes files beside it)
    db = Database(p)
    version = db.query_one("PRAGMA user_version")[0]
    before_upgrade = version in _UPGRADES
    if before_upgrade:
        _safety_copy(db, version)
    elif copy_for_new_version and version == SCHEMA_VERSION:
        _version_copy(db)
    while version in _UPGRADES:
        _UPGRADES[version](db.connection())
        before, version = version, db.query_one("PRAGMA user_version")[0]
        if version == before:
            break                        # not a version 2 database after all: refused below
    if version != SCHEMA_VERSION:
        db.close()
        raise ServiceError(ErrorCode.PRECONDITION_FAILED,
                           "this database is not a version 2 database; run the migration tool first",
                           {"found_version": version, "expected_version": SCHEMA_VERSION})
    from core.db import issue_kinds
    try:                                                 # new Needs review kinds, no new version (CC-103)
        issue_kinds.widen(db.connection(), _schema_sql())
    except sqlite3.OperationalError:                     # a read-only copy: opened as it is; nothing adds the kind
        pass
    if copy_for_new_version and before_upgrade:
        from core.db import safety_copy
        safety_copy.note_build(db.connection())            # the copy made before the upgrade is this build's
    return db


# -- upgrades of earlier version 2 databases ------------------------------------------------

SAFETY_COPY_FAILED = ("Your library needs a small update, but a safety copy could not be made first ({reason}). "
                      "Free some space and start again.")


READ_ONLY = ("Your library's database cannot be changed, so it cannot be opened ({what} is read-only). "
             "Make it writable (or copy it to a folder you can write to) and start again. Nothing was changed.")


def _version_read_only(path: Path) -> int | None:
    """The schema version, read without writing anything (None when it cannot be read this way)."""
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return int(con.execute("PRAGMA user_version").fetchone()[0])
        finally:
            con.close()
    except (sqlite3.Error, ValueError):
        return None


def _writable(path: Path) -> None:
    """An upgrade must write the database and its folder (the safety copy and SQLite's own files go beside
    it). A read-only file or folder is refused at once, in plain words, before any copy is made: before, the
    copy was made and the upgrade then failed on its first write."""
    for what, place in (("the file", path), ("its folder", path.parent)):
        if not os.access(place, os.W_OK):
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, READ_ONLY.format(what=what),
                               {"expected_version": SCHEMA_VERSION, "path": str(place)})


def _safety_copy(db: Database, version: int) -> None:
    """Before any upgrade step: a checked copy of the database beside it (safety_copy.py). When it cannot
    be made, nothing is upgraded and the database is not opened (EXTERNAL_FAILED, plain words for the screens).
    Every step in _UPGRADES gets this protection; a new step needs nothing more."""
    from core.db import safety_copy
    try:
        safety_copy.make(db.connection(), db.path, version, SCHEMA_VERSION)
    except safety_copy.CopyFailed as exc:
        db.close()
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, SAFETY_COPY_FAILED.format(reason=exc),
                           {"found_version": version, "expected_version": SCHEMA_VERSION}) from exc


def _version_copy(db: Database) -> None:
    """The safety copy for a new version of the app (safety_copy.before_new_version); never stops the opening."""
    from core.db import safety_copy
    try:
        safety_copy.before_new_version(db.connection(), db.path)
    except (safety_copy.CopyFailed, sqlite3.Error, OSError) as exc:
        db.version_copy_problem = str(exc)


def _schema_part(table: str) -> tuple[str, list[str]]:
    """A table's CREATE TABLE statement and its CREATE INDEX statements, as schema.sql has them."""
    sql = _schema_sql()
    start = sql.index(f"CREATE TABLE {table} (")
    create = sql[start:sql.index("\n);", start) + 3]
    indexes = [line for line in sql.splitlines() if line.startswith("CREATE INDEX") and f" ON {table}(" in line]
    return create, indexes


def _rebuild_table(conn: sqlite3.Connection, table: str, to_version: int) -> None:
    """Rebuild a table to its schema.sql form, keeping every row (SQLite's documented way to change
    a column's NOT NULL), and set the schema version, in one transaction."""
    create, indexes = _schema_part(table)
    old = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    cols = ", ".join(old)
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(create.replace(f"CREATE TABLE {table} (", f"CREATE TABLE {table}_new (", 1))
            conn.execute(f"INSERT INTO {table}_new ({cols}) SELECT {cols} FROM {table}")
            conn.execute(f"DROP TABLE {table}")
            conn.execute(f"ALTER TABLE {table}_new RENAME TO {table}")
            for index in indexes:
                conn.execute(index)
            if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ServiceError(ErrorCode.PRECONDITION_FAILED, "the database upgrade found broken links")
            conn.execute(f"PRAGMA user_version = {to_version}")
            conn.execute("UPDATE DatabaseMetadata SET schema_version = ? WHERE id = 1", (to_version,))
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _upgrade_1_to_2(conn: sqlite3.Connection) -> None:
    """CC-006: Sidecars.content may be NULL; a large sidecar is a file at root_id + relative_path.
    Existing rows keep their bytes in content."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'Sidecars'").fetchone() is None:
        return
    _rebuild_table(conn, "Sidecars", 2)


def _upgrade_2_to_3(conn: sqlite3.Connection) -> None:
    """CC-020: smart albums own their rules; the operator's saved filters become smart albums."""
    from core.db.upgrade_v3 import upgrade
    upgrade(conn, _schema_sql())


def _upgrade_3_to_4(conn: sqlite3.Connection) -> None:
    """CC-045: indexes for large archives."""
    from core.db.upgrade_v4 import upgrade
    upgrade(conn, _schema_sql())


def _upgrade_4_to_5(conn: sqlite3.Connection) -> None:
    """CC-030: the library's backup identity (library_id, library_generation, backup_lineage). One
    transaction: interrupted at any ALTER, the database stays at schema 4 and is upgraded whole next time."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        have = {r[1] for r in conn.execute("PRAGMA table_info(DatabaseMetadata)")}
        for col, decl in (("library_id", "TEXT"), ("library_generation", "INTEGER NOT NULL DEFAULT 0"),
                          ("backup_lineage", "TEXT NOT NULL DEFAULT '[]'")):
            if have and col not in have:
                conn.execute(f"ALTER TABLE DatabaseMetadata ADD COLUMN {col} {decl}")
        conn.execute("PRAGMA user_version = 5")
        if have:
            conn.execute("UPDATE DatabaseMetadata SET schema_version = 5 WHERE id = 1")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _upgrade_5_to_6(conn: sqlite3.Connection) -> None:
    """CC-058: sidecars are absorbed, never kept in the archive; edits made on an iPhone."""
    from core.db.upgrade_v6 import upgrade
    upgrade(conn, _schema_sql())


def _upgrade_6_to_7(conn: sqlite3.Connection) -> None:
    """CC-062: an album's chosen cover (Albums.cover_photo_id). One transaction: interrupted, the database
    stays at schema 6 and is upgraded whole next time."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        have = {r[1] for r in conn.execute("PRAGMA table_info(Albums)")}
        if have and "cover_photo_id" not in have:
            conn.execute("ALTER TABLE Albums ADD COLUMN cover_photo_id INTEGER REFERENCES PhotoIds(photo_id)")
        conn.execute("PRAGMA user_version = 7")
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'DatabaseMetadata'").fetchone():
            conn.execute("UPDATE DatabaseMetadata SET schema_version = 7 WHERE id = 1")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _upgrade_7_to_8(conn: sqlite3.Connection) -> None:
    """CC-067: a folder-tree album's own folders (moves inside the album, empty folders made by hand)."""
    from core.db.upgrade_v8 import upgrade
    upgrade(conn, _schema_sql())


def _upgrade_8_to_9(conn: sqlite3.Connection) -> None:
    """CC-075: Live Photos (a still and its motion clip as one item); the pairing runs at engine start."""
    from core.db.upgrade_v9 import upgrade
    upgrade(conn, _schema_sql())


def _upgrade_9_to_10(conn: sqlite3.Connection) -> None:
    """CC-077: watched folders are chosen one by one, with their own settings (WatchedFolders)."""
    from core.db.upgrade_v10 import upgrade
    upgrade(conn, _schema_sql())


def _upgrade_10_to_11(conn: sqlite3.Connection) -> None:
    """CC-093: SimilarGroups.made_with and the SimilarCorrections log."""
    from core.db.upgrade_v11 import upgrade
    upgrade(conn, _schema_sql())


def _upgrade_11_to_12(conn: sqlite3.Connection) -> None:
    """CC-101: PhotoIssues 'small_picture'."""
    from core.db.upgrade_v12 import upgrade
    upgrade(conn, _schema_sql())


_UPGRADES: dict[int, Callable[[sqlite3.Connection], None]] = {1: _upgrade_1_to_2, 2: _upgrade_2_to_3,
                                                              3: _upgrade_3_to_4, 4: _upgrade_4_to_5,
                                                              5: _upgrade_5_to_6, 6: _upgrade_6_to_7,
                                                              7: _upgrade_7_to_8, 8: _upgrade_8_to_9,
                                                              9: _upgrade_9_to_10, 10: _upgrade_10_to_11,
                                                              11: _upgrade_11_to_12}
