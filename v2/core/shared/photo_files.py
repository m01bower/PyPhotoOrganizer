"""One change at a time to a photo's archive file.

What: held(photo_ids) is a lock per photo, taken around every step that changes or moves a photo's
archive file and records it: the write into the file (C6's write job), a new revision put in its place
(add_revision), a refile or rename (date folders, Rename archive files) and a folder move.
Why: those steps read the file's place and record, work on the disk for a while (ExifTool, a copy),
then record the result. Two of them on one photo at once lost one: a refile moved the file while
ExifTool wrote it, or a revision was recorded over a file another step had replaced.
Outcome: per photo, those steps run one after another; different photos never wait for each other.

Rules:
- Take it before any database transaction, never inside one: a step holding the database waits for
  nobody holding a photo (the order is always photo, then database).
- Several photos are taken in photo ID order, so two callers never wait for each other.
- Re-entrant in one thread (a step may call another step on the same photo).
- Database-only decisions (a date, a rating, a title...) do not take it: they write rows keyed by the
  photo ID, and the file write records its revision from the row as it is when it commits.
"""
from __future__ import annotations

import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager

_guard = threading.Lock()
_locks: dict[int, list] = {}          # photo_id -> [RLock, users]


def _take(pid: int) -> threading.RLock:
    with _guard:
        entry = _locks.get(pid)
        if entry is None:
            entry = _locks[pid] = [threading.RLock(), 0]
        entry[1] += 1
        return entry[0]


def _drop(pid: int) -> None:
    with _guard:
        entry = _locks[pid]
        entry[1] -= 1
        if entry[1] == 0:
            del _locks[pid]


@contextmanager
def held(photo_ids: Iterable[int]) -> Iterator[None]:
    """Hold these photos' file locks (photo ID order) for the block."""
    ids = sorted({int(p) for p in photo_ids if isinstance(p, int) and not isinstance(p, bool)})
    if ids and _in_transaction():
        raise RuntimeError("a photo's file lock is taken before the database transaction, never inside it")
    taken: list[int] = []
    try:
        for pid in ids:
            lock = _take(pid)
            try:
                lock.acquire()
            except BaseException:
                _drop(pid)
                raise
            taken.append(pid)
        yield
    finally:
        for pid in reversed(taken):
            with _guard:
                lock = _locks[pid][0]
            lock.release()
            _drop(pid)


def _in_transaction() -> bool:
    from core.shared import runtime            # here: runtime imports the modules that import this one
    engine = runtime._engine
    return engine is not None and bool(getattr(engine.db._local, "depth", 0))


def busy() -> list[int]:
    """Photos whose file lock is held or waited for now (tests)."""
    with _guard:
        return sorted(_locks)
