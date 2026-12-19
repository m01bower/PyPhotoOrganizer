"""Where the backup goes, asked in plain words (CC-077): "Where should your backup go?".

What: get_suggestion() finds a place on a DIFFERENT disk than the library (a folder named
PyPhotoOrganizer-Backup at the top of the connected disk with the most room); check() says whether a
place can be used and whether it is on the same disk as the library; choose() makes the folder when it
is not there yet, asks for a yes when it is on the library's own disk, and makes it the backup folder;
later() remembers the operator chose Later, so the main window reminds them until a folder is chosen.
Why: a backup must never fail because no folder was chosen yet; the window asks right there.
Outcome: the "library's disk" is every disk an archive folder (photos, videos, prior revisions, delete
vault) or the database is on. Disks are told apart by their device number.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any

from core.backup import _api, _layout
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import runtime, storage
from core.shared.places import is_whole_disk

FOLDER_NAME = "PyPhotoOrganizer-Backup"
SAME_DISK = ("This place is on the same disk as your photos. If that disk breaks, the photos and the backup are "
             "lost together. Choose a place on another disk if you can.")
WHY = "Keep a second copy on a different disk, so one broken disk can't lose your photos."
LIBRARY_KINDS = ("archive", "video", "prior_revision", "delete_vault")


def _existing_above(path: Path) -> Path | None:
    for p in (path, *path.parents):
        try:
            if p.is_dir():
                return p
            if p.exists():
                return None
        except OSError:
            return None
    return None


def device(path: Path) -> int | None:
    """The disk a place is on (its nearest folder that is there); None when nothing above it is there."""
    above = _existing_above(path)
    if above is None:
        return None
    try:
        return os.stat(above).st_dev
    except OSError:
        return None


def _free(path: Path) -> int | None:
    above = _existing_above(path)
    try:
        return int(shutil.disk_usage(above).free) if above is not None else None
    except OSError:
        return None


def library_disks() -> set[int]:
    """The disks the library is on: each archive folder located here, and the database's folder."""
    places = [Path(runtime.db().path).resolve().parent]
    places += [Path(r[0]) for r in runtime.db().query(
        "SELECT l.path FROM RootLocations l JOIN StorageRoots r ON r.id = l.root_id WHERE l.machine_id = ? "
        f"AND r.status != 'retired' AND r.kind IN ({','.join('?' * len(LIBRARY_KINDS))})",
        (storage.machine_id(), *LIBRARY_KINDS))]
    return {d for d in (device(p) for p in places) if d is not None}


def _other_system(point: Path) -> bool:
    return (point / "Windows" / "System32").is_dir() or (point / "pagefile.sys").exists() \
        or (point / "hiberfil.sys").exists()


def disk_tops() -> list[Path]:
    """The top folder of each disk or share plugged in or connected here (not the computer's own disk)."""
    tops: list[Path] = []
    if os.name == "nt":  # pragma: no cover - Windows only
        tops = [Path(f"{d}:\\") for d in "DEFGHIJKLMNOPQRSTUVWXYZ"]
    elif sys.platform == "darwin":  # pragma: no cover - macOS only
        tops = [p for p in Path("/Volumes").glob("*") if not p.is_symlink()]
    else:
        user = Path.home().name
        for parent in (Path("/media") / user, Path("/run/media") / user, Path("/mnt")):
            try:
                tops += sorted(p for p in parent.iterdir() if p.is_dir())
            except OSError:
                pass
    out = []
    for t in tops:
        try:
            if t.is_dir() and os.access(t, os.W_OK | os.X_OK) and not _other_system(t):
                out.append(t)
        except OSError:
            continue
    return out


def get_suggestion(ctx: RequestContext) -> dict[str, Any]:
    mine = library_disks()
    best: tuple[int, Path] | None = None
    for top in disk_tops():
        dev = device(top)
        if dev is None or dev in mine:
            continue
        free = _free(top) or 0
        if best is None or free > best[0]:
            best = (free, top)
    if best is None:
        return {"folder": None, "name": FOLDER_NAME, "disk": None, "other_disk": False, "free_bytes": None, "why": WHY,
                "words": "No other disk is connected now. Plug in a USB disk (or connect to your home server), "
                         "then choose it, or choose Later."}
    return {"folder": str(best[1] / FOLDER_NAME), "name": FOLDER_NAME, "disk": str(best[1]), "other_disk": True, "free_bytes": best[0], "why": WHY,
            "words": f"Suggested: a folder named {FOLDER_NAME} on the disk {best[1].name or best[1]}, which is not "
                     "the disk your photos are on."}


WHOLE_DISK = ("You picked the whole disk. Backups need a folder of their own: the app can make the folder "
              f"{FOLDER_NAME} here, or choose a folder on the disk.")


def is_backup(path: Path) -> bool:
    """A backup is already there: in the folder itself, or in its "PyPhotoOrganizer Backup" (the old layout)."""
    return (path / "BACKUP.json").is_file() or (path / _layout.FOLDER_NAME / "BACKUP.json").is_file()


def check(ctx: RequestContext, location: Any) -> dict[str, Any]:
    """CC-078: the folder picked is the backup folder, as it is. Only a whole disk (a drive's top, or the
    home folder) is not: then folder is <disk>/PyPhotoOrganizer-Backup, made only with make_folder."""
    out: dict[str, Any] = {"folder": location if isinstance(location, str) else "", "exists": False,
                           "same_disk": False, "warning": None, "problem": None, "free_bytes": None,
                           "backup_here": False, "whole_disk": False}
    try:
        path = _api._check_place(location, "location")
        if is_backup(path):
            out["backup_here"] = True                # an existing backup: used as it is
        elif is_whole_disk(path):
            out["whole_disk"], out["warning"] = True, WHOLE_DISK
            out["folder"] = str(path / FOLDER_NAME)
            path = _api._check_place(out["folder"], "location")
    except ServiceError as exc:
        out["problem"] = exc.message[:1].upper() + exc.message[1:]
        return out
    out["folder"] = str(path)
    out["exists"] = path.is_dir()
    if not out["exists"] and not path.parent.is_dir():
        out["problem"] = (f"The folder {path.parent} isn't there. Choose a folder that is there, or make it in "
                          "the folder picker first.")
        return out
    above = _existing_above(path)
    if above is None:
        out["problem"] = "That place can't be reached on this computer now. Connect the disk or server first."
        return out
    if not os.access(above, os.W_OK | os.X_OK):
        out["problem"] = "This computer can't write there. Choose another place."
        return out
    out["free_bytes"] = _free(path)
    dev = device(path)
    if dev is not None and dev in library_disks():
        out["same_disk"] = True
        out["warning"] = f"{out['warning']} {SAME_DISK}" if out["warning"] else SAME_DISK
    return out


def choose(ctx: RequestContext, location: Any, same_disk_ok: Any, make_folder: Any = False) -> dict[str, Any]:
    for field, value in (("same_disk_ok", same_disk_ok), ("make_folder", make_folder)):
        if not isinstance(value, bool):
            raise ServiceError(ErrorCode.INVALID_INPUT, f"{field} must be true or false", {"field": field})
    c = check(ctx, location)
    if c["problem"]:
        raise ServiceError(ErrorCode.INVALID_INPUT, c["problem"], {"field": "location"})
    if c["whole_disk"] and not make_folder:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, WHOLE_DISK, {"needs": "make_folder", "folder": c["folder"]})
    if c["same_disk"] and not same_disk_ok:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, SAME_DISK, {"needs": "confirm_same_disk",
                                                                      "folder": c["folder"]})
    path = Path(c["folder"])
    made = not path.is_dir()
    if made:
        try:
            path.mkdir()                             # exactly one folder: the one named, never one above it
        except OSError as exc:
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the folder could not be made there: {exc.strerror or exc}",
                               {"field": "location"}) from exc
    try:
        status = _api.set_folder(ctx, str(path))
    except ServiceError:
        if made:                                     # nothing chosen: take away the folder made, if still empty
            try:
                path.rmdir()
            except OSError:
                pass
        raise
    _api.journal().put("folder_asked", True)
    return status


def later(ctx: RequestContext) -> dict[str, Any]:
    _api.journal().put("folder_asked", True)
    return _api.get_status(ctx)
