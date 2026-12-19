"""The fault-injection harness for the backup tests (D-45).

FaultyFS replaces core.backup._fs.FS: it can fail reads and writes with any errno, fill the disk
part-way through a file, make the backup folder vanish after N operations, do renames or fsyncs
that silently do nothing, report a chosen free space, change a source file while it is being read,
behave like a case-insensitive (case-preserving) share, and simulate a power loss: what was written
but not flushed (and renames whose folder was not flushed) is lost. kill_at() makes a step boundary
raise Killed, a BaseException that skips every `except Exception`, as kill -9 would; crash() then
leaves the lock file behind as a killed process would.

invariants() checks, after every run, interrupted or not, what must always hold: the latest pointer
names only a snapshot whose every part reads back equal to its checksum; every checked snapshot is
still whole; and none of the checked snapshots seen before was lost.
"""
from __future__ import annotations

import errno
import gzip
import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

from core.backup import _fs, _layout, _lock
from core.backup._fs import FS


class Killed(BaseException):
    """kill -9 / power cut at a step boundary."""


def kill_at(step: str, occurrence: int = 1) -> Callable[[str], None]:
    seen = {"n": 0}

    def hook(name: str) -> None:
        if name == step:
            seen["n"] += 1
            if seen["n"] == occurrence:
                raise Killed(step)
    hook.seen = seen  # type: ignore[attr-defined]
    return hook


class _Writer:
    """A file being written to the backup folder, counting bytes for the disk-full fault."""

    def __init__(self, fs: "FaultyFS", path: Path, f: BinaryIO):
        self.fs, self.path, self.f = fs, path, f

    def write(self, data: Any) -> int:
        self.fs._tick(self.path)
        if self.fs.full_after is not None:
            room = self.fs.full_after - self.fs.written
            if room <= 0:
                raise OSError(errno.ENOSPC, "No space left on device")
            data = bytes(data)[:room] if len(data) > room else data
        n = self.f.write(data)
        self.fs.written += n
        return n

    def fileno(self) -> int:
        return self.f.fileno()

    def close(self) -> None:
        self.f.close()

    def __enter__(self) -> "_Writer":
        return self

    def __exit__(self, *a: Any) -> None:
        self.close()


class FaultyFS(FS):
    def __init__(self, target: Path):
        self.target = Path(target)
        self.ops = 0
        self.gone_after: int | None = None          # the backup folder vanishes after N operations on it
        self.full_after: int | None = None          # ENOSPC after this many bytes written to it
        self.written = 0
        self.write_errno: int | None = None         # every write into it fails
        self.create_errno: int | None = None        # every new file in it fails
        self.read_errors: dict[str, int] = {}       # file name -> errno on read (this computer or the folder)
        self.rename_noop = False
        self.fsync_noop = False
        self.free: int | None = None
        self.change_during_read: dict[str, Callable[[Path], None]] = {}
        self.case_insensitive = False
        self.power: dict[str, Any] | None = None     # power-loss journal (see power_cut)

    # -- helpers -----------------------------------------------------------------------
    def _mine(self, path: Path) -> bool:
        try:
            Path(path).resolve().relative_to(self.target.resolve())
            return True
        except ValueError:
            return False

    def _tick(self, path: Path) -> None:
        if self._mine(path):
            self.ops += 1
            if self.gone_after is not None and self.ops > self.gone_after:
                raise OSError(errno.ENOTCONN, "Transport endpoint is not connected")

    def _ci(self, path: Path) -> Path:
        """Case-insensitive, case-preserving lookup inside the backup folder."""
        path = Path(path)
        if not self.case_insensitive or not self._mine(path) or os.path.lexists(path):
            return path
        parent = self._ci(path.parent)
        try:
            for name in os.listdir(parent):
                if name.casefold() == path.name.casefold():
                    return parent / name
        except OSError:
            pass
        return parent / path.name

    # -- reading -----------------------------------------------------------------------
    def stat(self, path: Path) -> os.stat_result:
        self._tick(path)
        return super().stat(self._ci(path))

    def scandir(self, path: Path) -> list[os.DirEntry[str]]:
        self._tick(path)
        return super().scandir(self._ci(path))

    def open_read(self, path: Path) -> BinaryIO:
        self._tick(path)
        code = self.read_errors.get(Path(path).name)
        if code:
            raise OSError(code, os.strerror(code))
        return super().open_read(self._ci(path))

    def read_chunks(self, f: BinaryIO, path: Path):  # type: ignore[no-untyped-def]
        code = self.read_errors.get(Path(path).name)
        first = True
        for chunk in super().read_chunks(f, path):
            self._tick(path)
            if code:
                raise OSError(code, os.strerror(code))
            yield chunk
            if first and Path(path).name in self.change_during_read:
                self.change_during_read[Path(path).name](Path(path))
            first = False

    def disk_free(self, path: Path) -> int:
        self._tick(path)
        return self.free if self.free is not None else super().disk_free(path)

    # -- writing -----------------------------------------------------------------------
    def create_new(self, path: Path) -> BinaryIO:
        self._tick(path)
        path = self._ci(path)
        if self._mine(path) and self.create_errno:
            raise OSError(self.create_errno, os.strerror(self.create_errno))
        f = super().create_new(path)
        if self.power is not None and self._mine(path):
            self.power["unsynced"].add(str(path))
        return _Writer(self, path, f) if self._mine(path) else f  # type: ignore[return-value]

    def write(self, f: BinaryIO, data: bytes) -> None:
        if isinstance(f, _Writer) and self.write_errno:
            raise OSError(self.write_errno, os.strerror(self.write_errno))
        super().write(f, data)

    def fsync(self, f: BinaryIO) -> None:
        if self.fsync_noop:
            return
        super().fsync(f)
        if self.power is not None and isinstance(f, _Writer):
            self.power["unsynced"].discard(str(f.path))

    def fsync_dir(self, path: Path) -> bool:
        self._tick(path)
        if self.fsync_noop:
            return True
        if self.power is not None:
            self.power["renames"] = [r for r in self.power["renames"] if Path(r[1]).parent != Path(path)]
        return super().fsync_dir(path)

    def _record_rename(self, src: Path, dst: Path, replaced: bytes | None) -> None:
        if self.power is not None and self._mine(dst):
            self.power["renames"].append((str(src), str(dst), replaced))
            if str(src) in self.power["unsynced"]:
                self.power["unsynced"].discard(str(src))
                self.power["unsynced"].add(str(dst))

    def rename(self, src: Path, dst: Path) -> None:
        self._tick(dst)
        if self.rename_noop and self._mine(dst):
            return
        src, dst = self._ci(src), self._ci(dst)
        if self.case_insensitive and os.path.lexists(dst):
            raise OSError(errno.EEXIST, "File exists")
        super().rename(src, dst)
        self._record_rename(src, dst, None)

    def replace(self, src: Path, dst: Path) -> None:
        self._tick(dst)
        if self.rename_noop and self._mine(dst):
            return
        src, dst = self._ci(src), self._ci(dst)
        old = Path(dst).read_bytes() if self.power is not None and Path(dst).is_file() else None
        super().replace(src, dst)
        self._record_rename(src, dst, old)

    def unlink(self, path: Path) -> None:
        self._tick(path)
        super().unlink(self._ci(path))

    def mkdirs(self, path: Path) -> None:
        self._tick(path)
        if self._mine(path) and self.create_errno and not Path(path).exists():
            raise OSError(self.create_errno, os.strerror(self.create_errno))
        super().mkdirs(self._ci(path))

    def rmtree(self, path: Path) -> None:
        self._tick(path)
        super().rmtree(self._ci(path))

    # -- power loss --------------------------------------------------------------------
    def track_power(self) -> None:
        self.power = {"unsynced": set(), "renames": []}

    def power_cut(self) -> None:
        """Lose what was not flushed: renames whose folder was not flushed go back, and files whose
        bytes were not flushed are left empty."""
        assert self.power is not None
        for src, dst, replaced in reversed(self.power["renames"]):
            if os.path.lexists(dst):
                if os.path.isdir(dst):
                    os.rename(dst, src)
                else:
                    os.replace(dst, src)
                    if replaced is not None:
                        Path(dst).write_bytes(replaced)
        for p in self.power["unsynced"]:
            for candidate in (p,):
                if os.path.isfile(candidate):
                    with open(candidate, "r+b") as f:
                        f.truncate(0)
        self.power = None


def crash(monkeypatch: Any) -> None:
    """Make Lock.release behave as a killed process: the heartbeat stops, the lock file stays. A killed
    process writes nothing more, so the heartbeat thread is waited for: a beat it was in the middle of must
    not land after the "kill" (power_cut would see the share change under it)."""
    def dead_release(self: _lock.Lock) -> None:
        with self._io:
            self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        _lock._LIVE.discard(self.nonce)
    monkeypatch.setattr(_lock.Lock, "release", dead_release)


def flip_byte(path: Path, keep_mtime: bool = True) -> None:
    st = path.stat()
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0x01
    path.write_bytes(bytes(data))
    if keep_mtime:
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def whole(root: Path, snap: _layout.SnapshotRef) -> list[str]:
    """What is wrong with a checked snapshot (empty: every part reads back equal to its checksum)."""
    bad = []
    for part, want in snap.checked["sha256"].items():
        p = snap.folder / part
        if not p.exists() or sha_file(p) != want:
            bad.append(f"{snap.snapshot_id}/{part}")
    if bad:
        return bad
    manifest = json.loads(gzip.decompress((snap.folder / "files.json.gz").read_bytes()))
    for _root, rel, digest, size, flag in manifest["files"]:
        p = _layout.object_path(root, digest)
        if not p.exists() or sha_file(p) != digest:
            bad.append(f"{snap.snapshot_id}: {rel}")
    return bad


def manifest_of(snap: _layout.SnapshotRef) -> dict[tuple[int, str], str]:
    manifest = json.loads(gzip.decompress((snap.folder / "files.json.gz").read_bytes()))
    return {(int(r), rel): digest for r, rel, digest, size, flag in manifest["files"]}


class Invariants:
    """Tracks every checked snapshot seen; check() after each run (interrupted or not)."""

    def __init__(self, root: Path):
        self.root = root
        self.seen: dict[str, str] = {}             # snapshot id -> line

    def snapshots(self) -> list[_layout.SnapshotRef]:
        fs = FS()
        return [s for line in _layout.list_lines(fs, self.root) for s in _layout.list_snapshots(fs, self.root, line)]

    def check(self, *, lost_ok: bool = False) -> None:
        fs = FS()
        snaps = {s.snapshot_id: s for s in self.snapshots()}
        for line in _layout.list_lines(fs, self.root):
            pointer = _layout.read_pointer(fs, self.root, line)
            if pointer is None:
                continue
            ref = snaps.get(pointer["snapshot_id"])
            assert ref is not None, f"the pointer names {pointer['snapshot_id']}, which is not a checked snapshot"
            assert hashlib.sha256(_layout.sealed(ref.checked)).hexdigest() == pointer["checked_sha256"]
            assert whole(self.root, ref) == [], "the pointer names a snapshot that is not whole"
        if not lost_ok:
            for sid, s in snaps.items():
                assert whole(self.root, s) == [], f"checked snapshot {sid} is no longer whole"
            missing = set(self.seen) - set(snaps)
            assert not missing, f"checked snapshots were lost: {missing}"
        self.seen.update({sid: s.line for sid, s in snaps.items()})

    def latest(self, line: str = "main") -> _layout.SnapshotRef:
        ref = _layout.find_latest(FS(), self.root, line)
        assert ref is not None
        return ref


def no_point_hook() -> None:
    _fs.set_point_hook(None)
