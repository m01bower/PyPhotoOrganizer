"""C6 stand-in: pending writes kept in memory over the shared sample library.

Sample data: photos 1-6 wait for tag and rating writes, 19-20 for a date,
42 (a scan) for orientation, 48 (the video) for tags. Photo 6's file is
read-only, so every write of it fails with EXTERNAL_FAILED and it stays
pending. The write_into_files switch is read from the database, as the real module does.
"""
from __future__ import annotations

from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import JobId, Page, PhotoId
from core.filewriter.service import (PendingWrite, PendingWriteSummary, WriteError, WritePreview, WriteRun,
                                     WriteScope)
from core.jobs.service import get_job, list_jobs
from core.shared import fakes, runtime
from core.shared.features import require_feature

MAX_IDS = 10_000
READ_ONLY = {6}
WRITE_JOB = "write_to_files"

_pending: dict[int, dict[str, Any]] = {}      # photo_id -> {"kinds": set, "queued": iso}


def _reset() -> None:
    _pending.clear()
    for pid in range(1, 7):
        _pending[pid] = {"kinds": {"tags", "rating"}, "queued": f"2024-05-0{pid}T10:00:00Z"}
    for pid in (19, 20):
        _pending[pid] = {"kinds": {"date"}, "queued": "2024-05-10T08:00:00Z"}
    _pending[42] = {"kinds": {"orientation"}, "queued": "2024-05-11T08:00:00Z"}
    _pending[48] = {"kinds": {"tags"}, "queued": "2024-05-12T08:00:00Z"}


_reset()
fakes.on_reset(_reset)


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def _check_ids(photo_ids: list[PhotoId] | None, allow_none: bool) -> list[PhotoId] | None:
    if photo_ids is None and allow_none:
        return None
    if not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    return list(dict.fromkeys(photo_ids))


def _by_kind(ids: list[int]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for pid in ids:
        for k in _pending[pid]["kinds"]:
            counts[k] = counts.get(k, 0) + 1
    return dict(sorted(counts.items()))


def _is_video(pid: int) -> bool:
    p = fakes.library().photos.get(pid)
    return bool(p and p.media_kind == "video")


def _live_pending() -> list[int]:
    lib = fakes.library()
    return sorted((pid for pid in _pending if pid in lib.photos), key=lambda p: (_pending[p]["queued"], p))


def get_pending_writes_summary(ctx: RequestContext) -> PendingWriteSummary:
    ids = _live_pending()
    return {"photos": len(ids), "videos": sum(1 for p in ids if _is_video(p)), "by_kind": _by_kind(ids)}


def list_pending_writes(ctx: RequestContext, cursor: str | None = None,
                        page_size: int | None = None) -> Page[PendingWrite]:
    lib = fakes.library()
    rows = [{"photo_id": pid, "file_name": lib.photos[pid].file_name, "media_kind": lib.photos[pid].media_kind,
             "kinds": sorted(_pending[pid]["kinds"]), "queued": _pending[pid]["queued"]} for pid in _live_pending()]
    return _page(rows, cursor, page_size)


def _scope_ids(scope: WriteScope) -> list[int]:
    """The pending photos a scope covers, after checking it."""
    require_feature(runtime.db(), "write_into_files")
    kind = scope.get("kind") if isinstance(scope, dict) else None
    if kind == "pending":
        return _live_pending()
    if kind == "photo_ids":
        ids = _check_ids(scope.get("photo_ids"), allow_none=False) or []
        pending = set(_live_pending())
        return [p for p in ids if p in pending]
    if kind == "filter_id":
        fid = scope.get("filter_id")
        if fid is None:
            raise invalid("filter_id", "a saved filter is needed")
        if fid not in fakes.library().saved_filters:
            raise not_found("saved_filter", fid)
        return _live_pending()   # the stand-in cannot run filters: every pending photo matches
    raise invalid("scope", "kind must be pending, photo_ids or filter_id")


def preview_write_to_files(ctx: RequestContext, scope: WriteScope) -> WritePreview:
    ids = _scope_ids(scope)
    videos = [p for p in ids if _is_video(p)]
    sidecars = [p for p in videos if fakes.library().photos[p].file_name.lower().endswith((".avi", ".mkv", ".webm",
                                                                                           ".mts", ".wmv"))]
    return {"files": len(ids), "videos": len(videos), "sidecars": len(sidecars), "by_kind": _by_kind(ids)}


def _active(ctx: RequestContext, job_type: str) -> None:
    active = [j for j in list_jobs(ctx, job_type=job_type)["items"]
              if j["state"] in ("queued", "running", "paused", "cancelling")]
    if active:
        raise ServiceError(ErrorCode.CONFLICT, "that job is already running", {"job_id": active[0]["job_id"]})


def _write(handle):  # type: ignore[no-untyped-def]
    written, failed = 0, []
    ids = handle.params["photo_ids"]
    for i, pid in enumerate(ids, 1):
        with fakes.lock():
            if pid not in _pending:
                continue
            if pid in READ_ONLY:
                failed.append({"id": pid, "code": str(ErrorCode.EXTERNAL_FAILED),
                               "reason": "the file is read-only"})
                continue
            del _pending[pid]
            written += 1
        if i % 100 == 0:
            handle.progress(i, len(ids))
    handle.progress(len(ids), len(ids))
    return {"changed": written, "failed": failed, "files_total": len(ids), "files_written": written,
            "scope": handle.params["scope"]}


def start_write_to_files(ctx: RequestContext, scope: WriteScope) -> JobId:
    ids = _scope_ids(scope)
    _active(ctx, WRITE_JOB)
    runtime.jobs().register(WRITE_JOB, _write, resumable=True)
    return runtime.jobs().submit(ctx, WRITE_JOB, {"scope": dict(scope), "photo_ids": ids})


def list_write_runs(ctx: RequestContext, cursor: str | None = None,
                    page_size: int | None = None) -> Page[WriteRun]:
    check_page_size(page_size)
    rows = []
    for j in list_jobs(ctx, job_type=WRITE_JOB, page_size=1000)["items"]:
        r = j["result"] or {}
        rows.append({"job_id": j["job_id"], "state": j["state"], "started": j["started"], "finished": j["finished"],
                     "scope": r.get("scope", {"kind": "pending"}), "files_total": r.get("files_total", 0),
                     "files_written": r.get("files_written", 0), "errors": len(r.get("failed", []))})
    return _page(rows, cursor, page_size)


def list_write_errors(ctx: RequestContext, job_id: JobId, cursor: str | None = None,
                      page_size: int | None = None) -> Page[WriteError]:
    job = get_job(ctx, job_id)
    if job["type"] != WRITE_JOB:
        raise not_found("write job", job_id)
    lib = fakes.library()
    rows = [{"photo_id": f["id"], "file_name": lib.photos[f["id"]].file_name if f["id"] in lib.photos else "",
             "code": f["code"], "reason": f["reason"]} for f in (job["result"] or {}).get("failed", [])]
    return _page(rows, cursor, page_size)


# --- Engine-only functions (CC-001): stand-ins do nothing and report nothing left. ---


def run_queue_writes(ctx: RequestContext, photo_ids: list[PhotoId], fields: list[str]) -> BatchResult:
    return {"changed": 0, "failed": []}  # type: ignore[return-value]
