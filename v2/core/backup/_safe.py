"""Writing a file into the backup folder so that it is either there and checked, or not there (D-45).

What: write to a temporary name in the same folder, flush it to disk, read it back from the disk
and compare its SHA-256, then rename it into place and check the rename really happened.
Why: rule 2, never destroy the only good copy, and never record a copy as good unless the bytes
read back equal the expected SHA-256. Shares that ignore a flush or a rename are found here.
Outcome: put_bytes (small files: the pointer, manifests, markers) and put_file (objects and the
database snapshot) raise Unsafe when the folder did not keep what was written, TargetError for
the folder's own failures, and return a Copied result for the source file's state.
"""
from __future__ import annotations

import errno
import hashlib
import os
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from core.backup._fs import FS, point


class TargetError(Exception):
    """The backup folder failed: kind is full, read_only, gone or failed."""

    def __init__(self, kind: str, words: str):
        super().__init__(words)
        self.kind = kind
        self.words = words


class Unsafe(TargetError):
    """The backup folder did not keep what was written (a rename that did not happen, bytes that differ)."""

    def __init__(self, words: str):
        super().__init__("unsafe", words)


GONE = {errno.ENOENT, errno.ENOTCONN, errno.ESTALE, errno.EHOSTDOWN, errno.EHOSTUNREACH, errno.ENETDOWN,
        errno.ENETUNREACH, errno.ECONNRESET, errno.ECONNABORTED, errno.ETIMEDOUT, errno.ENODEV, errno.ENXIO}
FULL = {errno.ENOSPC, errno.EDQUOT}
READ_ONLY = {errno.EROFS, errno.EACCES, errno.EPERM}


def target_error(exc: OSError, what: str) -> TargetError:
    """The plain-words TargetError for an OSError raised by the backup folder."""
    if exc.errno in FULL:
        return TargetError("full", f"The backup folder is full ({what}).")
    if exc.errno in READ_ONLY:
        return TargetError("read_only", f"The backup folder cannot be written: it is read-only or "
                                        f"this computer may not write there ({what}).")
    if exc.errno in GONE:
        return TargetError("gone", f"The backup folder went away while it was being written ({what}).")
    return TargetError("failed", f"The backup folder failed: {exc.strerror or exc} ({what}).")


def temp_name(final: Path) -> Path:
    return final.with_name(f".{final.name}.{uuid.uuid4().hex[:12]}.part")


def is_temp(name: str) -> bool:
    return name.startswith(".") and name.endswith(".part")


class RateLimit:
    """Background speed: at most bytes_per_second, on average (None: as fast as it goes)."""

    def __init__(self, bytes_per_second: int | None):
        self.rate = bytes_per_second
        self.start = time.monotonic()
        self.done = 0

    def took(self, n: int) -> None:
        if not self.rate:
            return
        self.done += n
        ahead = self.done / self.rate - (time.monotonic() - self.start)
        if ahead > 0:
            time.sleep(min(ahead, 2.0))


@dataclass
class Copied:
    """put_file's answer about the source: ok, or why the copy was not made."""
    outcome: str            # "ok" | "changing" | "mismatch" | "unreadable"
    sha256: str = ""
    size: int = 0
    words: str = ""


def _seal(fs: FS, tmp: Path, final: Path, expected: str, size: int) -> None:
    """Rename a checked temporary file into place, flush the folder and check the rename happened."""
    fs.rename(tmp, final)
    point("object_renamed")
    fs.fsync_dir(final.parent)
    try:
        st = fs.stat(final)
    except FileNotFoundError:
        raise Unsafe("A file renamed in the backup folder is not there afterwards: this folder "
                     "does not keep renames safely.") from None
    if st.st_size != size or fs.exists(tmp):
        raise Unsafe("A file renamed in the backup folder did not move as it should: this folder "
                     "does not keep renames safely.")


def _check_back(fs: FS, tmp: Path, expected: str, size: int) -> None:
    got, n = fs.hash_file(tmp, fresh=True)
    if got != expected or n != size:
        _drop(fs, tmp)
        raise Unsafe("A file written to the backup folder read back different from what was written: "
                     "the folder or the network damages files.")


def _drop(fs: FS, path: Path) -> None:
    try:
        fs.unlink(path)
    except OSError:
        pass


def put_bytes(fs: FS, final: Path, data: bytes, *, replace: bool = False, step: str | None = None) -> str:
    """Write small data to final (checked). replace: final may exist and is replaced in one step
    (the pointer); otherwise an existing final is an error unless it holds the same bytes.
    Returns the SHA-256."""
    expected = hashlib.sha256(data).hexdigest()
    tmp = temp_name(final)
    try:
        fs.mkdirs(final.parent)
        with fs.create_new(tmp) as f:
            fs.write(f, data)
            fs.fsync(f)
        _check_back(fs, tmp, expected, len(data))
        if step:
            point(step)
        if replace:
            fs.replace(tmp, final)
            fs.fsync_dir(final.parent)
            got, n = fs.hash_file(final, fresh=True)
            if got != expected or fs.exists(tmp):
                raise Unsafe("A file replaced in the backup folder did not change as it should: this folder "
                             "does not keep renames safely.")
            return expected
        if fs.exists(final):
            got, _ = fs.hash_file(final)
            _drop(fs, tmp)
            if got != expected:
                raise TargetError("failed", f"{final.name} in the backup folder already holds something else.")
            return expected
        _seal(fs, tmp, final, expected, len(data))
        return expected
    except OSError as exc:
        _drop(fs, tmp)
        raise target_error(exc, final.name) from exc


def put_file(fs: FS, src: Path, final: Path, expected: str | None, *, limit: RateLimit | None = None,
             quarantine: Callable[[Path], None] | None = None, size_hint: int | None = None) -> Copied:
    """Copy src to final in the backup folder, checked.

    expected: the SHA-256 the copy must have (None: whatever src holds, for the database snapshot
    staged locally, which is read once and hashed). The source is hashed while it is copied and
    stat'ed before and after: a source that changed is "changing", one that differs from expected
    "mismatch"; neither leaves anything behind. The copy is read back from the disk and compared
    before it is renamed into place. An existing final with the same SHA-256 is kept; one with
    other bytes is a damaged copy: it goes to quarantine (never deleted) and the good copy replaces it.
    """
    tmp = temp_name(final)
    try:
        before = fs.stat(src)
        f_in = fs.open_read(src)
    except OSError as exc:
        return Copied("unreadable", words=f"it could not be read: {exc.strerror or exc}")
    sha, n = hashlib.sha256(), 0
    try:
        try:
            fs.mkdirs(final.parent)
            f_out = fs.create_new(tmp)
        except OSError as exc:
            raise target_error(exc, final.name) from exc
        with f_out:
            try:
                for chunk in fs.read_chunks(f_in, src):
                    sha.update(chunk)
                    n += len(chunk)
                    try:
                        fs.write(f_out, chunk)
                    except OSError as exc:
                        raise target_error(exc, final.name) from exc
                    if limit:
                        limit.took(len(chunk))
            except TargetError:
                raise
            except OSError as exc:              # reading the source failed
                f_out.close()
                _drop(fs, tmp)
                return Copied("unreadable", words=f"it could not be read: {exc.strerror or exc}")
            try:
                fs.fsync(f_out)
            except OSError as exc:
                raise target_error(exc, final.name) from exc
    except TargetError:
        _drop(fs, tmp)
        raise
    finally:
        f_in.close()
    point("object_temp_written")
    try:
        after = fs.stat(src)
    except OSError:
        after = None
    actual = sha.hexdigest()
    if after is None or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns) or \
            n != after.st_size:
        _drop(fs, tmp)
        return Copied("changing", actual, n, "it changed while it was copied")
    if expected is not None and actual != expected:
        _drop(fs, tmp)
        return Copied("mismatch", actual, n, "it no longer matches its record")
    try:
        _check_back(fs, tmp, actual, n)
        if fs.exists(final):
            got, size = fs.hash_file(final)
            if got == actual and size == n:
                _drop(fs, tmp)
                return Copied("ok", actual, n)
            if quarantine is None:
                raise Unsafe(f"{final.name} in the backup folder holds other bytes than expected.")
            quarantine(final)
        _seal(fs, tmp, final, actual, n)
    except OSError as exc:
        _drop(fs, tmp)
        raise target_error(exc, final.name) from exc
    except TargetError:
        _drop(fs, tmp)
        raise
    return Copied("ok", actual, n)


def hash_local(fs: FS, path: Path) -> tuple[str, int, os.stat_result] | None:
    """Hash a file of this computer, checking it did not change meanwhile; None when it changed."""
    before = fs.stat(path)
    sha, n = fs.hash_file(path, fresh=False)
    after = fs.stat(path)
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns) or n != after.st_size:
        return None
    return sha, n, after


def nonce() -> str:
    return uuid.uuid4().hex


def now_mono() -> float:
    return time.monotonic()


def pid() -> int:
    return os.getpid()
