"""Every file operation the backup makes, in one place (D-45).

What: a small class with the operations a backup needs (create a new file, write, flush to disk,
rename, read back without the cache, list, remove), plus the step points a crash can be
injected at.
Why: the backup must be safe at every instant; the tests prove it by replacing this class with
one that fails, lies (a rename or fsync that does nothing), fills the disk, flips bits or
"crashes" at any step (tests/modules/backup/faults.py). Production code never checks for tests.
Outcome: the rest of the backup never calls os.* for a file in the backup folder or the archive.
"""
from __future__ import annotations

import errno
import hashlib
import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import BinaryIO

CHUNK = 1 << 20

STEPS: tuple[str, ...] = (
    "locked", "identity_checked", "scanned", "object_temp_written", "object_renamed", "objects_done",
    "db_bumped", "db_snapshot_local", "snapshot_db_written", "snapshot_manifest_written",
    "snapshot_meta_written", "test_restored", "snapshot_sealed", "snapshot_published", "pointer_temp_written",
    "pointer_moved", "recorded", "pruned", "collected",
)
"""The step boundaries of a backup run, in order; a crash may come at any of them (tests parametrise them)."""

_point_hook: Callable[[str], None] | None = None


def point(name: str) -> None:
    """A step boundary. Tests install a hook that raises here to simulate kill -9 or power loss."""
    if _point_hook is not None:
        _point_hook(name)


def set_point_hook(hook: Callable[[str], None] | None) -> None:
    global _point_hook
    _point_hook = hook


class FS:
    """The real operations. Subclassed by the fault-injection tests."""

    # -- reading ------------------------------------------------------------
    def stat(self, path: Path) -> os.stat_result:
        return os.stat(path, follow_symlinks=False)

    def exists(self, path: Path) -> bool:
        try:
            self.stat(path)
            return True
        except FileNotFoundError:
            return False

    def scandir(self, path: Path) -> list[os.DirEntry[str]]:
        with os.scandir(path) as it:
            return list(it)

    def open_read(self, path: Path) -> BinaryIO:
        return open(path, "rb", buffering=0)

    def read_chunks(self, f: BinaryIO, path: Path) -> Iterator[bytes]:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                return
            yield chunk

    def drop_cache(self, path: Path) -> None:
        """Ask the system to forget its cached pages of a file, so the next read comes from the disk
        or the server (best effort: not every system or share honours it)."""
        if not hasattr(os, "posix_fadvise"):
            return
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            return
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        except OSError:
            pass
        finally:
            os.close(fd)

    def read_bytes(self, path: Path) -> bytes:
        with self.open_read(path) as f:
            return b"".join(self.read_chunks(f, path))

    def hash_file(self, path: Path, fresh: bool = True) -> tuple[str, int]:
        """SHA-256 and size of a file, read from the disk (fresh: not from the cache)."""
        if fresh:
            self.drop_cache(path)
        sha, n = hashlib.sha256(), 0
        with self.open_read(path) as f:
            for chunk in self.read_chunks(f, path):
                sha.update(chunk)
                n += len(chunk)
        return sha.hexdigest(), n

    def disk_free(self, path: Path) -> int:
        return shutil.disk_usage(path).free

    # -- writing ------------------------------------------------------------
    def create_new(self, path: Path) -> BinaryIO:
        """Open a file that must not exist yet (never overwrites)."""
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
        return os.fdopen(fd, "wb", buffering=0)

    def write(self, f: BinaryIO, data: bytes) -> None:
        view = memoryview(data)
        while view:
            n = f.write(view)
            if not n:
                raise OSError(errno.EIO, "nothing was written")
            view = view[n:]

    def fsync(self, f: BinaryIO) -> None:
        os.fsync(f.fileno())

    def fsync_dir(self, path: Path) -> bool:
        """Make a rename in a folder durable. False where folders cannot be flushed (Windows, many shares)."""
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            return False
        try:
            os.fsync(fd)
            return True
        except OSError:
            return False
        finally:
            os.close(fd)

    def rename(self, src: Path, dst: Path) -> None:
        """Rename src to dst, which must not exist (checked by the caller under the backup lock)."""
        os.rename(src, dst)

    def replace(self, src: Path, dst: Path) -> None:
        """Rename src over dst in one step (the pointer and the lock)."""
        os.replace(src, dst)

    def unlink(self, path: Path) -> None:
        os.unlink(path)

    def mkdirs(self, path: Path) -> None:
        os.makedirs(path, exist_ok=True)

    def rmdir(self, path: Path) -> None:
        os.rmdir(path)

    def rmtree(self, path: Path) -> None:
        shutil.rmtree(path)
