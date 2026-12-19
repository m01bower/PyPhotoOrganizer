"""Backup stand-in: a backup folder kept in memory, for the screens and the contract tests.

Choosing a folder (an absolute path that exists) sets it up; Back up now makes a snapshot of the
sample library (48 files) and marks it checked; three older sample snapshots are listed from the
start once a folder is chosen. A folder whose name contains "other library" is another library's
backup (CONFLICT), as the real module answers.
"""
from __future__ import annotations

import os
from pathlib import Path
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from core.backup.service import (BackupEstimate, BackupSettings, BackupSettingsChanges, BackupSnapshot,
                                 BackupStatus, RestoredFile)
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import JobId, Page, RootId
from core.shared import fakes, runtime
from core.shared.places import system_folder_reason

DEFAULTS: dict[str, Any] = {
    "folder": None, "automatic": True, "every_hours": 4, "speed": "background", "keep_all_days": 7,
    "keep_daily_days": 30, "keep_monthly_months": 12, "deleted_grace_days": 30, "full_check_days": 30,
    "remind_after_days": 3,
}
LIMITS = {"every_hours": (1, 168), "keep_all_days": (0, 365), "keep_daily_days": (0, 3650),
          "keep_monthly_months": (0, 1200), "deleted_grace_days": (1, 3650), "full_check_days": (1, 365),
          "remind_after_days": (1, 365)}
FILES, BYTES = 48, 48 * 3_100_000
JOBS = ("backup_database", "backup_check", "backup_restore")

_state: dict[str, Any] = {}


def _reset() -> None:
    _state.clear()
    _state.update(settings=dict(DEFAULTS), snapshots=[], refusal=None, full_check=None, asked=False)


_reset()
fakes.on_reset(_reset)


def _iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _sample_snapshots() -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    out = []
    for gen, days in ((1, 40), (2, 9), (3, 2)):
        made = now - timedelta(days=days)
        out.append({"snapshot_id": f"{made.strftime('%Y%m%dT%H%M%SZ')}-g{gen}-{uuid.uuid4().hex[:8]}", "line": "main",
                    "generation": gen, "made": _iso(made), "files": FILES - 3 + gen, "bytes": BYTES, "checked": True,
                    "full_check": gen == 1, "latest": False, "not_stored": 0})
    return out


def _running() -> tuple[int | None, str | None]:
    row = runtime.db().query_one("SELECT id, type FROM Jobs WHERE type IN (?, ?, ?) AND state IN "
                                 "('queued', 'running', 'cancelling') ORDER BY id DESC LIMIT 1", JOBS)
    if row is None:
        return None, None
    return int(row[0]), {"backup_database": "backup", "backup_check": "check", "backup_restore": "restore"}[row[1]]


def get_backup_status(ctx: RequestContext) -> BackupStatus:
    st = _state["settings"]
    folder = st["folder"]
    job_id, kind = _running()
    mine = [s for s in _state["snapshots"] if s.get("mine")]
    last = mine[-1] if mine else None
    if not folder:
        state, words = "not_set_up", ("Your photos are not backed up yet. Choose where the backup goes under "
                                      "Settings › Backup.")
    elif job_id is not None:
        state, words = "running", "Backing up now…" if last else "The first backup is running…"
    elif _state["refusal"]:
        state, words = "refused", _state["refusal"]["words"]
    elif last is None:
        state, words = "never_run", "No backup yet: the first backup runs in the background and can be interrupted."
    else:
        state, words = "ok", f"Last backup: {last['made'][:16].replace('T', ' ')} · everything checked"
    return {"state": state, "folder": folder, "reachable": bool(folder), "words": words,  # type: ignore[typeddict-item]
            "last_good": last["made"] if last else None, "last_good_snapshot": last["snapshot_id"] if last else None,
            "last_attempt": last["made"] if last else None, "last_outcome": "checked" if last else None,
            "files": FILES if last else 0, "bytes": BYTES if last else 0, "first_backup_done": last is not None,
            "running_job_id": job_id, "running_kind": kind, "last_full_check": _state["full_check"],
            "full_check_due": last is not None and _state["full_check"] is None, "line": "main",
            "days_since_good": 0 if last else None, "remind": not folder and _state["asked"], "problems": [],
            "problem_count": 0, "refusal": _state["refusal"], "warnings": [],
            "folder_asked": bool(folder) or _state["asked"]}


def get_backup_settings(ctx: RequestContext) -> BackupSettings:
    return dict(_state["settings"])  # type: ignore[return-value]


def set_backup_settings(ctx: RequestContext, changes: BackupSettingsChanges) -> BackupSettings:
    if not isinstance(changes, dict):
        raise invalid("changes", "must be an object")
    new = dict(_state["settings"])
    for key, value in changes.items():
        if key == "automatic":
            if not isinstance(value, bool):
                raise invalid(key, "must be true or false")
        elif key == "speed":
            if value not in ("background", "full"):
                raise invalid(key, "must be background or full")
        elif key in LIMITS:
            lo, hi = LIMITS[key]
            if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
                raise invalid(key, f"must be a whole number from {lo} to {hi}")
        else:
            raise invalid(str(key), "is not a backup setting")
        new[key] = value
    _state["settings"] = new
    return dict(new)  # type: ignore[return-value]


def set_backup_folder(ctx: RequestContext, location: str) -> BackupStatus:
    if not isinstance(location, str) or not os.path.isabs(location.strip()):
        raise invalid("location", "choose a folder: the full path of a folder is needed")
    if "other library" in location.lower():
        raise ServiceError(ErrorCode.CONFLICT, "This backup folder holds the backup of another library.",
                           {"reason": "other_library", "library_name": "Other photos"})
    if not os.path.isdir(location.strip()):
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "that folder cannot be found on this computer now",
                           {"field": "location"})
    if _state["settings"]["folder"] != location.strip():
        _state["settings"]["folder"] = location.strip()
        _state["snapshots"] = _sample_snapshots()
    return get_backup_status(ctx)


SAME_DISK = ("This place is on the same disk as your photos. If that disk breaks, the photos and the backup are "
             "lost together. Choose a place on another disk if you can.")
WHY = "Keep a second copy on a different disk, so one broken disk can't lose your photos."


def get_backup_suggestion(ctx: RequestContext) -> Any:
    """The sample answer: a USB disk named Passport is connected."""
    return {"folder": "/media/me/Passport/PyPhotoOrganizer-Backup", "name": "PyPhotoOrganizer-Backup",
            "disk": "/media/me/Passport", "other_disk": True, "free_bytes": 900_000_000_000,
            "words": "Suggested: a folder named PyPhotoOrganizer-Backup on the disk Passport, which is not the disk "
                     "your photos are on.", "why": WHY}


def check_backup_place(ctx: RequestContext, location: str) -> Any:
    """A place whose path names "same disk" is on the library's disk; one that is not absolute, or a system
    or hidden folder, has a problem; "old backup" already holds a backup; /media/<user>/<disk> is a whole disk."""
    out = {"folder": location if isinstance(location, str) else "", "exists": False, "same_disk": False,
           "warning": None, "problem": None, "free_bytes": None, "backup_here": False, "whole_disk": False}
    if not isinstance(location, str) or not os.path.isabs(location.strip()):
        out["problem"] = "Choose a folder: the full path of a folder is needed"
        return out
    location = location.strip().rstrip("/") or "/"
    if (why := system_folder_reason(location)) is not None:
        out["problem"] = why
        return out
    if "old backup" in location.lower():
        out["backup_here"] = True
    elif len(Path(location).parts) == 4 and location.startswith("/media/"):
        out.update(whole_disk=True, folder=location + "/PyPhotoOrganizer-Backup",
                   warning="You picked the whole disk. Backups need a folder of their own: the app can make the "
                           "folder PyPhotoOrganizer-Backup here, or choose a folder on the disk.")
        location = out["folder"]
    out["folder"] = location
    out["exists"] = os.path.isdir(location)
    if "same disk" in location.lower():
        out.update(same_disk=True, warning=SAME_DISK)
    return out


def set_backup_place(ctx: RequestContext, location: str, same_disk_ok: bool = False,
                     make_folder: bool = False) -> BackupStatus:
    if not isinstance(same_disk_ok, bool):
        raise invalid("same_disk_ok", "must be true or false")
    if not isinstance(make_folder, bool):
        raise invalid("make_folder", "must be true or false")
    c = check_backup_place(ctx, location)
    if c["problem"]:
        raise ServiceError(ErrorCode.INVALID_INPUT, c["problem"], {"field": "location"})
    if c["whole_disk"] and not make_folder:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, c["warning"], {"needs": "make_folder", "folder": c["folder"]})
    if c["same_disk"] and not same_disk_ok:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, SAME_DISK, {"needs": "confirm_same_disk",
                                                                      "folder": c["folder"]})
    if "other library" in location.lower():
        return set_backup_folder(ctx, location)
    _state["asked"] = True
    if _state["settings"]["folder"] != c["folder"]:
        _state["settings"]["folder"] = c["folder"]
        _state["snapshots"] = _sample_snapshots()
    return get_backup_status(ctx)


def set_backup_later(ctx: RequestContext) -> BackupStatus:
    _state["asked"] = True
    return get_backup_status(ctx)


def _need_folder() -> None:
    if not _state["settings"]["folder"]:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "There is no backup folder yet. Choose where your backup "
                           "goes under Settings › Backup", {"reason": "no_backup_folder"})


def preview_backup(ctx: RequestContext) -> BackupEstimate:
    _need_folder()
    done = any(s.get("mine") for s in _state["snapshots"])
    copy = 0 if done else BYTES
    return {"files_total": FILES, "bytes_total": BYTES, "files_to_copy": 0 if done else FILES, "bytes_to_copy": copy,
            "seconds": 0 if done else 4, "free_bytes": 500_000_000_000, "fits": True,
            "words": "Nothing new to copy." if done else "About 148.8 MB to copy (48 files), about a minute at "
                                                         "background speed."}


def _submit(ctx: RequestContext, job_type: str, handler: Any, params: dict[str, Any]) -> JobId:
    if _running()[0] is not None:
        raise ServiceError(ErrorCode.CONFLICT, "a backup is already running")
    runtime.jobs().register(job_type, handler)
    return runtime.jobs().submit(ctx, job_type, params)


def _backup_job(handle: Any) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    gen = len(_state["snapshots"]) + 1
    sid = f"{now.strftime('%Y%m%dT%H%M%SZ')}-g{gen}-{uuid.uuid4().hex[:8]}"
    _state["snapshots"].append({"snapshot_id": sid, "line": "main", "generation": gen, "made": _iso(now),
                                "files": FILES, "bytes": BYTES, "checked": True, "full_check": False,
                                "latest": True, "not_stored": 0, "mine": True})
    return {"outcome": "checked", "snapshot_id": sid, "files_copied": FILES, "bytes_copied": BYTES,
            "files_checked": 20, "problems": 0, "changed": FILES, "failed": []}


def start_backup_now(ctx: RequestContext) -> JobId:
    _need_folder()
    return _submit(ctx, "backup_database", _backup_job, {})


def _check_job(handle: Any) -> dict[str, Any]:
    _state["full_check"] = _iso(datetime.now(timezone.utc))
    return {"outcome": "checked", "files_checked": FILES, "repaired": 0, "damaged": 0, "changed": 0, "failed": []}


def start_backup_check(ctx: RequestContext) -> JobId:
    _need_folder()
    return _submit(ctx, "backup_check", _check_job, {})


def list_backup_snapshots(ctx: RequestContext, cursor: str | None = None,
                          page_size: int | None = None) -> Page[BackupSnapshot]:
    _need_folder()
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    items = sorted(_state["snapshots"], key=lambda s: s["made"], reverse=True)
    out = [{k: v for k, v in s.items() if k != "mine"} for s in items]
    for i, s in enumerate(out):
        s["latest"] = i == 0
    chunk = out[start:start + size]
    return {"items": chunk, "next_cursor": encode_cursor({"i": start + size}) if start + size < len(out) else "",  # type: ignore[typeddict-item]
            "total": len(out)}


def start_restore(ctx: RequestContext, snapshot_id: str, location: str) -> JobId:
    _need_folder()
    if not isinstance(location, str) or not os.path.isabs(location.strip()):
        raise invalid("location", "choose a folder: the full path of a folder is needed")
    if os.path.isdir(location) and os.listdir(location):
        raise invalid("location", "choose an empty folder: a restore never writes over anything")
    if not any(s["snapshot_id"] == snapshot_id for s in _state["snapshots"]):
        raise ServiceError(ErrorCode.NOT_FOUND, f"snapshot {snapshot_id} was not found",
                           {"kind": "snapshot", "id": snapshot_id})

    def job(handle: Any) -> dict[str, Any]:
        return {"folder": location, "database": os.path.join(location, "database", "library.db"),
                "files_restored": FILES, "files_failed": 0, "renamed": [], "integrity": True, "counts_match": True,
                "hashes_match": True, "photos": FILES, "albums": 6, "changed": FILES, "failed": [],
                "words": f"Restored {FILES} files and the database. Every file's checksum matches, and the database "
                         f"opened with {FILES} photos and 6 albums, as backed up."}
    return _submit(ctx, "backup_restore", job, {"snapshot_id": snapshot_id, "location": location})


def restore_file_from_backup(ctx: RequestContext, root_id: RootId, relative_path: str) -> RestoredFile:
    if isinstance(root_id, bool) or not isinstance(root_id, int):
        raise invalid("root_id", "must be a storage root ID")
    from core.shared import storage
    storage.check_relative_path(relative_path)
    raise ServiceError(ErrorCode.CONFLICT, "this file matches its record: there is nothing to restore")


def create_backup_line(ctx: RequestContext) -> BackupStatus:
    _need_folder()
    if not _state["refusal"]:
        raise ServiceError(ErrorCode.CONFLICT, "there is no refusal that a separate line answers")
    _state["refusal"] = None
    return get_backup_status(ctx)


_LIBRARY_ID = uuid.uuid4().hex


def run_get_library_id(ctx: RequestContext) -> str:
    """Stand-in: one made-up library ID for this run (CC-080)."""
    return _LIBRARY_ID
