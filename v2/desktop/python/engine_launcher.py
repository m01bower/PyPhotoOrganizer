"""Start the engine for the desktop wrapper: python engine_launcher.py [--create-db] -- <python -m api arguments>.

What: run from v2/ (the working folder). With --create-db, makes the database named by the
engine's --db argument with core.db.create_database when no file is there yet; then runs
`python -m api` in this process with the remaining arguments. A thread watches standard
input, which the wrapper holds open: when it closes (the wrapper quit or was killed), the
engine is asked to stop the same way Ctrl+C would.
Why: the wrapper must never leave an engine running behind it, and the first database is
created without changing the web layer (C18, bare wrapper).
Stopping: the engine is stopped with SIGINT (Ctrl+C), never SIGTERM: uvicorn re-raises the
signal after its clean shutdown, and SIGTERM's default action would end the process before
runtime.stop_engine() runs.
One engine per library: with --create-db the library's lock (api/library_lock.py) is taken
before the database is made; a refusal exits with the engine's EXIT_ALREADY_OPEN code.
Frozen: v2/packaging freezes this file into the pyphoto-engine program, run the same way
without python and the script name.
Leaving: once the engine has stopped (its database closed, ExifTool stopped), the process ends with
os._exit and the engine's code. The parent-watch thread may still sit in a read of standard input,
holding that stream's lock; a normal interpreter shutdown then aborts (SIGABRT, "could not acquire
lock for <stdin>") instead of exiting, which turned the restart a database move asks for (exit 75,
CC-059) into "The engine stopped unexpectedly".
Checking a database the operator found: `--check-db FILE` opens FILE read only and prints one JSON line,
{"ok": true, "user_version": n} or {"ok": false, "problem": "<plain words>"}; nothing is written. The
desktop's "Find it..." (src/startup.js) uses it before pointing the app at a file.
Never a new database by mistake: when a pending move cannot name the database it was asked for (both
ends missing), the launcher stops with plain words instead of making or opening anything.
Outcome: the same single ready line as `python -m api`; the engine stops when the wrapper goes.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import sqlite3
import sys
import threading
import traceback
from pathlib import Path


def _db_argument(argv: list[str]) -> Path | None:
    for i, a in enumerate(argv):
        if a == "--db" and i + 1 < len(argv):
            return Path(argv[i + 1])
        if a.startswith("--db="):
            return Path(a[len("--db="):])
    return None


def _create_if_missing(db_path: Path) -> None:
    if db_path.exists():
        return
    from core.db import create_database  # the one documented way to make a new database

    create_database(db_path).close()
    print(f"created a new database at {db_path}", file=sys.stderr, flush=True)


KNOWN_TABLE = "DatabaseMetadata"
SQLITE_HEADER = b"SQLite format 3\x00"


def check_database(path: Path) -> dict[str, object]:
    """Is this file a PyPhotoOrganizer database? Opened read only; nothing is written."""
    if not path.is_file():
        return {"ok": False, "problem": "There is no file there."}
    try:
        with open(path, "rb") as f:
            head = f.read(len(SQLITE_HEADER))
    except OSError as exc:
        return {"ok": False, "problem": f"The file can't be read ({exc.strerror or exc})."}
    if head != SQLITE_HEADER:
        return {"ok": False, "problem": "This file is not a PyPhotoOrganizer database."}
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            version = con.execute("PRAGMA user_version").fetchone()[0]
            known = con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                                (KNOWN_TABLE,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error as exc:
        return {"ok": False, "problem": f"The file can't be opened as a database ({exc})."}
    if not known or version < 1:
        return {"ok": False, "problem": "This file is a database, but not a PyPhotoOrganizer one."}
    try:
        from core.db.connection import SCHEMA_VERSION
    except ImportError:  # pragma: no cover - the engine always has it
        SCHEMA_VERSION = version
    if version > SCHEMA_VERSION:
        return {"ok": False, "problem": "This library was made by a newer PyPhotoOrganizer. Update the app first."}
    return {"ok": True, "user_version": version}


def _stop_when_parent_goes() -> None:
    def watch() -> None:
        try:
            while sys.stdin.buffer.read(4096):
                pass
        except (OSError, ValueError):
            pass
        os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "--check-db":
        if not getattr(sys, "frozen", False):
            sys.path.insert(0, os.getcwd())
        print(json.dumps(check_database(Path(argv[1]))), flush=True)
        return 0
    create = "--create-db" in argv
    watch = "--watch-stdin" in argv
    if "--" in argv:
        engine_args = argv[argv.index("--") + 1:]
    else:
        engine_args = [a for a in argv if a not in ("--create-db", "--watch-stdin")]
    if not getattr(sys, "frozen", False):
        # From source: the engine packages are in the working folder (v2/). The frozen engine
        # (v2/packaging) carries its own and must not pick up stray modules from the cwd.
        sys.path.insert(0, os.getcwd())
    db_path = _db_argument(engine_args)
    if db_path is not None:
        # A database move the operator chose (CC-059) is finished before anything makes or opens it:
        # with --create-db, a new empty database must never be made where the moved one is going.
        from core.storage import _dbplace

        try:
            opened = _dbplace.finish_move(db_path)
        except _dbplace.MoveFailed as e:
            print(str(e), file=sys.stderr, flush=True)
            return 1
        if opened != db_path and not db_path.exists():
            # A move whose two ends are both missing: nothing is made, here or anywhere else.
            print(f"The library's database is not at {db_path}, and the file it was being moved from "
                  f"({opened}) is not there either. Nothing was made.", file=sys.stderr, flush=True)
            return 1
    if create and db_path is not None:
        # The library's lock first, so a second engine never creates or opens the database at
        # the same time; api's main takes the same lock again, which is a no-op in this process.
        from api.library_lock import EXIT_ALREADY_OPEN, LibraryInUse, lock_library, tell_refusal

        try:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            lock_library(db_path)
        except LibraryInUse as e:
            tell_refusal(e)
            return EXIT_ALREADY_OPEN
        from core.contracts import ServiceError

        try:
            _create_if_missing(db_path)
        except ServiceError as e:
            print(f"cannot create {db_path}: {e.message}", file=sys.stderr)
            return 1
    if watch:
        _stop_when_parent_goes()
    from api.__main__ import main as engine_main

    try:
        return engine_main(engine_args)
    except KeyboardInterrupt:
        # uvicorn re-raises the Ctrl+C after its clean shutdown; api's own finally has already
        # stopped the engine (runtime.stop_engine) by the time it arrives here.
        return 0


def run(argv: list[str]) -> int:
    """main's exit code, also when it ends by SystemExit (SIGTERM) or an error, for exit_now."""
    try:
        return main(argv)
    except SystemExit as e:
        if e.code is None or isinstance(e.code, int):
            return e.code or 0
        print(e.code, file=sys.stderr)
        return 1
    except BaseException:  # noqa: BLE001 - said on stderr, then the process ends with 1
        traceback.print_exc()
        return 1


def exit_now(code: int) -> None:
    """End the process with code once everything is written, without the interpreter's shutdown,
    which can abort on the parent-watch thread's read of stdin (see Leaving above)."""
    logging.shutdown()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError):
            pass
    os._exit(code)


if __name__ == "__main__":
    exit_now(run(sys.argv[1:]))
