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
Outcome: the same single ready line as `python -m api`; the engine stops when the wrapper goes.
"""
from __future__ import annotations

import logging
import os
import signal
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
            _dbplace.finish_move(db_path)
        except _dbplace.MoveFailed as e:
            print(str(e), file=sys.stderr, flush=True)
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
