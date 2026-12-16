"""C16 stand-in: the underwater fix served from the shared sample library.

Follows every rule in service.py (feature switch, model first, touched-up
photos keep their settings, unchanged values not counted, per-photo failures)
but keeps its own state in memory. Sample data: photos 19-32 are recognised
as underwater, in two dives (19-25 and 26-32); photo 22 needs a check. The
depth model starts not downloaded. It does not add the instruction to the
edits stand-in, so core.edits does not see it here.
"""
from __future__ import annotations

import copy
import io
from datetime import datetime
from typing import Any

from PIL import Image

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, ImageSize, JobId, Page, PhotoId
from core.shared import fakes, features, runtime
from core.underwater.service import (DepthMap, Dive, TouchupResult, Touchups, TouchupsChange, UnderwaterCheck,
                                     UnderwaterFix, UnderwaterFixResult, UnderwaterModel)

MAX_IDS = 10_000
MODEL_BYTES = 99_200_000
RANGES = {"depth": (0, 100), "strength": (0, 100), "warmth": (-100, 100), "tint": (-100, 100),
          "brightness": (-100, 100), "contrast": (-100, 100), "saturation": (-100, 100)}
SIZES = {"screen": (1280, 853), "medium": (640, 427), "large": (960, 640)}
RECOGNISED = range(19, 33)

_state: dict[int, dict[str, Any]] = {}
_model: dict[str, Any] = {}
_settings: dict[str, int] = {}


def _measure(pid: int, recognised: bool) -> Touchups:
    return {"water_type": "blue_ocean" if recognised else "green_lake", "depth": 45 + pid % 10, "strength": 100,
            "warmth": 0, "tint": 0, "brightness": 0, "contrast": 0, "saturation": 0}


def _reset() -> None:
    _state.clear()
    for pid in RECOGNISED:
        _state[pid] = {"on": False, "recognised": True, "measured": _measure(pid, True), "touchups": None,
                       "touched": False, "needs_check": pid == 22,
                       "reason": "Mostly open water: the distance is a guess" if pid == 22 else None,
                       "depth_ready": False}
    _model.clear()
    _model.update(downloaded=False, job_id=None)
    _settings.clear()
    _settings["gap"] = 45


_reset()
fakes.on_reset(_reset)


def _need_feature() -> None:
    features.require_feature(runtime.db(), "underwater_fix")


def _check_ids(photo_ids: list[PhotoId]) -> None:
    if not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")


def _st(pid: int) -> dict[str, Any]:
    if pid not in _state:
        _state[pid] = {"on": False, "recognised": False, "measured": None, "touchups": None, "touched": False,
                       "needs_check": False, "reason": None, "depth_ready": False}
    return _state[pid]


def _taken(pid: int) -> datetime | None:
    t = fakes.library().photos[pid].taken
    return datetime.fromisoformat(t) if t and "T" in t else None


def _dives() -> list[list[int]]:
    lib = fakes.library()
    ids = [p for p, s in _state.items() if s["recognised"] and p in lib.photos and _taken(p)]
    ids.sort(key=lambda p: (_taken(p), p))
    dives: list[list[int]] = []
    for pid in ids:
        if dives and (_taken(pid) - _taken(dives[-1][-1])).total_seconds() <= _settings["gap"] * 60:  # type: ignore[operator]
            dives[-1].append(pid)
        else:
            dives.append([pid])
    return dives


def _dive_of(pid: int) -> list[int]:
    for d in _dives():
        if pid in d:
            return d
    return [pid]


def _model_shape(ctx: RequestContext) -> UnderwaterModel:
    job_id = _model["job_id"]
    if job_id is not None and runtime.jobs().get_job(ctx, job_id)["state"] not in ("queued", "running", "paused"):
        job_id = None
    return {"downloaded": _model["downloaded"], "name": "Depth Anything V2 Small", "licence": "Apache-2.0",
            "size_bytes": MODEL_BYTES, "download_job_id": job_id}


def get_underwater_model(ctx: RequestContext) -> UnderwaterModel:
    _need_feature()
    return _model_shape(ctx)


def start_underwater_model_download(ctx: RequestContext) -> JobId:
    _need_feature()
    m = _model_shape(ctx)
    if m["downloaded"] or m["download_job_id"] is not None:
        raise ServiceError(ErrorCode.CONFLICT, "the depth model is already downloaded or downloading")

    def handler(job):  # type: ignore[no-untyped-def]
        for i in range(1, 5):
            job.progress(MODEL_BYTES * i // 4, MODEL_BYTES, "Downloading the depth model")
        _model["downloaded"] = True
        return {"size_bytes": MODEL_BYTES}

    runtime.jobs().register("underwater_model_download", handler)
    _model["job_id"] = runtime.jobs().submit(ctx, "underwater_model_download", {})
    return _model["job_id"]


def get_dive(ctx: RequestContext, photo_id: PhotoId) -> Dive:
    _need_feature()
    fakes.get_photo(photo_id)
    ids = _dive_of(photo_id)
    taken = [fakes.library().photos[p].taken for p in ids]
    return {"dive_key": f"dive-{ids[0]}", "photo_ids": ids, "first_taken": taken[0], "last_taken": taken[-1],
            "gap_minutes": _settings["gap"]}


def get_dive_gap(ctx: RequestContext) -> int:
    _need_feature()
    return _settings["gap"]


def set_dive_gap(ctx: RequestContext, minutes: int) -> int:
    _need_feature()
    if not isinstance(minutes, int) or isinstance(minutes, bool) or not 5 <= minutes <= 720:
        raise invalid("minutes", "must be 5 to 720")
    _settings["gap"] = minutes
    return minutes


def _fix_shape(pid: int) -> UnderwaterFix:
    s = _st(pid)
    dive = _dive_of(pid) if s["recognised"] else None
    return {"photo_id": pid, "on": s["on"], "recognised": s["recognised"], "measured": copy.deepcopy(s["measured"]),
            "touchups": copy.deepcopy(s["touchups"]) if s["on"] else None,
            "touched_by_operator": s["touched"], "needs_check": s["needs_check"], "check_reason": s["reason"],
            "dive_key": f"dive-{dive[0]}" if dive else None, "depth_map_ready": s["depth_ready"]}


def get_underwater_fix(ctx: RequestContext, photo_id: PhotoId) -> UnderwaterFix:
    _need_feature()
    fakes.get_photo(photo_id)
    return _fix_shape(photo_id)


def _batch(photo_ids: list[PhotoId], change) -> tuple[int, list[Failure]]:  # type: ignore[no-untyped-def]
    _check_ids(photo_ids)
    changed, failed = 0, []
    with fakes.lock():
        for pid in dict.fromkeys(photo_ids):
            p = fakes.library().photos.get(pid)
            if p is None:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
                continue
            outcome = change(p, _st(pid))
            if isinstance(outcome, tuple):
                failed.append(Failure(id=pid, code=str(outcome[0]), reason=outcome[1]))
            elif outcome:
                changed += 1
    return changed, failed


def add_underwater_fix(ctx: RequestContext, photo_ids: list[PhotoId]) -> UnderwaterFixResult:
    _need_feature()
    _check_ids(photo_ids)
    if not _model["downloaded"]:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "download the depth model first", {"model": "missing"})
    missing: list[int] = []

    def change(p, s):  # type: ignore[no-untyped-def]
        if p.media_kind == "video":
            return (ErrorCode.INVALID_INPUT, "videos cannot have the underwater fix")
        if s["on"]:
            return False
        if s["measured"] is None:
            s["measured"] = _measure(p.photo_id, s["recognised"])
        s["on"], s["touchups"] = True, copy.deepcopy(s["measured"])
        p.thumbnail_version += 1
        if not s["depth_ready"]:
            missing.append(p.photo_id)
        return True

    changed, failed = _batch(photo_ids, change)
    job_id = None
    if missing:
        def handler(job):  # type: ignore[no-untyped-def]
            ids = job.params["photo_ids"]
            for n, pid in enumerate(ids, 1):
                _st(pid)["depth_ready"] = True
                job.progress(n, len(ids), "Working out depth maps")
            return {"changed": len(ids), "failed": []}
        runtime.jobs().register("underwater_fix", handler, resumable=True)
        job_id = runtime.jobs().submit(ctx, "underwater_fix", {"photo_ids": missing})
    return {"changed": changed, "failed": failed, "job_id": job_id}


def _check_touchups(touchups: Any) -> dict[str, Any]:
    if not isinstance(touchups, dict) or not touchups:
        raise invalid("touchups", "at least one touch-up is needed")
    for k, v in touchups.items():
        if k == "water_type":
            if v not in ("blue_ocean", "green_lake"):
                raise invalid("water_type", "must be blue_ocean or green_lake")
        elif k in RANGES:
            lo, hi = RANGES[k]
            if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
                raise invalid(k, f"must be {lo} to {hi}")
        else:
            raise invalid(k, "unknown touch-up")
    return dict(touchups)


def _apply_touchups(photo_ids: list[PhotoId], values: dict[str, Any], single: bool) -> TouchupResult:
    kept = 0

    def change(p, s):  # type: ignore[no-untyped-def]
        nonlocal kept
        if not s["on"]:
            return (ErrorCode.CONFLICT, "the underwater fix is not on this photo")
        if s["touched"] and not single:
            kept += 1
            return False
        new = {**s["touchups"], **values}
        if single:
            s["touched"] = True
        if new == s["touchups"]:
            return False
        s["touchups"] = new
        p.thumbnail_version += 1
        return True

    changed, failed = _batch(photo_ids, change)
    return {"changed": changed, "failed": failed, "kept_own": kept}


def set_underwater_touchups(ctx: RequestContext, photo_ids: list[PhotoId],
                            touchups: TouchupsChange) -> TouchupResult:
    _need_feature()
    _check_ids(photo_ids)
    values = _check_touchups(touchups)
    return _apply_touchups(photo_ids, values, single=len(set(photo_ids)) == 1)


def set_underwater_touchups_for_dive(ctx: RequestContext, photo_id: PhotoId) -> TouchupResult:
    _need_feature()
    fakes.get_photo(photo_id)
    s = _st(photo_id)
    if not s["on"]:
        raise ServiceError(ErrorCode.CONFLICT, "the underwater fix is not on this photo", {"photo_id": photo_id})
    others = [p for p in _dive_of(photo_id) if p != photo_id and _st(p)["on"]]
    if not others:
        return {"changed": 0, "failed": [], "kept_own": 0}
    return _apply_touchups(others, dict(s["touchups"]), single=False)


def restore_underwater_touchups(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    _need_feature()

    def change(p, s):  # type: ignore[no-untyped-def]
        if not s["on"]:
            return (ErrorCode.CONFLICT, "the underwater fix is not on this photo")
        was_touched, s["touched"] = s["touched"], False
        if s["touchups"] == s["measured"]:
            return was_touched
        s["touchups"] = copy.deepcopy(s["measured"])
        p.thumbnail_version += 1
        return True

    changed, failed = _batch(photo_ids, change)
    return {"changed": changed, "failed": failed}


def remove_underwater_fix(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    _need_feature()

    def change(p, s):  # type: ignore[no-untyped-def]
        if not s["on"]:
            return False
        s["on"], s["touchups"], s["touched"] = False, None, False
        p.thumbnail_version += 1
        return True

    changed, failed = _batch(photo_ids, change)
    return {"changed": changed, "failed": failed}


def get_depth_map(ctx: RequestContext, photo_id: PhotoId, size: ImageSize = "screen") -> DepthMap:
    _need_feature()
    fakes.get_photo(photo_id)
    if size not in SIZES:
        raise invalid("size", "must be screen, medium or large")
    if not _model["downloaded"]:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "download the depth model first", {"model": "missing"})
    if not _st(photo_id)["depth_ready"]:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "this photo's depth map has not been worked out yet",
                           {"photo_id": photo_id})
    w, h = SIZES[size]
    img = Image.linear_gradient("L").resize((w, h)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return {"data": buf.getvalue(), "media_type": "image/jpeg", "width": w, "height": h, "near": 0.0, "far": 1.0}


def list_underwater_checks(ctx: RequestContext, cursor: str | None = None,
                           page_size: int | None = None) -> Page[UnderwaterCheck]:
    _need_feature()
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    lib = fakes.library()
    rows: list[UnderwaterCheck] = [{"photo": fakes.summary(lib.photos[pid]), "reason": s["reason"] or ""}
                                   for pid, s in sorted(_state.items()) if s["needs_check"] and pid in lib.photos]
    rows.sort(key=lambda r: (r["photo"]["taken"]["value"] if r["photo"]["taken"] else "", r["photo"]["photo_id"]))
    nxt = encode_cursor({"i": start + size}) if start + size < len(rows) else ""
    return {"items": rows[start:start + size], "next_cursor": nxt, "total": len(rows)}


def approve_underwater_checks(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    _need_feature()

    def change(p, s):  # type: ignore[no-untyped-def]
        if not s["needs_check"]:
            return False
        s["needs_check"], s["reason"] = False, None
        return True

    changed, failed = _batch(photo_ids, change)
    return {"changed": changed, "failed": failed}
