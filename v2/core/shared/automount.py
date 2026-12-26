"""Open a labelled drive of this computer before saying its folder cannot be reached (CC-102, owner 26 Dec 2026).

What: on Linux the desktop mounts a local partition (a Windows partition on the same laptop, a USB disk) under
/media/<user>/<label> or /run/media/<user>/<label> only when something opens it, for example Files. A backup
folder or an archive disk there looks missing until then: Backup said "The backup folder cannot be reached" and
then, once the drive had been opened, backed up fine.
Outcome: ensure(path) does nothing when the folder is there. When it is missing and lies under such a mount
point, it finds the drive by its label (lsblk) and asks the desktop to open it (udisksctl mount -b <device>, as
the person, with no root and no password prompt), then looks again after a short wait. drive_words(path) gives
the plain words to show when it still is not there ("The drive 'Windows-SSD' is not open yet. Open it in Files,
then click Back up now again.").

Safety: nothing is ever unmounted or written; one try per drive a minute, so a drive that is not plugged in is
not asked for on every status poll; the commands run with a short timeout. Tests replace RUN (the command
runner) and SLEEP with fakes, and PYPHOTO_NO_AUTOMOUNT=1 (set for every test in tests/conftest.py) turns the
whole thing off unless a test turns it back on with its fakes in place.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import PurePosixPath

_log = logging.getLogger(__name__)

OFF_ENV = "PYPHOTO_NO_AUTOMOUNT"
TRY_EVERY_S = 60.0
WAITS_S = (0.3, 0.7, 1.0, 1.5)
COMMAND_TIMEOUT_S = 20

_MOUNT_PARENTS = (re.compile(r"^/media/([^/]+)/([^/]+)(?:/|$)"), re.compile(r"^/run/media/([^/]+)/([^/]+)(?:/|$)"))


def _run(argv: list[str]) -> tuple[int, str]:
    """Run a command; (exit code, output). Never through a shell."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=COMMAND_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, str(exc)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


RUN: Callable[[list[str]], tuple[int, str]] = _run
SLEEP: Callable[[float], None] = time.sleep
IS_DIR: Callable[[str], bool] = os.path.isdir

_tried: dict[str, float] = {}
_lock = threading.Lock()


def drive_of(path: str | os.PathLike[str] | None) -> tuple[str, str] | None:
    """(label, mount point) when the path lies under /media/<user>/<label> or /run/media/<user>/<label>."""
    if not path or not sys.platform.startswith("linux"):
        return None
    text = str(PurePosixPath(str(path)))
    for pattern in _MOUNT_PARENTS:
        m = pattern.match(text)
        if m:
            label = m.group(2)
            return label, text[:m.end()].rstrip("/")
    return None


def _device_for(label: str) -> tuple[str | None, str | None]:
    """The block device with this label, and where it is mounted now (None when not mounted)."""
    code, out = RUN(["lsblk", "-J", "-o", "PATH,LABEL,MOUNTPOINT"])
    if code != 0:
        return None, None
    try:
        tree = json.loads(out)
    except ValueError:
        return None, None
    todo = list(tree.get("blockdevices") or [])
    while todo:
        d = todo.pop()
        todo.extend(d.get("children") or [])
        if d.get("label") == label and d.get("path"):
            return str(d["path"]), d.get("mountpoint")
    return None, None


def ensure(path: str | os.PathLike[str] | None) -> bool:
    """True when the folder is there, after opening its drive if it lies on a labelled drive not open yet."""
    if not path:
        return False
    text = str(path)
    if IS_DIR(text):
        return True
    if os.environ.get(OFF_ENV) == "1":
        return False
    found = drive_of(text)
    if found is None:
        return False
    label, mount_point = found
    with _lock:
        last = _tried.get(label)
        now = time.monotonic()
        if last is not None and now - last < TRY_EVERY_S:
            return IS_DIR(text)
        _tried[label] = now
    device, mounted_at = _device_for(label)
    if device is None:
        _log.info("drive %r for %s: no such drive on this computer now", label, text)
        return False
    if mounted_at:
        return IS_DIR(text)                # open already, somewhere else: nothing to wait for
    code, out = RUN(["udisksctl", "mount", "-b", device, "--no-user-interaction"])
    _log.info("opening drive %r (%s) for %s: exit %s %s", label, device, text, code, out.strip()[:200])
    if code != 0:
        return IS_DIR(text)                # refused (it needs a password): the words ask the person to open it
    for wait in WAITS_S:
        if IS_DIR(text):
            return True
        SLEEP(wait)
    return IS_DIR(text)


def drive_words(path: str | os.PathLike[str] | None, then: str = "click Back up now again") -> str | None:
    """The plain words for a folder on a labelled drive that is still not there; None for any other folder."""
    found = drive_of(path)
    if found is None:
        return None
    return f"The drive '{found[0]}' is not open yet. Open it in Files, then {then}."


def forget() -> None:
    """For tests: forget when each drive was last tried."""
    with _lock:
        _tried.clear()
