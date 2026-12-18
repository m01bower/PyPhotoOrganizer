"""Instruction settings: checking them and naming them as the edit view lists them."""
from __future__ import annotations

from typing import Any

from core.contracts.errors import invalid
from core.contracts.shapes import PhotoId

MAX_IDS = 10_000
KINDS = ("quick_fix", "auto_enhance", "red_eye", "straighten", "crop", "brightness", "contrast", "saturation")
SHAPES = ("free", "as_taken", "square", "4:3", "3:2", "7:5", "16:9")
SLIDERS = ("brightness", "contrast", "saturation")
ROTATION_KINDS = ("quarter_turns", "straighten")
ONCE = ("quick_fix", "auto_enhance")
"""Kinds without settings that are on a photo once: drawing one twice would apply it again on its own result."""


def check_ids(photo_ids: Any) -> list[PhotoId]:
    """The IDs without repeats. INVALID_INPUT for no list, an empty one or more than MAX_IDS."""
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    return list(dict.fromkeys(photo_ids))


def check_underwater(photo_ids: Any, params: Any, params_by_photo: Any) -> dict[PhotoId, dict[str, Any] | None]:
    """run_set_underwater's photos with their own params; INVALID_INPUT for params that are not objects
    or a photo in params_by_photo that is not in photo_ids."""
    ids = set(check_ids(photo_ids))
    own = {} if params_by_photo is None else params_by_photo
    if not isinstance(own, dict):
        raise invalid("params_by_photo", "must be an object of photo ID to params")
    for field, value in [("params", params), *((f"params_by_photo.{k}", v) for k, v in own.items())]:
        if value is not None and not isinstance(value, dict):
            raise invalid(field, "must be an object or None")
    if not set(own) <= ids:
        raise invalid("params_by_photo", "names a photo that is not in photo_ids")
    return dict(own)


def check_rotation_kinds(kinds: Any) -> list[str]:
    if not isinstance(kinds, list) or not kinds or any(k not in ROTATION_KINDS for k in kinds):
        raise invalid("kinds", "choose quarter_turns, straighten or both")
    return list(dict.fromkeys(kinds))


def _num(params: dict[str, Any], key: str, lo: float, hi: float, field: str = "params") -> float:
    v = params.get(key)
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
        raise invalid(f"{field}.{key}", f"must be a number from {lo:g} to {hi:g}")
    return v


def check_params(kind: Any, params: Any) -> dict[str, Any]:
    """The settings for an instruction the operator may add (not 'underwater'), as they are stored."""
    if kind == "underwater":
        raise invalid("kind", "the underwater fix is added through core.underwater")
    if kind not in KINDS:
        raise invalid("kind", f"unknown edit kind {kind}")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise invalid("params", "must be a dictionary")
    if kind == "red_eye":
        eyes = params.get("eyes")
        if not isinstance(eyes, list) or not eyes:
            raise invalid("params.eyes", "at least one eye position is needed")
        out = []
        for e in eyes:
            if not isinstance(e, dict):
                raise invalid("params.eyes", "each eye is {x, y, radius}")
            out.append({k: _num(e, k, 0, 1, "params.eyes") for k in ("x", "y", "radius")})
        return {"eyes": out}
    if kind == "straighten":
        return {"angle": _num(params, "angle", -45, 45)}
    if kind == "crop":
        if params.get("shape") not in SHAPES:
            raise invalid("params.shape", f"must be one of {', '.join(SHAPES)}")
        orientation = params.get("orientation", "wide")
        if orientation not in ("wide", "tall"):
            raise invalid("params.orientation", "must be wide or tall")
        edges = {k: _num(params, k, 0, 1) for k in ("left", "top", "right", "bottom")}
        if edges["left"] >= edges["right"] or edges["top"] >= edges["bottom"]:
            raise invalid("params", "left must be less than right and top less than bottom")
        return {"shape": params["shape"], "orientation": orientation, **edges}
    if kind in SLIDERS:
        return {"amount": _num(params, "amount", -100, 100)}
    return {}  # quick_fix, auto_enhance


def check_proposed(edits: Any) -> list[tuple[str, dict[str, Any]]]:
    """A proposed list for preview_edit: (kind, settings) pairs; 'underwater' passes as it is."""
    if not isinstance(edits, list):
        raise invalid("edits", "must be a list of instructions")
    out = []
    for e in edits:
        if not isinstance(e, dict):
            raise invalid("edits", "each instruction is {kind, params}")
        kind = e.get("kind")
        if kind == "underwater":
            out.append((kind, dict(e.get("params") or {})))
        else:
            out.append((kind, check_params(kind, e.get("params", {}))))
    return out


def name(kind: str, params: dict[str, Any]) -> str:
    """As the edit view lists it: "Crop 4:3", "Brightness +20"."""
    if kind in SLIDERS:
        return f"{kind.capitalize()} {params['amount']:+g}"
    if kind == "crop":
        shape = params["shape"].replace("_", " ")
        return f"Crop {shape}" if shape in ("free", "as taken", "square") else \
            f"Crop {shape} {params.get('orientation', 'wide')}"
    if kind == "straighten":
        return f"Straighten {params['angle']:+g}°"
    return {"quick_fix": "Quick Fix", "auto_enhance": "Auto Enhance", "red_eye": "Red-eye",
            "underwater": "Underwater fix"}[kind]


RATIO_SHAPES = ("4:3", "3:2", "7:5", "16:9")


def turned(edits: list[dict[str, Any]], quarter_turns: int, aspect: float | None) -> list[dict[str, Any]]:
    """The instructions after the shown photo is turned quarter_turns times clockwise, so that each one
    stays on the same part of the photo: a crop's edges and red eyes' positions are fractions of the
    picture as shown, so they turn with it, and a 4:3 wide crop becomes 4:3 tall (a 3:4) on a quarter
    turn. Straighten needs nothing: turning by a small angle and by quarter turns can be done in either
    order. aspect is the shown picture's width / height before the turn (None: unknown, red-eye radii
    stay as they are); each crop changes it for the instructions after it, as they are drawn on the crop."""
    out = []
    for e in edits:
        p = e["params"]
        if e["kind"] == "crop":
            l, t, r, b = (float(p[k]) for k in ("left", "top", "right", "bottom"))
            if aspect is not None:
                aspect *= (r - l) / (b - t)
            for _ in range(quarter_turns % 4):     # one turn right: (x, y) -> (1 - y, x)
                l, t, r, b = 1 - b, l, 1 - t, r
            orientation = p.get("orientation", "wide")
            if quarter_turns % 2 and p.get("shape") in RATIO_SHAPES:
                orientation = "tall" if orientation == "wide" else "wide"
            p = {**p, "orientation": orientation,
                 **{k: round(v, 6) for k, v in zip(("left", "top", "right", "bottom"), (l, t, r, b))}}
        elif e["kind"] == "red_eye":
            eyes = []
            for eye in p.get("eyes", []):
                x, y, radius, a = float(eye["x"]), float(eye["y"]), float(eye["radius"]), aspect
                for _ in range(quarter_turns % 4):  # the radius is a fraction of the width, which becomes the height
                    x, y = 1 - y, x
                    if a is not None:
                        radius, a = min(1.0, radius * a), 1 / a
                eyes.append({**eye, "x": round(x, 6), "y": round(y, 6), "radius": round(radius, 6)})
            p = {**p, "eyes": eyes}
        out.append({**e, "params": p})
    return out
