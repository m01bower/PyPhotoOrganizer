"""C12 stand-in: edit instructions kept on the shared sample library's photos.

Follows every rule in service.py (one Undo step per call, Redo dropped by a
new change, per-photo failures, unchanged values not counted, thumbnail
version raised) but keeps its data in memory (core.shared.fakes): the
instructions in FakePhoto.edits, quarter turns and the Undo and Redo steps
here. It draws previews with Pillow from a plain picture, not the photo.
"""
from __future__ import annotations

import copy
import io
import itertools
from typing import Any

from PIL import Image, ImageDraw

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, ImageSize, JobId, Page, PhotoId
from core.edits.service import (CropOrientation, CropShape, CropSuggestionKind, CropSuggestions, EditList,
                                EyePosition, IPhoneOutcome, NewEdit, PreviewImage, RotationKind, RotationPreview, StraightenAngle)
from core.edits import _rules
from core.shared import fakes, runtime

MAX_IDS = 10_000
KINDS = ("quick_fix", "auto_enhance", "red_eye", "straighten", "crop", "brightness", "contrast", "saturation")
SHAPES = ("free", "as_taken", "square", "4:3", "3:2", "7:5", "16:9")
SIZES = {"screen": (1280, 853), "medium": (640, 427), "large": (960, 640)}

_turns: dict[int, int] = {}
_undo: dict[int, list[tuple[int, Any]]] = {}
_redo: dict[int, list[tuple[int, Any]]] = {}
_steps = itertools.count(1)
_edit_ids = itertools.count(1)


def _reset() -> None:
    global _steps, _edit_ids
    _turns.clear(); _undo.clear(); _redo.clear()
    _steps, _edit_ids = itertools.count(1), itertools.count(1)


fakes.on_reset(_reset)


def _check_ids(photo_ids: list[PhotoId]) -> None:
    if not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")


def _num(params: dict[str, Any], key: str, lo: float, hi: float) -> float:
    v = params.get(key)
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
        raise invalid(f"params.{key}", f"must be a number from {lo} to {hi}")
    return v


def _check_params(kind: Any, params: Any) -> dict[str, Any]:
    if kind == "underwater":
        raise invalid("kind", "the underwater fix is added through core.underwater")
    if kind not in KINDS:
        raise invalid("kind", f"unknown edit kind {kind}")
    if not isinstance(params, dict):
        raise invalid("params", "must be a dictionary")
    if kind == "crop" and params.get("corners") is not None:
        return _rules.check_params(kind, params)      # a perspective crop (CC-049): its edges are its bounds
    if kind == "red_eye":
        eyes = params.get("eyes")
        if not isinstance(eyes, list) or not eyes:
            raise invalid("params.eyes", "at least one eye position is needed")
        for e in eyes:
            if not isinstance(e, dict):
                raise invalid("params.eyes", "each eye is {x, y, radius}")
            _num(e, "x", 0, 1); _num(e, "y", 0, 1); _num(e, "radius", 0, 1)
    elif kind == "straighten":
        _num(params, "angle", -45, 45)
    elif kind == "crop":
        if params.get("shape") not in SHAPES:
            raise invalid("params.shape", "unknown crop shape")
        if params.get("orientation", "wide") not in ("wide", "tall"):
            raise invalid("params.orientation", "must be wide or tall")
        edges = [_num(params, k, 0, 1) for k in ("left", "top", "right", "bottom")]
        if edges[0] >= edges[2] or edges[1] >= edges[3]:
            raise invalid("params", "left must be less than right and top less than bottom")
    elif kind in ("brightness", "contrast", "saturation"):
        _num(params, "amount", -100, 100)
    return dict(params)


def _name(kind: str, params: dict[str, Any]) -> str:
    if kind in ("brightness", "contrast", "saturation"):
        return f"{kind.capitalize()} {params['amount']:+g}"
    if kind == "crop":
        return "Crop squared" if params.get("corners") else f"Crop {params['shape'].replace('_', ' ')}"
    if kind == "straighten":
        return f"Straighten {params['angle']:+g}°"
    return {"quick_fix": "Quick Fix", "auto_enhance": "Auto Enhance", "red_eye": "Red-eye",
            "underwater": "Underwater fix"}[kind]


def _snapshot(p: fakes.FakePhoto) -> Any:
    return (copy.deepcopy(p.edits), _turns.get(p.photo_id, 0))


def _put(p: fakes.FakePhoto, snap: Any) -> None:
    p.edits = copy.deepcopy(snap[0])
    _turns[p.photo_id] = snap[1]
    p.thumbnail_version += 1


def _renumber(p: fakes.FakePhoto) -> None:
    for i, e in enumerate(p.edits, 1):
        e["position"] = i


def _changed(p: fakes.FakePhoto, before: Any, step: int) -> None:
    """Record one photo's part of a change: an Undo step, Redo dropped, thumbnails rebuilt."""
    _undo.setdefault(p.photo_id, []).append((step, before))
    _redo.pop(p.photo_id, None)
    p.thumbnail_version += 1


def _photo(photo_id: PhotoId) -> fakes.FakePhoto:
    return fakes.get_photo(photo_id)


def _batch(photo_ids: list[PhotoId], change, allow_video: bool = False) -> BatchResult:  # type: ignore[no-untyped-def]
    _check_ids(photo_ids)
    step = next(_steps)
    changed, failed = 0, []
    with fakes.lock():
        for pid in dict.fromkeys(photo_ids):
            p = fakes.library().photos.get(pid)
            if p is None:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
                continue
            if p.media_kind == "video" and not allow_video:
                failed.append(Failure(id=pid, code=str(ErrorCode.INVALID_INPUT), reason="videos cannot be edited"))
                continue
            before = _snapshot(p)
            if change(p):
                _changed(p, before, step)
                changed += 1
    return {"changed": changed, "failed": failed}


def get_edits(ctx: RequestContext, photo_id: PhotoId) -> EditList:
    p = _photo(photo_id)
    edits = [{**e, "from_iphone": e["params"].get("source") == "iphone"} for e in copy.deepcopy(p.edits)]
    return {"photo_id": photo_id, "edits": edits, "quarter_turns": _turns.get(photo_id, 0),
            "iphone": None, "can_undo": bool(_undo.get(photo_id)), "can_redo": bool(_redo.get(photo_id)),
            "undo_steps": len(_undo.get(photo_id) or [])}


def add_edit(ctx: RequestContext, photo_ids: list[PhotoId], edit: NewEdit) -> BatchResult:
    if not isinstance(edit, dict):
        raise invalid("edit", "must be {kind, params}")
    kind = edit.get("kind")
    params = _check_params(kind, edit.get("params", {}))

    def change(p):  # type: ignore[no-untyped-def]
        if kind in ("quick_fix", "auto_enhance") and any(e["kind"] == kind for e in p.edits):
            return False            # on the photo once: pressed again it changes nothing
        new = {"edit_id": next(_edit_ids), "kind": kind, "name": _name(kind, params),  # type: ignore[arg-type]
               "position": len(p.edits) + 1, "params": dict(params)}
        if _rules.squared(new):     # first, in place of the straighten and any other crop (CC-049)
            p.edits = _rules.squared_first(p.edits, new)
            _renumber(p)
        else:
            p.edits.append(new)
        return True
    return _batch(photo_ids, change)


def _find_edit(p: fakes.FakePhoto, edit_id: int) -> dict[str, Any]:
    for e in p.edits:
        if e["edit_id"] == edit_id:
            return e
    raise not_found("edit", edit_id)


def update_edit(ctx: RequestContext, photo_id: PhotoId, edit_id: int, params: dict[str, Any]) -> EditList:
    with fakes.lock():
        p = _photo(photo_id)
        e = _find_edit(p, edit_id)
        if e["kind"] == "underwater":
            raise ServiceError(ErrorCode.CONFLICT, "the underwater fix is changed through core.underwater")
        params = _check_params(e["kind"], params)
        if params != e["params"]:
            before = _snapshot(p)
            e["params"], e["name"] = params, _name(e["kind"], params)
            if _rules.squared(e):   # first, in place of the straighten and any other crop (CC-049)
                p.edits = _rules.squared_first([x for x in p.edits if x is not e], e)
                _renumber(p)
            _changed(p, before, next(_steps))
    return get_edits(ctx, photo_id)


def remove_edit(ctx: RequestContext, photo_id: PhotoId, edit_id: int) -> EditList:
    with fakes.lock():
        p = _photo(photo_id)
        e = _find_edit(p, edit_id)
        before = _snapshot(p)
        p.edits.remove(e)
        _renumber(p)
        _changed(p, before, next(_steps))
    return get_edits(ctx, photo_id)


def _move(photo_id: PhotoId, src: dict[int, list], dst: dict[int, list], what: str) -> BatchResult:  # type: ignore[type-arg]
    with fakes.lock():
        _photo(photo_id)
        if not src.get(photo_id):
            raise ServiceError(ErrorCode.CONFLICT, f"nothing to {what} on this photo", {"photo_id": photo_id})
        step = src[photo_id][-1][0]
        changed = 0
        for pid, stack in list(src.items()):
            if stack and stack[-1][0] == step:
                p = fakes.library().photos.get(pid)
                if p is None:
                    continue
                _, snap = stack.pop()
                dst.setdefault(pid, []).append((step, _snapshot(p)))
                _put(p, snap)
                changed += 1
    return {"changed": changed, "failed": []}


def undo_edit(ctx: RequestContext, photo_id: PhotoId) -> BatchResult:
    return _move(photo_id, _undo, _redo, "undo")


def restore_edit(ctx: RequestContext, photo_id: PhotoId) -> BatchResult:
    return _move(photo_id, _redo, _undo, "redo")


def delete_edits(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    def change(p):  # type: ignore[no-untyped-def]
        if not p.edits and not _turns.get(p.photo_id):
            return False
        p.edits = []
        _turns[p.photo_id] = 0
        return True
    return _batch(photo_ids, change, allow_video=True)


def preview_edit(ctx: RequestContext, photo_id: PhotoId, edits: list[NewEdit],
                 size: ImageSize = "screen") -> PreviewImage:
    p = _photo(photo_id)
    if p.media_kind == "video":
        raise invalid("photo_id", "videos cannot be edited")
    if size not in SIZES:
        raise invalid("size", "must be screen, medium or large")
    if not isinstance(edits, list):
        raise invalid("edits", "must be a list of instructions")
    shade = 128
    for e in edits:
        if not isinstance(e, dict):
            raise invalid("edits", "each instruction is {kind, params}")
        params = _check_params(e.get("kind"), e.get("params", {})) if e.get("kind") != "underwater" else {}
        if e.get("kind") == "brightness":
            shade = max(0, min(255, shade + int(params["amount"])))
    w, h = SIZES[size]
    if _turns.get(photo_id, 0) % 2:
        w, h = h, w
    img = Image.new("RGB", (w, h), (shade, shade, min(255, shade + 40)))
    ImageDraw.Draw(img).text((10, 10), p.file_name, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return {"data": buf.getvalue(), "media_type": "image/jpeg", "width": w, "height": h}


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def find_red_eyes(ctx: RequestContext, photo_id: PhotoId, cursor: str | None = None,
                  page_size: int | None = None) -> Page[EyePosition]:
    p = _photo(photo_id)
    if p.media_kind == "video":
        raise invalid("photo_id", "videos cannot be edited")
    eyes: list[EyePosition] = []
    if p.file_name.startswith("scan_"):   # old flash prints
        eyes = [{"x": 0.42, "y": 0.35, "radius": 0.012, "confidence": 0.93},
                {"x": 0.47, "y": 0.35, "radius": 0.012, "confidence": 0.88}]
    return _page(eyes, cursor, page_size)


def get_straighten_angle(ctx: RequestContext, photo_id: PhotoId) -> StraightenAngle:
    p = _photo(photo_id)
    if p.media_kind == "video":
        raise invalid("photo_id", "videos cannot be edited")
    if p.file_name.startswith("scan_"):
        return {"angle": -1.5, "confident": True}
    return {"angle": 0.0, "confident": photo_id % 3 != 0}


def _crop(shape: str, orientation: str, inset_x: float, inset_y: float) -> dict[str, Any]:
    return {"shape": shape, "orientation": orientation, "left": inset_x, "top": inset_y,
            "right": round(1 - inset_x, 4), "bottom": round(1 - inset_y, 4)}


def find_crop_suggestions(ctx: RequestContext, photo_id: PhotoId, kinds: list[CropSuggestionKind] | None = None,
                          angle: float | None = None, shape: CropShape | None = None,
                          orientation: CropOrientation | None = None) -> CropSuggestions:
    all_kinds = ("corners", "border", "framing")
    if kinds is None:
        kinds = list(all_kinds)  # type: ignore[assignment]
    if not isinstance(kinds, list) or not kinds or any(k not in all_kinds for k in kinds):
        raise invalid("kinds", "choose corners, border, framing or several")
    if angle is not None and (not isinstance(angle, (int, float)) or isinstance(angle, bool) or not -45 <= angle <= 45):
        raise invalid("angle", "must be a number from -45 to 45")
    if shape is not None and shape not in SHAPES:
        raise invalid("shape", "unknown crop shape")
    if orientation is not None and orientation not in ("wide", "tall"):
        raise invalid("orientation", "must be wide or tall")
    p = _photo(photo_id)
    if p.media_kind == "video":
        raise invalid("photo_id", "videos cannot be edited")
    if angle is None:
        angle = sum(float(e["params"].get("angle", 0)) for e in p.edits if e["kind"] == "straighten")
    out: list[Any] = []
    notes: list[str] = []
    if "corners" in kinds and angle:
        out.append({"kind": "corners", "crop": _crop(shape or "as_taken", orientation or "wide", 0.0, 0.0),
                    "angle": None, "reason": "Trims the empty corners left by straightening"})
    if "border" in kinds:
        if p.file_name.startswith("scan_"):
            corners = [[0.05, 0.08], [0.93, 0.05], [0.95, 0.92], [0.07, 0.95]]
            # turned, so squared by a perspective crop (CC-049)
            out.append({"kind": "border", "crop": _rules.check_params("crop", {"shape": "free", "corners": corners}),
                        "angle": 0.0, "reason": "Finds the print and squares it", "print_corners": corners})
        else:
            notes.append("No print with clear edges was found.")
    if "framing" in kinds:
        out.append({"kind": "framing", "crop": {"shape": "as_taken", "orientation": "wide", "left": 0.1,
                                                "top": 0.05, "right": 0.95, "bottom": 0.9},
                    "angle": None, "reason": "Puts the main subject on the upper left third"})
        out.append({"kind": "framing", "crop": _crop("square", "wide", 0.125, 0.0), "angle": None,
                    "reason": "Centres the main subject"})
    return {"photo_id": photo_id, "angle": float(angle), "suggestions": out, "notes": notes}


def update_orientation(ctx: RequestContext, photo_ids: list[PhotoId], quarter_turns: int) -> BatchResult:
    if not isinstance(quarter_turns, int) or isinstance(quarter_turns, bool) or quarter_turns not in (1, 2, 3):
        raise invalid("quarter_turns", "must be 1, 2 or 3")

    def change(p):  # type: ignore[no-untyped-def]
        _turns[p.photo_id] = (_turns.get(p.photo_id, 0) + quarter_turns) % 4
        p.edits = _rules.turned(p.edits, quarter_turns, None)   # a crop stays on the same part of the photo
        return True
    return _batch(photo_ids, change, allow_video=True)


def _rotation_targets(kinds: list[RotationKind], photo_ids: list[PhotoId] | None) -> tuple[list[int], int, int]:
    if not isinstance(kinds, list) or not kinds or any(k not in ("quarter_turns", "straighten") for k in kinds):
        raise invalid("kinds", "choose quarter_turns, straighten or both")
    if photo_ids is not None:
        _check_ids(photo_ids)
    lib = fakes.library()
    ids = [i for i in (photo_ids if photo_ids is not None else sorted(lib.photos)) if i in lib.photos]
    files, turns, straight = [], 0, 0
    for pid in ids:
        t = "quarter_turns" in kinds and _turns.get(pid, 0) != 0
        s = "straighten" in kinds and any(e["kind"] == "straighten" for e in lib.photos[pid].edits)
        turns += t
        straight += s
        if t or s:
            files.append(pid)
    return files, turns, straight


def preview_apply_rotations(ctx: RequestContext, kinds: list[RotationKind],
                            photo_ids: list[PhotoId] | None = None) -> RotationPreview:
    files, turns, straight = _rotation_targets(kinds, photo_ids)
    sample = [fakes.summary(fakes.library().photos[i]) for i in files[:20]]
    return {"files": len(files), "quarter_turns": turns, "straightens": straight, "sample": sample}


def start_apply_rotations(ctx: RequestContext, kinds: list[RotationKind],
                          photo_ids: list[PhotoId] | None = None) -> JobId:
    _rotation_targets(kinds, photo_ids)

    def handler(job):  # type: ignore[no-untyped-def]
        files, _, _ = _rotation_targets(job.params["kinds"], job.params["photo_ids"])
        with fakes.lock():
            for n, pid in enumerate(files, 1):
                p = fakes.library().photos[pid]
                if "quarter_turns" in job.params["kinds"]:
                    _turns[pid] = 0
                if "straighten" in job.params["kinds"]:
                    p.edits = [e for e in p.edits if e["kind"] != "straighten"]
                    _renumber(p)
                p.thumbnail_version += 1
                job.progress(n, len(files))
        return {"changed": len(files), "failed": []}

    runtime.jobs().register("apply_rotations", handler, resumable=True)
    return runtime.jobs().submit(ctx, "apply_rotations", {"kinds": list(kinds), "photo_ids": photo_ids})


def run_set_underwater(ctx: RequestContext, photo_ids: list[PhotoId], params: dict[str, Any] | None,
                       params_by_photo: dict[PhotoId, dict[str, Any] | None] | None = None) -> BatchResult:
    _check_ids(photo_ids)
    own = {} if params_by_photo is None else params_by_photo
    if not isinstance(own, dict):
        raise invalid("params_by_photo", "must be an object of photo ID to params")
    if any(v is not None and not isinstance(v, dict) for v in [params, *own.values()]):
        raise invalid("params", "must be an object or None")
    if not set(own) <= set(photo_ids):
        raise invalid("params_by_photo", "names a photo that is not in photo_ids")

    def change(p):  # type: ignore[no-untyped-def]
        wanted = own.get(p.photo_id, params)
        current = next((e for e in p.edits if e["kind"] == "underwater"), None)
        if wanted is None:
            if current is None:
                return False
            p.edits.remove(current)
            _renumber(p)
            return True
        if current is None:
            p.edits.append({"edit_id": next(_edit_ids), "kind": "underwater", "name": _name("underwater", wanted),
                            "position": len(p.edits) + 1, "params": dict(wanted)})
            return True
        if current["params"] == wanted:
            return False
        current["params"] = dict(wanted)
        return True
    return _batch(photo_ids, change)


def run_apply_iphone_edits(ctx: RequestContext, photo_ids: list[PhotoId], session_id: str | None = None
                           ) -> IPhoneOutcome:
    """The sample library has no iPhone sidecars: nothing changes."""
    if not isinstance(photo_ids, list) or len(photo_ids) > 10_000 or any(
            not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise invalid("photo_ids", "a list of at most 10,000 photo IDs")
    return {"changed": [], "asked": [], "same": []}


def set_iphone_edits_choice(ctx: RequestContext, photo_ids: list[PhotoId], use: str) -> BatchResult:
    _check_ids(photo_ids)
    if use not in ("iphone", "mine"):
        raise invalid("use", "must be iphone or mine")
    return {"changed": 0, "failed": [{"id": pid, "code": "NOT_FOUND",
                                      "reason": "this photo has no question about iPhone edits"}
                                     for pid in dict.fromkeys(photo_ids)]}
