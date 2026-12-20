"""The safety copy taken before a schema upgrade, and before a new version of the app first opens the database.

What: before open_database runs any upgrade step, the whole database is copied with SQLite's
online backup API to <folder>/<name>.before-schema-<new version>-<UTC time>.db (written under a
temporary name, synced to disk, checked with PRAGMA integrity_check, then renamed). The newest
KEEP copies stay; older ones are deleted only after the new copy passed its check.
Why: the operator lost a whole photo database twice to another product. Each upgrade is one
transaction, but a copy from just before it is what makes an upgrade safe to undo by hand.
Outcome: make() returns the checked copy's path, or raises CopyFailed with a plain reason; the
caller then opens nothing and upgrades nothing. Progress goes to the engine log (standard
error) as "progress: ..." lines, which the desktop app reads as "still starting".

The copy for a new version (CC-091, before_new_version) is <name>.before-version-<build>-<UTC time>.db: the
layout number can stay the same while what the app does to the rows changes. A build is told by a fingerprint of
the engine's own source files (build_id), which the frozen engine ships as files too; the build that opened the
database last is kept in the database file's application_id, a number in its header that no version reads or
minds, so there is no schema change and an older version opens the database as before. It is made once per
build, the newest KEEP_VERSIONS stay, and a copy that cannot be made never stops the app: it is said, and tried
again at the next start.
"""
from __future__ import annotations

import functools
import hashlib
import os
import re
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

KEEP = 3
"""How many safety copies of one database are kept."""
KEEP_VERSIONS = 2
"""How many copies made for a new version of the app are kept, beside the KEEP of layout updates."""
LEAVE_FREE = 500_000_000
"""Bytes a copy for a new version leaves free on the disk: the app goes on working there afterwards."""
PAGES_PER_STEP = 4096
"""Pages the backup copies between progress reports (16 MB at the default 4 KB page)."""
REPORT_EVERY_S = 2.0
"""At most one progress line this often; the desktop app's start-up wait restarts on each."""
PARTIAL = ".partial"


class CopyFailed(Exception):
    """The safety copy could not be made or did not pass its check; the reason is plain words."""


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


@functools.lru_cache(maxsize=1)
def build_id() -> int:
    """This build of the engine as a number from 1 to 2**31 - 1: the same source files give the same number."""
    top = Path(__file__).resolve().parents[2]
    digest = hashlib.sha256()
    for package in ("core", "api"):
        for p in sorted(p for p in (top / package).rglob("*") if p.suffix in (".py", ".sql")):
            digest.update(p.relative_to(top).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return int.from_bytes(digest.digest()[:4], "big") & 0x7FFFFFFF or 1


def _pattern(db_path: Path, kind: str = "schema") -> re.Pattern[str]:
    number = r"(\d+)" if kind == "schema" else r"([0-9a-f]{8})"
    return re.compile(re.escape(db_path.stem) + rf"\.before-{kind}-{number}-(\d{{8}}T\d{{6}}Z)\.db$")


def copies(db_path: Path, kind: str = "schema") -> list[Path]:
    """This database's safety copies of one kind ("schema" or "version"), oldest first."""
    pattern = _pattern(db_path, kind)
    found = []
    for p in db_path.parent.iterdir():
        m = pattern.match(p.name)
        if m:
            found.append((m.group(2), int(m.group(1), 16 if kind == "version" else 10), p))
    return [p for _, _, p in sorted(found)]


def _remove_partials(db_path: Path) -> None:
    """Leftovers of a copy that was interrupted (the process killed): never a finished copy."""
    patterns = [_pattern(db_path), _pattern(db_path, "version")]
    for p in db_path.parent.iterdir():
        base, sep, rest = p.name.partition(PARTIAL)
        if sep and rest in ("", "-journal") and any(pattern.match(base) for pattern in patterns):
            p.unlink(missing_ok=True)


def _fsync(path: Path, directory: bool = False) -> None:
    if directory and os.name == "nt":
        return                                             # Windows cannot open a folder to sync it
    fd = os.open(path, os.O_RDONLY | (getattr(os, "O_DIRECTORY", 0) if directory else 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _mb(n: float) -> str:
    return f"{n / 1_000_000:,.0f} MB"


class _Progress:
    """Writes a progress line at most every REPORT_EVERY_S seconds."""

    def __init__(self, what: str):
        self.what = what
        self.last = time.monotonic()

    def __call__(self, detail: str) -> None:
        now = time.monotonic()
        if now - self.last >= REPORT_EVERY_S:
            self.last = now
            _say(f"progress: {self.what}: {detail}")


def _check(copy: Path, expected_version: int) -> None:
    """The copy opens, has the version it was copied at and passes PRAGMA integrity_check."""
    con = sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)
    try:
        report = _Progress("checking the safety copy")
        con.set_progress_handler(lambda: report("still checking") or 0, 100_000)
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if version != expected_version:
            raise CopyFailed(f"the copy has schema {version}, not {expected_version}")
        result = [r[0] for r in con.execute("PRAGMA integrity_check")]
        if result != ["ok"]:
            raise CopyFailed("the copy did not pass its check: " + "; ".join(result[:3]))
    except sqlite3.Error as exc:
        raise CopyFailed(f"the copy could not be read back: {exc}") from exc
    finally:
        con.close()


def _prune(db_path: Path, kind: str) -> None:
    for old in copies(db_path, kind)[:-(KEEP if kind == "schema" else KEEP_VERSIONS)]:
        try:
            old.unlink()
            _say(f"deleted an older safety copy: {old}")
        except OSError as exc:
            _say(f"could not delete an older safety copy {old}: {exc}")


def before_new_version(source: sqlite3.Connection, db_path: Path) -> Path | None:
    """The first time this build of the app opens the database: a checked copy of it as it is, before anything
    else is done. None when this build opened it before. Raises CopyFailed as make does; the caller opens the
    database all the same (nothing is upgraded here) and says so. The build is noted only after the copy."""
    if source.execute("PRAGMA application_id").fetchone()[0] == build_id():
        return None
    schema = int(source.execute("PRAGMA user_version").fetchone()[0])
    copy = make(source, db_path, schema, schema, build=build_id())
    note_build(source)
    return copy


def note_build(conn: sqlite3.Connection) -> None:
    """This build has opened the database."""
    try:
        conn.execute(f"PRAGMA application_id = {build_id()}")
    except sqlite3.Error as exc:
        _say(f"could not note which build opened the database: {exc}")     # the next start makes the copy again


def make(source: sqlite3.Connection, db_path: Path, from_version: int, to_version: int, build: int | None = None) -> Path:
    """Copy the open database to a checked safety copy beside it and return the copy's path. build: the copy is
    for a new version of the app, not for a layout update.

    Raises CopyFailed (with the reason in plain words) when the copy cannot be made or checked;
    nothing is left behind but the earlier copies.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    kind, number = ("schema", str(to_version)) if build is None else ("version", f"{build:08x}")
    why = f"the schema {to_version} update" if build is None else "this new version of the app works on the library"
    final = db_path.parent / f"{db_path.stem}.before-{kind}-{number}-{stamp}.db"
    partial = final.with_name(final.name + PARTIAL)
    started = time.monotonic()
    try:
        _remove_partials(db_path)
        size = sum(p.stat().st_size for p in (db_path, Path(f"{db_path}-wal")) if p.exists())
        free = shutil.disk_usage(db_path.parent).free
        need = size if build is None else size + LEAVE_FREE
        if free < need:
            raise CopyFailed(f"not enough free disk space: the copy needs about {_mb(need)}, {_mb(free)} is free")
        _say(f"making a safety copy before {why} ({_mb(size)}): {final}")
        report = _Progress(f"safety copy before {why}")
        target = sqlite3.connect(partial)
        # One read transaction on the source for the whole copy: SQLite's backup starts again from the first
        # page whenever the source changes between two steps, so a database that anything wrote to while it
        # was copied (another connection, another program) went round at the first few percent for ever.
        # Inside one read transaction every step reads the same state of the database (WAL keeps it), and
        # the copy is of that moment.
        own = not source.in_transaction
        if own:
            source.execute("BEGIN")
            source.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()     # the read starts here
        try:
            source.backup(target, pages=PAGES_PER_STEP, progress=lambda _s, remaining, total: report(
                f"{100 * (total - remaining) // max(total, 1)}% ({total - remaining} of {total} pages)"))
            target.execute("PRAGMA journal_mode = DELETE")   # one self-contained file, no -wal beside it
        finally:
            target.close()
            if own and source.in_transaction:
                source.execute("COMMIT")
        _fsync(partial)
        _check(partial, from_version)
        os.replace(partial, final)
        _fsync(final.parent, directory=True)
    except (OSError, sqlite3.Error, CopyFailed) as exc:
        for leftover in (partial, Path(f"{partial}-journal")):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass                                       # the next start removes it (_remove_partials)
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        _say(f"the safety copy failed: {reason}")
        raise CopyFailed(reason) from exc
    _say(f"safety copy made and checked in {time.monotonic() - started:.1f} s: {final}")
    _prune(db_path, kind)
    return final
