"""Reading today's (version 1) database without ever writing to it.

What: check the place the operator picked, copy the old database (and the
auto-import watcher's file beside it) into a private snapshot folder, open the
snapshot, and list its tables with their actions and row counts.
Why: today's database is the way back and must stay untouched. Opening it
directly, even read-only, makes SQLite create -wal and -shm files beside a
WAL database; reading its bytes into a snapshot does not, and gives the job a
copy that cannot change under it and that survives a restart (resume).
Outcome: a Snapshot with open connections, and the MigrationCheck the
preview shows. The old database's place is never stored or returned.
"""
from __future__ import annotations

import re
import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.migration import _chains, _plan
from core.migration._plan import Source

SQLITE_HEADER = b"SQLite format 3\x00"
SNAPSHOT_NAME = "old.db"
AUTOIMPORT_NAME = "autoimport.db"


def check_place(old_database: Any) -> Path:
    """The picked file as a Path. INVALID_INPUT (not absolute, not SQLite), NOT_FOUND, EXTERNAL_FAILED."""
    if not isinstance(old_database, str) or not (old_database.startswith("/")
                                                 or re.match(r"^[A-Za-z]:[\\/]", old_database)):
        raise invalid("old_database", "choose the database file (an absolute place on disk)")
    path = Path(old_database)
    if not path.is_file():
        raise not_found("database file", path.name)
    try:
        with path.open("rb") as f:
            header = f.read(len(SQLITE_HEADER))
    except OSError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the database file cannot be read",
                           {"file": path.name, "reason": exc.strerror or str(exc)}) from exc
    if header != SQLITE_HEADER:
        raise invalid("old_database", "this is not a PyPhotoOrganizer 2.x database")
    return path


def _copy(src: Path, dest: Path) -> None:
    try:
        shutil.copyfile(src, dest)        # reads src; never opens it for writing
    except OSError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the database file cannot be read",
                           {"file": src.name, "reason": exc.strerror or str(exc)}) from exc


def take_snapshot(old: Path, folder: Path) -> None:
    """Copy the old database, its unwritten -wal changes and the watcher's file into folder."""
    folder.mkdir(parents=True, exist_ok=True)
    _copy(old, folder / SNAPSHOT_NAME)
    wal = old.with_name(old.name + "-wal")
    if wal.is_file():
        _copy(wal, folder / (SNAPSHOT_NAME + "-wal"))
    watcher = old.with_name(_plan.AUTOIMPORT_FILE)
    if watcher.is_file():
        _copy(watcher, folder / AUTOIMPORT_NAME)
        if watcher.with_name(watcher.name + "-wal").is_file():
            _copy(watcher.with_name(watcher.name + "-wal"), folder / (AUTOIMPORT_NAME + "-wal"))


def _tables(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]


def columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]


@dataclass
class Snapshot:
    """The opened snapshot: today's main database and, when there is one, the watcher's file."""
    folder: Path
    main: sqlite3.Connection
    autoimport: sqlite3.Connection | None
    sources: list[Source] = field(default_factory=list)

    def conn(self, source: Source) -> sqlite3.Connection:
        return self.main if source.db == "main" else self.autoimport  # type: ignore[return-value]

    def count(self, source: Source) -> int:
        return int(self.conn(source).execute(f'SELECT COUNT(*) FROM "{source.table}"').fetchone()[0])

    def close(self) -> None:
        self.main.close()
        if self.autoimport is not None:
            self.autoimport.close()


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def open_snapshot(folder: Path) -> Snapshot:
    """Open a snapshot folder. INVALID_INPUT when it is not a version 1 database."""
    try:
        main = _connect(folder / SNAPSHOT_NAME)
        names = _tables(main)
    except sqlite3.DatabaseError as exc:
        raise invalid("old_database", "this is not a PyPhotoOrganizer 2.x database") from exc
    if "PhotoIds" in names or "StorageRoots" in names:
        main.close()
        raise invalid("old_database", "this is already a PyPhotoOrganizer 3.0 database")
    if not {"UniquePhotos", "DatabaseMetadata"} <= set(names):
        main.close()
        raise invalid("old_database", "this is not a PyPhotoOrganizer 2.x database")
    auto = _connect(folder / AUTOIMPORT_NAME) if (folder / AUTOIMPORT_NAME).is_file() else None
    snap = Snapshot(folder, main, auto)
    snap.sources = _sources(snap, names)
    return snap


def _sources(snap: Snapshot, names: list[str]) -> list[Source]:
    auto_names = set(_tables(snap.autoimport)) if snap.autoimport is not None else set()
    out: list[Source] = []
    for name in names:
        if name in _plan.IGNORED:
            continue
        if name == "ProcessedFiles" and "session_id" in columns(snap.main, name):
            out.append(Source(_plan.PROGRESS_FILES, "main", name, "rebuilt", "import progress state (D-19)"))
            continue
        if name in _plan.AUTOIMPORT_TABLES and name in auto_names:
            out.append(Source(f"{name} (today's database)", "main", name, "rebuilt",
                              "the auto-import watcher's own file is copied instead"))
            continue
        action, note = _plan.action_of(name)
        out.append(Source(name, "main", name, action, note))
    for name in _plan.AUTOIMPORT_TABLES:
        if name in auto_names:
            out.append(Source(name, "autoimport", name, "copy"))
    return out


def schema_version(snap: Snapshot) -> int | None:
    if "schema_version" not in columns(snap.main, "DatabaseMetadata"):
        return None
    row = snap.main.execute("SELECT schema_version FROM DatabaseMetadata WHERE id = 1").fetchone()
    return None if row is None or row[0] is None else int(row[0])


def check(snap: Snapshot, name: str) -> dict[str, Any]:
    """The MigrationCheck for an opened snapshot."""
    tables = [{"table": s.name, "rows": snap.count(s), "action": s.action} for s in snap.sources]
    blockers = [{"table": t["table"], "rows": t["rows"], "message": _plan.MUST_BE_EMPTY[t["table"]]}
                for t in tables if t["action"] == "must_be_empty" and t["rows"]]
    links = _chains.load_links(snap.main)
    return {"old_database_name": name, "old_schema_version": schema_version(snap), "photos": len(links),
            "revision_chains": len(_chains.chain_roots(links)[1]), "tables": tables, "blockers": blockers,
            "can_start": not blockers}


def remove_folder(folder: Path) -> None:
    """Remove a snapshot folder, and the migration folder too once it is empty."""
    shutil.rmtree(folder, ignore_errors=True)
    try:
        folder.parent.rmdir()
    except OSError:
        pass


def work_folder(v2_database: Path, token: str) -> Path:
    """Where a migration keeps its snapshot and notes: beside the PyPhotoOrganizer 3.0 database, never beside the old one."""
    return v2_database.with_name(f".{v2_database.name}.migration") / token
