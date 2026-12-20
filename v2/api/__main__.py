"""Run the engine behind its web addresses: python -m api --db <path> [--standins all] [--port N].

What: opens the database, starts the engine (job runner, stand-ins), makes this start's
secret key, binds a port (a free one by default) and serves the app.
Why: the screens, the Electron wrapper (C18) and a server all start the engine the same
way (Spec 3, Local only by default; Stack decisions SD-15).
It also runs the scheduler for scheduled utilities on a thread, unless the system service
already does (CC-004 item 26); stopping the engine stops it.
Outcome: one JSON line on standard output once the port is bound, for the wrapper:
{"event": "ready", "url", "port", "key", "launch_url"}. The wrapper sends the key in the
X-PyPhoto-Key header; a plain browser opens launch_url once to get it as a cookie.
One engine per library: before the database is opened, the engine takes an exclusive lock on
`<database>.lock` (api/library_lock.py) and holds it until it ends. When another engine holds
it, this one prints the plain reason and exits with EXIT_ALREADY_OPEN (3), touching nothing.
A database move chosen by the operator (CC-059, storage.set_database_place) is finished before
that: the checked copy is made while nothing has the database open. The move asks for a restart:
the engine stops and exits with EXIT_RESTART (75), and the desktop app starts again.
"""
from __future__ import annotations

import argparse
import importlib
import json
import signal
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from core.contracts import ServiceError
import core.shared.runtime as runtime

from api.app import build_app
from api.library_lock import EXIT_ALREADY_OPEN, LibraryInUse, lock_library, tell_refusal
from api.security import Guard

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def _parse(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m api", description="Run the PyPhotoOrganizer engine.")
    p.add_argument("--db", required=True, type=Path, help="the version 2 database file")
    p.add_argument("--standins", default=None,
                   help="'all', or modules (comma-separated) to serve from their stand-ins; "
                        f"default: the {runtime.STANDINS_ENV} variable")
    p.add_argument("--port", type=int, default=0, help="port to listen on; 0 (default) picks a free one")
    p.add_argument("--host", default="127.0.0.1",
                   help="address to listen on; anything but this computer is server mode")
    p.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                   help="server mode: a Host name the engine answers to (repeatable)")
    p.add_argument("--allow-origin", action="append", default=[], metavar="ORIGIN",
                   help="an extra page origin to accept, such as a screens dev server (repeatable)")
    p.add_argument("--screens", type=Path, default=None, help="folder of the built screens, served at /")
    p.add_argument("--open", action="store_true", help="open the app in the default browser")
    p.add_argument("--job-workers", type=int, default=2, help="background job threads")
    return p.parse_args(argv)


def _standins(raw: str | None) -> set[str] | None:
    if raw is None:
        return None
    return {s.strip() for s in raw.split(",") if s.strip()}


def _open_database(path: Path):  # type: ignore[no-untyped-def]
    # The one place the web layer reaches the database package: opening the file at start,
    # before the engine exists, with core.db's own checks (WAL, schema version, network share).
    # Imported by name so request handling can never use it; see the request to the architect
    # for a runtime.open_engine(path) that would make this unnecessary.
    return importlib.import_module("core.db").open_database(path, copy_for_new_version=True)


def _db_place():  # type: ignore[no-untyped-def]
    # The database's place (CC-059): finishing a move at start, and the restart a move asks for.
    # Imported by name, like core.db above: request handling never uses it.
    return importlib.import_module("core.storage._dbplace")


def _lock_library(db_path: Path) -> None:
    """Take the library's lock before anything opens the database (its safety copy and schema
    upgrade included), so a second engine on the same library is refused before it writes. A
    missing database is left to open_database to refuse, so no lock file is made beside nothing.
    On refusal the plain words go to standard error for the window, then the holder for the log."""
    if not db_path.exists():
        return
    try:
        lock_library(db_path)
    except LibraryInUse as e:
        tell_refusal(e)
        raise


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    server_mode = args.host not in LOCAL_HOSTS
    if server_mode and not args.allow_host:
        print("server mode needs at least one --allow-host NAME (the name browsers use to reach it)",
              file=sys.stderr)
        return 2
    place = _db_place()
    try:
        args.db = place.finish_move(args.db)
    except place.MoveFailed as e:
        print(str(e), file=sys.stderr, flush=True)
        return 1
    try:
        _lock_library(args.db)
    except LibraryInUse:
        return EXIT_ALREADY_OPEN
    try:
        db = _open_database(args.db)
    except ServiceError as e:
        print(f"cannot open {args.db}: {e.message}", file=sys.stderr)
        return 1

    family = socket.AF_INET6 if ":" in args.host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((args.host, args.port))
    # Listen now, before "ready" is printed: the window connects as soon as it reads that line,
    # and start-up work after it (catch-ups, uvicorn's own start) can take seconds. Connections
    # made meanwhile wait in the queue instead of being refused.
    sock.listen(128)
    port = sock.getsockname()[1]

    guard = Guard.local(port, extra_hosts=args.allow_host, extra_origins=args.allow_origin,
                        secure_cookie=server_mode)
    url = f"http://127.0.0.1:{port}" if not server_mode else f"https://{args.allow_host[0]}"
    runtime.start_engine(db, standins=_standins(args.standins), job_workers=args.job_workers)
    runtime.engine().address = url                    # Google's sign-in comes back here (CC-005 item 7)
    # SIGTERM only asks: before the scheduler and "ready", so a stop during start-up is a clean one too
    # (the scheduler's heartbeat cleared, jobs ended), and never an exception in the middle of a step.
    # uvicorn handles the signal itself while it serves, then raises it again here.
    stop_asked = threading.Event()
    server: uvicorn.Server | None = None

    def stop_when_asked(*_: object) -> None:
        stop_asked.set()
        if server is not None:
            server.should_exit = True
    signal.signal(signal.SIGTERM, stop_when_asked)
    try:
        runtime.start_scheduler()                     # scheduled utilities; stop_engine stops it
        app = build_app(guard, source="web" if server_mode else "screen", screens_dir=args.screens)
        launch_url = url + guard.launch_path
        print(json.dumps({"event": "ready", "url": url + "/", "port": port, "key": guard.key,
                          "launch_url": launch_url}), flush=True)
        if args.open:
            webbrowser.open(launch_url)
        runtime.start_catch_ups()                     # e.g. camera GPS of photos already archived
        server = uvicorn.Server(uvicorn.Config(app, log_level="info", server_header=False))
        if stop_asked.is_set():
            return 0
        place.restart_requested.clear()

        def restart_when_asked() -> None:           # a database move: stop once the answer has gone out
            place.restart_requested.wait()
            time.sleep(0.5)
            server.should_exit = True
        threading.Thread(target=restart_when_asked, name="restart-watch", daemon=True).start()
        server.run(sockets=[sock])
    finally:
        runtime.stop_engine()
    return place.EXIT_RESTART if place.restart_requested.is_set() else 0


if __name__ == "__main__":
    sys.exit(main())
