"""Delete vault stand-in: the vault of the shared sample library.

Photos moved to fakes.library().vault (for example by Delete marked photos)
appear here. Three more deleted photos are added as sample data, one of them
already purged. Erasing only sets the purged time, as the rule says.
"""
from __future__ import annotations

from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Failure, JobId, Page, PhotoId
from core.db.connection import utc_now
from core.shared import fakes, runtime
from core.vault.service import DeletedPhoto, RestoreResult, VaultPurgePreview

MAX_IDS = 10_000
FILE_SIZE = 3_100_000

_records: dict[int, dict[str, Any]] = {}     # photo_id -> deleted_id, deleted, reason, file_size, purged
_next: dict[str, int] = {}


def _reset() -> None:
    _records.clear()
    _next["deleted_id"] = 1
    lib = fakes.library()
    samples = [
        (9001, "IMG_3001.jpg", "2024-03-02T10:00:00", "deleted", None),
        (9002, "IMG_3002.jpg", "2024-03-02T10:01:00", "rejected", None),
        (9003, "IMG_2950.jpg", "2023-11-20T08:00:00", "duplicate", "2024-01-05T09:00:00"),
    ]
    for pid, name, when, reason, purged in samples:
        lib.vault[pid] = fakes.FakePhoto(photo_id=pid, file_name=name, taken=when, precision="time", place=None,
                                         latlon=None, camera="Pixel 7", folder="Phone/DCIM/Camera",
                                         stage="in_vault", file_hash=f"{pid:064x}", date_level=1, date_score=90)
        _add(pid, when, reason, purged)


def _add(pid: int, when: str, reason: str, purged: str | None = None) -> dict[str, Any]:
    rec = {"deleted_id": _next["deleted_id"], "deleted": when, "reason": reason, "file_size": FILE_SIZE,
           "purged": purged}
    _next["deleted_id"] += 1
    _records[pid] = rec
    return rec


_reset()
fakes.on_reset(_reset)


def _sync() -> None:
    """Give a record to photos other stand-ins moved into the vault; drop records of photos gone back."""
    lib = fakes.library()
    for pid, p in lib.vault.items():
        if pid not in _records:
            _add(pid, utc_now(), "red_x" if p.red_x else "deleted")


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def _check_ids(photo_ids: list[PhotoId]) -> None:
    if not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")


def list_deleted_photos(ctx: RequestContext, purged: bool | None = None, cursor: str | None = None,
                        page_size: int | None = None) -> Page[DeletedPhoto]:
    with fakes.lock():
        _sync()
        lib = fakes.library()
        rows = []
        for pid, rec in _records.items():
            if pid not in lib.vault or (purged is not None and (rec["purged"] is not None) != purged):
                continue
            rows.append({"deleted_id": rec["deleted_id"], "photo": fakes.summary(lib.vault[pid]),
                         "deleted": rec["deleted"], "reason": rec["reason"], "file_size": rec["file_size"],
                         "purged": rec["purged"]})
        rows.sort(key=lambda r: (r["deleted"], r["deleted_id"]), reverse=True)
    return _page(rows, cursor, page_size)


def restore_deleted_photos(ctx: RequestContext, photo_ids: list[PhotoId],
                           keep_red_x: bool = False) -> RestoreResult:
    _check_ids(photo_ids)
    changed, failed, waiting = 0, [], 0
    with fakes.lock():
        _sync()
        lib = fakes.library()
        for pid in dict.fromkeys(photo_ids):
            if pid not in lib.vault:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="the photo is not in the vault"))
            elif _records[pid]["purged"]:
                failed.append(Failure(id=pid, code=str(ErrorCode.CONFLICT),
                                      reason="its file was erased and cannot come back"))
            else:
                p = lib.vault.pop(pid)
                if fakes.back_to_waiting(pid)["waiting"]:    # rejected from an import (CC-088)
                    waiting += 1
                else:
                    p.stage, p.red_x = "archived", keep_red_x and p.red_x
                    lib.photos[pid] = p
                del _records[pid]
                changed += 1
    return {"changed": changed, "failed": failed, "waiting": waiting}


def _waiting() -> list[int]:
    lib = fakes.library()
    return [pid for pid, rec in _records.items() if pid in lib.vault and rec["purged"] is None]


def preview_purge_vault(ctx: RequestContext) -> VaultPurgePreview:
    with fakes.lock():
        _sync()
        ids = _waiting()
        return {"files": len(ids), "total_bytes": sum(_records[i]["file_size"] for i in ids),
                "oldest_deleted": min((_records[i]["deleted"] for i in ids), default=None)}


def _purge(handle):  # type: ignore[no-untyped-def]
    changed, freed, failed = 0, 0, []
    with fakes.lock():
        _sync()
        lib = fakes.library()
        ids = handle.params["photo_ids"]
        for pid in (_waiting() if ids is None else ids):
            rec = _records.get(pid)
            if rec is None or pid not in lib.vault:
                failed.append({"id": pid, "code": str(ErrorCode.NOT_FOUND), "reason": "the photo is not in the vault"})
            elif handle.params.get("forget"):
                freed += 0 if rec["purged"] else rec["file_size"]
                del _records[pid]
                del lib.vault[pid]
                changed += 1
            elif rec["purged"] is None:
                rec["purged"] = utc_now()
                changed += 1
                freed += rec["file_size"]
    handle.progress(changed, changed)
    return {"changed": changed, "failed": failed, "bytes_freed": freed}


def _submit(ctx: RequestContext, photo_ids: list[PhotoId] | None, forget: bool = False) -> JobId:
    active = [j for j in runtime.jobs().list_jobs(ctx, job_type="purge_vault")["items"]
              if j["state"] in ("queued", "running", "cancelling")]
    if active:
        raise ServiceError(ErrorCode.CONFLICT, "the vault is already being purged", {"job_id": active[0]["job_id"]})
    runtime.jobs().register("purge_vault", _purge)
    return runtime.jobs().submit(ctx, "purge_vault", {"photo_ids": photo_ids, "forget": forget})


def start_purge_vault(ctx: RequestContext) -> JobId:
    return _submit(ctx, None)


def start_purge_deleted_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> JobId:
    _check_ids(photo_ids)
    return _submit(ctx, list(dict.fromkeys(photo_ids)))


def start_forget_deleted_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> JobId:
    """Stand-in: the photos leave the vault list and the made-up library (CC-041)."""
    _check_ids(photo_ids)
    return _submit(ctx, list(dict.fromkeys(photo_ids)), forget=True)


def run_send_to_vault(ctx: RequestContext, photo_ids: list[PhotoId], reason: str) -> BatchResult:
    """Stand-in: moves sample photos from the library into the vault list."""
    if not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    changed, failed = 0, []
    with fakes.lock():
        lib = fakes.library()
        for pid in dict.fromkeys(photo_ids):
            if pid in lib.vault:
                continue
            p = lib.photos.pop(pid, None)
            if p is None:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
                continue
            p.stage = "in_vault"
            lib.vault[pid] = p
            changed += 1
    return {"changed": changed, "failed": failed}

