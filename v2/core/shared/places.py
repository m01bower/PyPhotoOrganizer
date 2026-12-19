"""Folders the app must never use: system and hidden folders (CC-078).

Why: the Linux folder picker can hand back the highlighted subfolder instead of the folder the
operator is in; on a Windows disk "$Windows.~WS" sorts first, and a backup went there. Every
folder choice (Setup's folders, the database's folder, backup, watched folders, import sources,
exports) is refused, with a plain reason, when it is or lies inside:

- a hidden or system folder anywhere in the path: a part that starts with "$" or "." ($Windows.~WS,
  $Recycle.Bin, .Trash-1000, .config) or is "System Volume Information";
- a Windows system folder at the top of a disk: Windows, Program Files…, ProgramData, Recovery;
- a Linux or Mac system folder: /, /bin, /boot, /dev, /etc, /lib…, /proc, /sbin, /sys, /usr, /var,
  /System, /Library, /private, or exactly /home, /media, /mnt, /run, /Volumes, /Users.

The screens hold the same rule (src/components/folderRules.ts, used by FolderChooser.tsx) to say so before calling.
"""
from __future__ import annotations

import os
import re
from pathlib import PurePosixPath, PureWindowsPath

_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_UNIX_SYSTEM = ("bin", "boot", "dev", "etc", "lib", "lib32", "lib64", "libx32", "proc", "sbin", "sys", "usr",
                "var", "System", "Library", "private", "cores", "snap")
_UNIX_EXACT = ("", "home", "media", "mnt", "run", "Volumes", "Users", "opt", "srv", "root", "tmp")
_WINDOWS_TOP = ("windows", "programdata", "recovery", "boot", "perflogs")
_MOUNT_PARENTS = (("media",), ("run", "media"), ("mnt",), ("Volumes",))

HIDDEN = ("{part} is a hidden or system folder ({kind}); the folder picker may have chosen it by mistake. "
          "Choose a folder of your own, such as one at the top of the disk.")
SYSTEM = ("{folder} is a system folder; the computer's own files are kept there. Choose a folder of your "
          "own, such as one at the top of the disk.")


def _parts(text: str) -> tuple[bool, list[str]]:
    if _DRIVE.match(text) or text.startswith("\\\\"):
        p = PureWindowsPath(text)
        return True, [x for x in p.parts[1:] if x not in ("", "\\")]
    return False, [x for x in PurePosixPath(text).parts if x != "/"]


def _disk_top_index(windows: bool, parts: list[str]) -> int | None:
    """The index of the first part below the top of a disk, when the path shows where that is."""
    if windows:
        return 0
    for parent in _MOUNT_PARENTS:
        n = len(parent)
        if tuple(parts[:n]) == parent:
            # /Volumes/<disk>, /mnt/<disk>; /media/<user>/<disk>, /run/media/<user>/<disk>
            return n + (1 if parent[-1] == "media" else 0) + 1
    return None


def system_folder_reason(text: str) -> str | None:
    """Why this folder cannot be used, in plain words, or None when it can."""
    if not isinstance(text, str) or not text.strip():
        return None
    t = text.strip().rstrip("/\\") or "/"
    windows, parts = _parts(t)
    for part in parts:
        if part.startswith("$"):
            return HIDDEN.format(part=f'"{part}"', kind="Windows keeps its own files in folders starting with $")
        if part.startswith(".") and part not in (".", ".."):
            return HIDDEN.format(part=f'"{part}"', kind="folders starting with a dot are hidden")
        if part.lower() == "system volume information":
            return HIDDEN.format(part=f'"{part}"', kind="Windows keeps its own files there")
    top = _disk_top_index(windows, parts)
    if top is not None and len(parts) > top:
        name = parts[top].lower()
        if name in _WINDOWS_TOP or name.startswith("program files"):
            return SYSTEM.format(folder=f'"{parts[top]}"')
    if not windows:
        if not parts or (len(parts) == 1 and parts[0] in _UNIX_EXACT):
            return SYSTEM.format(folder=f'"{t}"')
        if parts[0] in _UNIX_SYSTEM:
            return SYSTEM.format(folder=f'"/{parts[0]}"')
    return None


def is_whole_disk(path: "str | os.PathLike[str]") -> bool:
    """A whole disk, not a folder of its own: a drive's top (a mount point, or C:\\), or the home folder.

    The app makes a folder there only when asked (CC-078): a backup or a vault never goes loose on a disk.
    """
    p = os.path.normpath(os.fspath(path))
    if _DRIVE.match(p + "\\") and len(p.rstrip("\\/")) <= 2:
        return True
    try:
        if os.path.ismount(p):
            return True
        return os.path.realpath(p) == os.path.realpath(os.path.expanduser("~"))
    except OSError:
        return False
