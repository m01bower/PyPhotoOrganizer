"""The import's worker pool, lent to the steps it calls (Spec 3, Import speed).

What: the import job opens a pool of worker threads sized by the speed choice
(core.imports._workers.worker_count) around its step calls; a step runs its
per-file heavy work (reading, hashing, decoding, copying, drawing thumbnails)
through map(), which uses that pool, or runs it in turn when no pool is open
(any call from outside an import, and calls made from a pool thread).
Why: the run_ step contracts take no worker count, and every per-file read and
decode is independent; Pillow, hashlib and file I/O release the GIL, so
threads use the cores.
Outcome: results come back in the order given; database writes stay with the
caller, on the single writer, in the same order as before.
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import TypeVar

T = TypeVar("T")
R = TypeVar("R")

_local = threading.local()


@contextmanager
def pool(size: int, name: str = "import-work") -> Iterator[None]:
    """Lend a pool of size threads to map() calls made on this thread until the block ends."""
    if size <= 1 or getattr(_local, "pool", None) is not None:
        yield
        return
    executor = ThreadPoolExecutor(max_workers=size, thread_name_prefix=name)
    _local.pool, _local.size = executor, size
    try:
        yield
    finally:
        _local.pool, _local.size = None, 1
        executor.shutdown(wait=True)


def size() -> int:
    """How many threads map() on this thread runs at once (1 when no pool is lent)."""
    return getattr(_local, "size", 1) if getattr(_local, "pool", None) is not None else 1


def map(fn: Callable[[T], R], items: Iterable[T]) -> list[R]:  # noqa: A001 - like the builtin, but eager
    """fn of every item, in order, on the lent pool (in turn without one). The first exception
    is raised after every item has finished, so no work is left running behind the caller."""
    items = list(items)
    executor: ThreadPoolExecutor | None = getattr(_local, "pool", None)
    if executor is None or len(items) < 2:
        return [fn(i) for i in items]
    futures = [executor.submit(fn, i) for i in items]
    for f in futures:
        f.exception()
    return [f.result() for f in futures]
