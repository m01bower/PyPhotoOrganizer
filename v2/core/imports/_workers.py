"""C1 import worker pool size (Spec 3, Import speed).

What: how many workers an import uses, from the speed choice, the cores, the
free memory and the kind of drive the source is on.
Why: Background leaves the machine to the operator, Full uses all but one
core; one worker can need a few hundred MB for a large photo; spinning drives
and network shares slow down when many reads hit them at once.
Outcome: worker_count(speed, folder) is the lower of what the cores and the
free memory allow, capped at SLOW_DRIVE_WORKERS on spinning or network drives.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

MEMORY_PER_WORKER = 300 * 1024 * 1024
SLOW_DRIVE_WORKERS = 2
NETWORK_FILESYSTEMS = frozenset({"nfs", "nfs4", "cifs", "smb", "smbfs", "smb3", "fuse.sshfs", "sshfs", "afpfs",
                                 "9p", "davfs", "fuse.rclone", "webdav"})


def cores_for_speed(speed: str, cores: int) -> int:
    """Background about 25% of the cores, Normal about 50%, Full all but one; overnight every core."""
    share = {"background": cores // 4, "normal": cores // 2, "full": cores - 1, "overnight": cores}[speed]
    return max(1, share)


def available_memory() -> int | None:
    """Free memory in bytes, or None when it cannot be told."""
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/meminfo", encoding="ascii") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) * 1024
        except OSError:
            return None
    if os.name == "nt":  # pragma: no cover - Windows only
        import ctypes

        class _Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("avail", ctypes.c_ulonglong), ("total_page", ctypes.c_ulonglong),
                        ("avail_page", ctypes.c_ulonglong), ("total_virtual", ctypes.c_ulonglong),
                        ("avail_virtual", ctypes.c_ulonglong), ("avail_ext", ctypes.c_ulonglong)]
        status = _Status()
        status.length = ctypes.sizeof(_Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.avail)
    return None


def _linux_mount(path: Path) -> tuple[str, str] | None:
    """(device, filesystem type) of the mount holding path."""
    best: tuple[int, str, str] | None = None
    try:
        with open("/proc/mounts", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3:
                    continue
                point = parts[1].replace("\\040", " ")
                if str(path) == point or str(path).startswith(point.rstrip("/") + "/"):
                    if best is None or len(point) > best[0]:
                        best = (len(point), parts[0], parts[2])
    except OSError:
        return None
    return (best[1], best[2]) if best else None


def is_network_drive(path: Path) -> bool:
    s = str(path)
    if s.startswith("\\\\") or s.startswith("//"):
        return True
    if os.name == "nt":  # pragma: no cover - Windows only
        import ctypes
        drive = os.path.splitdrive(s)[0] + "\\"
        return bool(drive) and ctypes.windll.kernel32.GetDriveTypeW(drive) == 4  # DRIVE_REMOTE
    if sys.platform.startswith("linux"):
        mount = _linux_mount(path)
        return mount is not None and mount[1] in NETWORK_FILESYSTEMS
    return False


def is_spinning_drive(path: Path) -> bool:
    """True when the folder sits on a rotating disk (Linux only; elsewhere assumed not)."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        dev = os.stat(path).st_dev
        block = Path(f"/sys/dev/block/{os.major(dev)}:{os.minor(dev)}").resolve()
    except OSError:
        return False
    for folder in (block, *block.parents):
        flag = folder / "queue" / "rotational"
        if flag.exists():
            try:
                return flag.read_text().strip() == "1"
            except OSError:
                return False
    return False


def worker_count(speed: str, folder: Path) -> int:
    n = cores_for_speed(speed, os.cpu_count() or 1)
    memory = available_memory()
    if memory is not None:
        n = min(n, max(1, memory // MEMORY_PER_WORKER))
    if is_network_drive(folder) or is_spinning_drive(folder):
        n = min(n, SLOW_DRIVE_WORKERS)
    return n
