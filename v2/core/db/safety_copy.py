"""The safety copy taken before a schema upgrade.

What: before open_database runs any upgrade step, the whole database is copied with SQLite's
online backup API to <folder>/<name>.before-schema-<new version>-<UTC time>.db (written under a
temporary name, synced to disk, checked with PRAGMA integrity_check, then renamed). The newest
KEEP copies stay; older ones are deleted only after the new copy passed its check.
Why: the operator lost a whole photo database twice to another product. Each upgrade is one
transaction, but a copy from just before it is what makes an upgrade safe to undo by hand.
Outcome: make() returns the checked copy's path, or raises CopyFailed with a plain reason; the
caller then opens nothing and upgrades nothing. Progress goes to the engine log (standard
error) as "progress: ..." lines, which the desktop app reads as "still starting".
"""
from __future__ import annotations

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
PAGES_PER_STEP = 4096
"""Pages the backup copies between progress reports (16 MB at the default 4 KB page)."""
REPORT_EVERY_S = 2.0
"""At most one progress line this often; the desktop app's start-up wait restarts on each."""
PARTIAL = ".partial"


class CopyFailed(Exception):
    """The safety copy could not be made or did not pass its check; the reason is plain words."""


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def _pattern(db_path: Path) -> re.Pattern[str]:
    return re.compile(re.escape(db_path.stem) + r"\.before-schema-(\d+)-(\d{8}T\d{6}Z)\.db$")


def copies(db_path: Path) -> list[Path]:
    """This database's safety copies, oldest first."""
    pattern = _pattern(db_path)
    found = []
    for p in db_path.parent.iterdir():
        m = pattern.match(p.name)
        if m:
            found.append((m.group(2), int(m.group(1)), p))
    return [p for _, _, p in sorted(found)]


def _remove_partials(db_path: Path) -> None:
    """Leftovers of a copy that was interrupted (the process killed): never a finished copy."""
    pattern = _pattern(db_path)
    for p in db_path.parent.iterdir():
        base, sep, rest = p.name.partition(PARTIAL)
        if sep and rest in ("", "-journal") and pattern.match(base):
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


def _prune(db_path: Path) -> None:
    for old in copies(db_path)[:-KEEP]:
        try:
            old.unlink()
            _say(f"deleted an older safety copy: {old}")
        except OSError as exc:
            _say(f"could not delete an older safety copy {old}: {exc}")


def make(source: sqlite3.Connection, db_path: Path, from_version: int, to_version: int) -> Path:
    """Copy the open database to a checked safety copy beside it and return the copy's path.

    Raises CopyFailed (with the reason in plain words) when the copy cannot be made or checked;
    nothing is left behind but the earlier copies.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    final = db_path.parent / f"{db_path.stem}.before-schema-{to_version}-{stamp}.db"
    partial = final.with_name(final.name + PARTIAL)
    started = time.monotonic()
    try:
        _remove_partials(db_path)
        size = sum(p.stat().st_size for p in (db_path, Path(f"{db_path}-wal")) if p.exists())
        free = shutil.disk_usage(db_path.parent).free
        if free < size:
            raise CopyFailed(f"not enough free disk space: the copy needs about {_mb(size)}, {_mb(free)} is free")
        _say(f"making a safety copy before the schema {from_version} to {to_version} update ({_mb(size)}): {final}")
        report = _Progress(f"safety copy before the schema {to_version} update")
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
    _prune(db_path)
    return final
