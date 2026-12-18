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
from typing import Any, BinaryIO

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


# -- shares that keep writes in a cache on this computer ------------------------------------------------

WRITE_BACK_FUSE = {"fuse.rclone", "fuse.s3fs", "fuse.goofys", "fuse.gcsfuse", "fuse.mountpoint-s3",
                   "fuse.juicefs", "fuse.geesefs", "fuse.cloudfuse"}


def _mount(path: Path, mountinfo: str | None) -> tuple[str, str, str, set[str]] | None:
    """(mount point, file system type, source, mount and super options) of the mount holding path, from
    /proc/self/mountinfo; None where that cannot be read (not Linux)."""
    if mountinfo is None:
        try:
            with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as f:
                mountinfo = f.read()
        except OSError:
            return None
    try:
        target = os.path.realpath(path)
    except OSError:
        target = str(path)

    def unescape(text: str) -> str:
        return text.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")
    best: tuple[str, str, str, set[str]] | None = None
    for line in mountinfo.splitlines():
        left, sep, right = line.partition(" - ")
        fields, tail = left.split(), right.split()
        if not sep or len(fields) < 6 or len(tail) < 3:
            continue
        point = unescape(fields[4])
        if target != point and not target.startswith(point.rstrip("/") + "/"):
            continue
        options = set(fields[5].split(",")) | set(tail[2].split(","))
        if best is None or len(point) >= len(best[0]):
            best = (point, tail[0], unescape(tail[1]), options)
    return best


def mount_entry(path: Path, mountinfo: str | None = None) -> tuple[str, str, set[str]] | None:
    """(file system type, source, mount and super options) of the mount holding path; None where unknown."""
    found = _mount(path, mountinfo)
    return (found[1], found[2], found[3]) if found else None


NTFS_TYPES = ("ntfs", "ntfs3", "fuseblk")         # fuseblk: ntfs-3g (and the rare exfat-fuse)

WINDOWS_READ_ONLY = "Windows was not fully shut down (hibernated or Fast Startup)."
WINDOWS_READ_ONLY_FIX = "Shut Windows down fully or turn off Fast Startup, then reconnect."


def windows_read_only(path: Path, mountinfo: str | None = None) -> bool:
    """The folder is on a Windows (NTFS) disk mounted read-only: almost always because Windows hibernated or
    used Fast Startup, which leaves the disk marked in use; Linux then mounts it read-only."""
    found = _mount(path, mountinfo)
    return found is not None and found[1] in NTFS_TYPES and "ro" in found[3]


def windows_system_partition(path: Path, mountinfo: str | None = None) -> bool:
    """The folder is on a partition that holds Windows itself (its root has Windows/System32, or
    pagefile.sys or hiberfil.sys): a partition of this very computer."""
    found = _mount(path, mountinfo)
    if found is None or found[1] not in NTFS_TYPES + ("vfat", "exfat"):
        return False
    root = Path(found[0])
    try:
        names = {n.lower(): n for n in os.listdir(root)}
    except OSError:
        return False
    if "pagefile.sys" in names or "hiberfil.sys" in names:
        return True
    windows = names.get("windows")
    if windows is None:
        return False
    try:
        return any(n.lower() == "system32" for n in os.listdir(root / windows))
    except OSError:
        return False


def mount_of(path: Path, mountinfo: str | None = None) -> tuple[str, set[str]] | None:
    """(file system type, mount and super options) of the mount holding path; None where unknown."""
    found = mount_entry(path, mountinfo)
    return (found[0], found[2]) if found else None


def ctime_is_real(fstype: str | None) -> bool:
    """Whether the file system's change times are the disk's own, which no copy can keep. Network and
    user-space file systems (fuse.rclone, fuse.sshfs and the like) often give the modified time instead, so a
    folder copied with its times kept looks unchanged there. ntfs-3g (fuseblk) keeps real change times."""
    return not (fstype or "").startswith("fuse.")


def disk_identity(path: Path, mountinfo: str | None = None) -> list[Any] | None:
    """What tells one disk behind a folder from another where change times cannot: the mount's type and
    source (the server and path, or the device), the folder's path inside the mount (gvfs serves every share
    under one mount whose source is just "gvfsd-fuse"), and the file system's size. A folder copied to another
    disk, share or path has another; a remount of the same one has the same. A change only ever costs reading
    every file back again. None where unknown."""
    found = _mount(path, mountinfo)
    if found is None:
        return None
    try:
        inside = os.path.relpath(os.path.realpath(path), found[0])
    except (OSError, ValueError):
        inside = str(path)
    try:
        sv = os.statvfs(path)
        size = sv.f_blocks * sv.f_frsize
    except OSError:
        size = -1
    return [found[1], found[2], inside, size]


def write_back_cache(path: Path, mountinfo: str | None = None) -> str | None:
    """Plain words when the folder is on a share that keeps writes in a cache on this computer and sends them
    to the server later (so a read-back here proves only this computer's copy); None otherwise."""
    found = mount_of(path, mountinfo)
    if found is None:
        return None
    fstype, options = found
    if fstype in WRITE_BACK_FUSE:
        return (f"This folder is on a {fstype.split('.', 1)[1]} mount, which can keep written files in a cache on "
                "this computer and send them to the server later.")
    if fstype in ("cifs", "smb3") and "cache=loose" in options:
        return "This folder is on an SMB share mounted with cache=loose, which keeps writes on this computer first."
    if fstype.startswith("nfs") and "nocto" in options:
        return "This folder is on an NFS share mounted with nocto, which keeps writes on this computer first."
    return None
