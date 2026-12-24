"""L5 stand-in: export and check-out over the shared sample library.

Starts with two check-outs: 1 (photo 5) back and In review with a date
change that conflicts, and 2 (photo 7) Out. Check-in decides each outcome
from the photo ID (photo_id % 3: 0 unchanged, 1 metadata changed -> In
review, 2 edit settings only -> Accepted). No files are written.
"""
from __future__ import annotations

import copy
import os
import re
from datetime import datetime, timezone
from typing import Any

from core.checkout.service import (CheckInChange, CheckOut, CheckOutStatus, ExportMode, ExportPicture,
                                   ExportPreview, ExportRecord, LastExport)
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, JobId, Page, PhotoId
from core.imports.service import FileId
from core.shared import fakes, runtime
from core.shared.jobs import JobHandle

FORMATS = ("xmp", "aae", "dop", "cos", "on1", "pp3")
NEVER_EXPORTED = ("json", "picasa.ini")
STATUSES = ("Out", "Returned unchanged", "Returned changed", "In review", "Accepted")
MAX_IDS = 10_000


def _start() -> dict[str, Any]:
    return {
        "formats": ["xmp"],
        "check_outs": {
            1: {"photo_id": 5, "status": "In review", "mode": "enriched", "checked_out": "2026-11-20T10:00:00Z",
                "checked_in": "2026-12-01T18:30:00Z", "destination_name": "Lightroom out", "outcome": "metadata_changed",
                "changes": [{"field": "Date", "old": "2019-06-14", "new": "2019-06-15", "conflict": True}]},
            2: {"photo_id": 7, "status": "Out", "mode": "enriched", "checked_out": "2026-11-20T10:00:00Z",
                "checked_in": None, "destination_name": "Lightroom out", "outcome": None, "changes": []},
        },
        "log": [{"export_id": 1, "photo_id": 5, "exported": "2026-11-20T10:00:00Z", "job_id": None,
                 "destination_name": "Lightroom out", "mode": "enriched", "sidecar_format": "xmp"},
                {"export_id": 2, "photo_id": 7, "exported": "2026-11-20T10:00:00Z", "job_id": None,
                 "destination_name": "Lightroom out", "mode": "enriched", "sidecar_format": "xmp"}],
        # CC-061: the folder of each export by its log ID (made up for the first two; never shown)
        "folders": {1: "/media/Photos/Lightroom out", 2: "/media/Photos/Lightroom out"},
        "next": {"check_out": 3, "export": 3},
    }


_state: dict[str, Any] = _start()


def _reset() -> None:
    global _state
    _state = _start()


fakes.on_reset(_reset)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": items[start:start + size], "next_cursor": nxt, "total": len(items)}


def _check_ids(ids: list[int], field: str) -> None:
    if not ids:
        raise invalid(field, "at least one is needed")
    if len(ids) > MAX_IDS:
        raise invalid(field, f"at most {MAX_IDS} per call")


def _check_mode(mode: Any) -> None:
    if mode not in ("enriched", "original"):
        raise invalid("mode", "must be enriched or original")


def _check_formats(formats: Any) -> list[str]:
    if not isinstance(formats, list) or not formats:
        raise invalid("sidecar_formats", "at least one sidecar format is needed")
    for f in formats:
        if f in NEVER_EXPORTED:
            raise invalid("sidecar_formats", f"{f} files are read on import only, never exported")
        if f not in FORMATS:
            raise invalid("sidecar_formats", f"unknown sidecar format {f}")
    return list(dict.fromkeys(formats))


def _check_picture(picture: Any) -> None:
    if picture not in ("edited", "original"):
        raise invalid("picture", "must be edited or original")


def _check_upright(upright: Any) -> None:
    if not isinstance(upright, bool):
        raise invalid("upright", "must be true or false")


def _item(pid: int, mode: str, formats: list[str], picture: str) -> dict[str, Any]:
    p = fakes.library().photos[pid]
    stem = os.path.splitext(p.file_name)[0]
    ext = os.path.splitext(p.file_name)[1].lower()
    sidecars = [{"name": f"{stem}.xmp", "action": "updated" if mode == "enriched" else "copied_unchanged"}]
    if ext in (".tif", ".heic") and mode == "enriched":
        sidecars = []
    edited = bool(p.edits) and picture == "edited"
    return {"photo_id": pid, "image_action": "copy_edited" if edited else
            ("copy_with_metadata" if mode == "enriched" and not sidecars else "copy"),
            "sidecars": sidecars, "warnings": []}


def preview_export(ctx: RequestContext, photo_ids: list[PhotoId], mode: ExportMode = "enriched",
                   sidecar_formats: list[str] | None = None, picture: ExportPicture = "edited",
                   upright: bool = False) -> ExportPreview:
    _check_ids(photo_ids, "photo_ids")
    _check_upright(upright)
    _check_mode(mode)
    _check_picture(picture)
    formats = _check_formats(sidecar_formats) if sidecar_formats is not None else _state["formats"]
    with fakes.lock():
        known = [pid for pid in dict.fromkeys(photo_ids) if pid in fakes.library().photos]
        items = [_item(pid, mode, formats, picture) for pid in known]
    warnings = [f"photo {pid} was not found" for pid in photo_ids if pid not in known]
    # the made-up sidecars were not written by Lightroom, so its catalog note never applies (CC-048)
    images: dict[str, int] = {}
    notes: dict[str, int] = {}
    for i in items:
        images[i["image_action"]] = images.get(i["image_action"], 0) + 1
        for w in i["warnings"]:
            notes[w] = notes.get(w, 0) + 1
    return {"photos": len(items), "files": sum(1 + len(i["sidecars"]) for i in items),
            "warnings": warnings, "sample": items[:50], "images": images,  # type: ignore[typeddict-item]
            "notes": [{"text": t, "photos": n} for t, n in notes.items()]}


def _export_handler(h: JobHandle) -> dict[str, Any]:
    p = h.params
    changed, failed = 0, []
    with fakes.lock():
        for pid in p["photo_ids"]:
            if pid not in fakes.library().photos:
                failed.append({"id": pid, "code": str(ErrorCode.NOT_FOUND), "reason": "photo not found"})
                continue
            eid = _state["next"]["export"]
            _state["next"]["export"] += 1
            _state["log"].append({"export_id": eid, "photo_id": pid, "exported": _now(), "job_id": h.job_id,
                                  "destination_name": p["destination_name"], "mode": p["mode"],
                                  "sidecar_format": p["formats"][0]})
            _state["folders"][eid] = p["destination"]
            if p["check_out"]:
                cid = _state["next"]["check_out"]
                _state["next"]["check_out"] += 1
                _state["check_outs"][cid] = {"photo_id": pid, "status": "Out", "mode": p["mode"],
                                             "checked_out": _now(), "checked_in": None,
                                             "destination_name": p["destination_name"], "outcome": None,
                                             "changes": []}
            changed += 1
    return {"changed": changed, "failed": failed, "files": changed * 2}


def start_export(ctx: RequestContext, photo_ids: list[PhotoId], destination: str,
                 mode: ExportMode = "enriched", check_out: bool = False,
                 sidecar_formats: list[str] | None = None, picture: ExportPicture = "edited",
                 motion: bool = False, upright: bool = False) -> JobId:
    _check_ids(photo_ids, "photo_ids")
    _check_upright(upright)
    if not isinstance(motion, bool):
        raise invalid("motion", "true or false")
    _check_mode(mode)
    _check_picture(picture)
    if not isinstance(destination, str) or not (destination.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", destination)):
        raise invalid("destination", "choose a folder (an absolute place on disk)")
    formats = _check_formats(sidecar_formats) if sidecar_formats is not None else _state["formats"]
    runtime.jobs().register("export_photos", _export_handler)
    return runtime.jobs().submit(ctx, "export_photos", {
        "photo_ids": list(dict.fromkeys(photo_ids)), "mode": mode, "check_out": bool(check_out), "formats": formats,
        "destination_name": os.path.basename(destination.rstrip("/\\")) or destination,
        "destination": os.path.normpath(destination)})


def _check_in_handler(h: JobHandle) -> dict[str, Any]:
    changed, failed = 0, []
    with fakes.lock():
        for cid in h.params["check_out_ids"]:
            c = _state["check_outs"].get(cid)
            if c is None:
                failed.append({"id": cid, "code": str(ErrorCode.NOT_FOUND), "reason": "check-out not found"})
                continue
            if c["status"] != "Out":
                failed.append({"id": cid, "code": str(ErrorCode.CONFLICT), "reason": "it is not checked out"})
                continue
            kind = c["photo_id"] % 3
            c["checked_in"] = _now()
            if kind == 0:
                c.update(status="Returned unchanged", outcome="unchanged")
            elif kind == 1:
                c.update(status="In review", outcome="metadata_changed",
                         changes=[{"field": "Keywords", "old": "Trips|Italy", "new": "Trips|Italy; Sunset",
                                   "conflict": False}])
            else:
                c.update(status="Accepted", outcome="edit_settings_only")
            changed += 1
    return {"changed": changed, "failed": failed}


def start_check_in(ctx: RequestContext, check_out_ids: list[int]) -> JobId:
    _check_ids(check_out_ids, "check_out_ids")
    runtime.jobs().register("check_in", _check_in_handler)
    return runtime.jobs().submit(ctx, "check_in", {"check_out_ids": list(dict.fromkeys(check_out_ids))})


def _shape(cid: int, c: dict[str, Any]) -> CheckOut:
    lib = fakes.library()
    p = lib.photos.get(c["photo_id"]) or lib.vault[c["photo_id"]]
    return {"check_out_id": cid, "photo": fakes.summary(p), "status": c["status"], "mode": c["mode"],
            "checked_out": c["checked_out"], "checked_in": c["checked_in"], "destination_name": c["destination_name"],
            "outcome": c["outcome"], "changes": len(c["changes"]),
            "has_conflict": any(ch["conflict"] for ch in c["changes"])}


def list_check_outs(ctx: RequestContext, status: CheckOutStatus | None = None, photo_id: PhotoId | None = None,
                    cursor: str | None = None, page_size: int | None = None) -> Page[CheckOut]:
    if status is not None and status not in STATUSES:
        raise invalid("status", "unknown check-out status")
    with fakes.lock():
        items = [_shape(cid, c) for cid, c in sorted(_state["check_outs"].items(), reverse=True)
                 if (status is None or c["status"] == status) and (photo_id is None or c["photo_id"] == photo_id)]
    return _page(items, cursor, page_size)


def list_checked_out_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> list[PhotoId]:
    if not isinstance(photo_ids, list) or any(not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise invalid("photo_ids", "a list of photo IDs is needed")
    if len(photo_ids) > 500:
        raise invalid("photo_ids", "at most 500 photos at a time")
    with fakes.lock():
        out = {c["photo_id"] for c in _state["check_outs"].values() if c["status"] == "Out"}
    return [i for i in dict.fromkeys(photo_ids) if i in out]


def _get(cid: int) -> dict[str, Any]:
    c = _state["check_outs"].get(cid)
    if c is None:
        raise not_found("check-out", cid)
    return c


def get_check_out(ctx: RequestContext, check_out_id: int) -> CheckOut:
    with fakes.lock():
        return _shape(check_out_id, _get(check_out_id))


def list_check_in_changes(ctx: RequestContext, check_out_id: int, cursor: str | None = None,
                          page_size: int | None = None) -> Page[CheckInChange]:
    with fakes.lock():
        return _page(copy.deepcopy(_get(check_out_id)["changes"]), cursor, page_size)


def _decide(ids: list[int], new_status: str) -> BatchResult:
    _check_ids(ids, "check_out_ids")
    changed, failed = 0, []
    with fakes.lock():
        for cid in dict.fromkeys(ids):
            c = _state["check_outs"].get(cid)
            if c is None:
                failed.append(Failure(id=cid, code=str(ErrorCode.NOT_FOUND), reason="check-out not found"))
            elif c["status"] != "In review":
                failed.append(Failure(id=cid, code=str(ErrorCode.CONFLICT), reason="it is not waiting in review"))
            else:
                c["status"] = new_status
                changed += 1
    return {"changed": changed, "failed": failed}


def approve_check_in(ctx: RequestContext, check_out_ids: list[int]) -> BatchResult:
    return _decide(check_out_ids, "Accepted")


def reject_check_in(ctx: RequestContext, check_out_ids: list[int]) -> BatchResult:
    return _decide(check_out_ids, "Returned changed")


def list_export_log(ctx: RequestContext, photo_id: PhotoId | None = None, cursor: str | None = None,
                    page_size: int | None = None) -> Page[ExportRecord]:
    with fakes.lock():
        lib = fakes.library()
        items = []
        for r in reversed(_state["log"]):
            if photo_id is not None and r["photo_id"] != photo_id:
                continue
            p = lib.photos.get(r["photo_id"]) or lib.vault.get(r["photo_id"])
            items.append({**r, "file_hash": p.file_hash if p else ""})
    return _page(items, cursor, page_size)


def get_last_export(ctx: RequestContext) -> LastExport | None:
    with fakes.lock():
        if not _state["log"]:
            return None
        last = _state["log"][-1]
        same = {r["photo_id"] for r in _state["log"]
                if (r["job_id"] == last["job_id"] if last["job_id"] is not None else r is last)}
        folder = _state["folders"].get(last["export_id"])
    return {"exported": last["exported"], "destination_name": last["destination_name"], "photos": len(same),
            "folder": folder, "exists": bool(folder) and os.path.isdir(folder or "")}


def get_sidecar_formats(ctx: RequestContext) -> list[str]:
    return list(_state["formats"])


def set_sidecar_formats(ctx: RequestContext, formats: list[str]) -> list[str]:
    _state["formats"] = _check_formats(formats)
    return list(_state["formats"])


def run_keep_edited_versions(ctx: RequestContext, session_id: str) -> BatchResult:
    """Stand-in (CC-093): the made-up imports hold no edited pictures; nothing changes."""
    if not isinstance(session_id, str) or not session_id:
        raise not_found("import session", session_id)
    return {"changed": 0, "failed": []}


def _edited_handler(job: JobHandle) -> dict[str, Any]:
    return {"changed": 0, "failed": []}


def start_find_edited_versions(ctx: RequestContext) -> JobId:
    """Stand-in (CC-093): a job that finds nothing."""
    runtime.jobs().register("find_edited_versions", _edited_handler)
    return runtime.jobs().submit(ctx, "find_edited_versions", {})


def approve_new_version(ctx: RequestContext, file_ids: list[FileId]) -> BatchResult:
    """Stand-in (CC-080): the made-up imports hold no exported copy edited elsewhere, so each file is NOT_FOUND."""
    _check_ids(file_ids, "file_ids")
    return {"changed": 0, "failed": [{"id": f, "code": str(ErrorCode.NOT_FOUND),  # type: ignore[typeddict-item]
                                      "reason": "no exported copy edited in another program"} for f in file_ids]}
