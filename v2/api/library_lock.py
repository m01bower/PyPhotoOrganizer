"""One engine per library: an exclusive OS lock on `<database>.lock`, held for the life of the process.

What: lock_library(db_path) opens (or makes) the lock file beside the database and takes an
exclusive, non-blocking lock on it: fcntl.flock on Linux and macOS, msvcrt.locking (LockFile)
on Windows. The holder writes its pid, host and start time into the file. The lock is never
released by hand; the operating system drops it when the process ends, even on a crash or kill.
Why: two engines writing one SQLite library, each with its own job runner and caches, can
confuse the library. The desktop wrapper allows one window, but the engine can be started in
other ways (python -m api), so the engine itself must refuse a second opening.
Outcome: the lock file is never deleted and a lock held by a live process is never taken. A
lock file left behind by a process that has gone has no holder, so it is simply locked again.
A second opening raises LibraryInUse with ALREADY_OPEN, the plain words the window shows.
"""
from __future__ import annotations

import os
import socket
import sys
import time
from pathlib import Path

ALREADY_OPEN = ("PyPhotoOrganizer is already open on this library. "
                "Switch to that window, or close it first.")
EXIT_ALREADY_OPEN = 3            # the engine's exit code for ALREADY_OPEN; the desktop wrapper knows it

# Windows locks a byte range, and a locked range cannot be read by others: lock one byte far
# past the holder's note, so the note stays readable.
_WIN_LOCK_OFFSET = 1 << 30

_held: dict[Path, int] = {}      # lock file -> open descriptor, kept until the process ends


class LibraryInUse(Exception):
    """Another live process holds the library's lock."""

    def __init__(self, lock_path: Path, holder: str):
        super().__init__(ALREADY_OPEN)
        self.lock_path = lock_path
        self.holder = holder     # the holder's note (pid, host, started), for the log


def tell_refusal(e: LibraryInUse) -> None:
    """The refusal on standard error: the plain words the window shows, then the holder for the log."""
    print(str(e), file=sys.stderr)
    print(f"(the library lock {e.lock_path} is held by: {e.holder})", file=sys.stderr, flush=True)


def lock_path_for(db_path: str | os.PathLike[str]) -> Path:
    p = Path(db_path).resolve()
    return p.with_name(p.name + ".lock")


def lock_library(db_path: str | os.PathLike[str]) -> Path:
    """Take the library's lock for this process, or raise LibraryInUse. Taking it again is a no-op."""
    path = lock_path_for(db_path)
    if path in _held:
        return path
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)   # not inherited by child programs
    try:
        _lock(fd)
    except OSError:
        holder = _read_note(fd)
        os.close(fd)
        raise LibraryInUse(path, holder) from None
    _held[path] = fd
    note = f"pid {os.getpid()}\nhost {socket.gethostname()}\nstarted {time.strftime('%Y-%m-%dT%H:%M:%S%z')}\n"
    os.lseek(fd, 0, os.SEEK_SET)
    os.write(fd, note.encode("utf-8"))
    os.ftruncate(fd, len(note.encode("utf-8")))
    return path


def _lock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, _WIN_LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)           # OSError when another process holds it
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # OSError (EWOULDBLOCK) when held


def _read_note(fd: int) -> str:
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        return os.read(fd, 512).decode("utf-8", "replace").strip().replace("\n", ", ")
    except OSError:
        return "unknown"
