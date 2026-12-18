"""Crop for me (CC-028): crop suggestions for the edit view, behind find_crop_suggestions.

What: for one photo, up to three kinds of suggestion, each a ready crop instruction:
- corners: the largest crop of the photo's shape (or the crop shape chosen) with none of the
  empty wedges a straighten would leave; exact geometry, not image analysis;
- border: a photo of a print lying on a desk or a scanner cropped to the print, with the straighten
  angle that squares it and the print's four corners (core/edits/_border.py, _printfinder.py, CC-044);
  a print that is turned or seen at an angle is squared by a perspective crop instead (CC-049);
- framing: a crop that places the faces, or the most eye-catching part, on the thirds or in the
  centre, in the photo's own shape and in 4:3, 3:2, 16:9 and square (core/edits/_framing.py).
Why: the operator asked for an automatic crop he can accept or adjust (2026-12-17).
Outcome: suggestions only; nothing is saved and no file is written.

The crop's frame: every crop is given as fractions of the picture the crop tool shows, which is
the photo upright (its quarter turns), drawn with every active instruction but its crop, its
straighten angle being the request's angle (or the suggestion's own angle for a border). Only
straighten and crop change the geometry, so the frame is the upright picture straightened.
This matches the drawing (core.shared.edit_maths.apply) when the crop comes after the
straighten in the photo's list, as a crop added or saved after straightening does. A perspective
crop (CC-049) is on the photo upright with nothing drawn, which is what the print finder looks at.

The geometry mirrors edit_maths.straighten exactly: it turns the picture about its centre and
keeps the largest middle part of the same shape (whole pixels). The part of the frame that
holds picture is tracked as a convex polygon, so a crop inside it has no empty corners.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from PIL import Image

from core.contracts.errors import ServiceError, invalid
from core.contracts.shapes import PhotoId
from core.edits import _draw, _rules, _store
from core.shared import runtime
from core.shared.edit_maths import straighten

if TYPE_CHECKING:  # service.py imports this module
    from core.edits.service import CropSuggestions

KINDS = ("corners", "border", "framing")
RATIOS = {"square": 1.0, "4:3": 4 / 3, "3:2": 3 / 2, "7:5": 7 / 5, "16:9": 16 / 9}
ANALYSIS_SIDE = 640          # the framing analysis works on the frame at this long side

Point = tuple[float, float]
Box = tuple[float, float, float, float]          # left, top, right, bottom in pixels


# -- the geometry ----------------------------------------------------------

def _clip(poly: list[Point], w: float, h: float) -> list[Point]:
    """The convex polygon cut to the rectangle 0..w, 0..h (Sutherland-Hodgman)."""
    def cut(pts: list[Point], inside: Any, cross: Any) -> list[Point]:
        out: list[Point] = []
        for i, p in enumerate(pts):
            q = pts[i - 1]
            if inside(p):
                if not inside(q):
                    out.append(cross(q, p))
                out.append(p)
            elif inside(q):
                out.append(cross(q, p))
        return out

    def at_x(x: float) -> Any:
        return lambda a, b: (x, a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]))

    def at_y(y: float) -> Any:
        return lambda a, b: (a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]), y)

    for inside, cross in ((lambda p: p[0] >= 0, at_x(0)), (lambda p: p[0] <= w, at_x(w)),
                          (lambda p: p[1] >= 0, at_y(0)), (lambda p: p[1] <= h, at_y(h))):
        poly = cut(poly, inside, cross)
        if not poly:
            break
    return poly


def turn_points(points: list[Point], w: float, h: float, angle: float) -> list[Point]:
    """Points turned clockwise by angle degrees about the picture's centre, as Image.rotate(-angle) does."""
    a = math.radians(angle)
    c, s = math.cos(a), math.sin(a)
    cx, cy = w / 2, h / 2
    return [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in points]


def straighten_frame(w: int, h: int, angle: float) -> tuple[int, int, int, int]:
    """(left, top, width, height) of the part edit_maths.straighten keeps, in the turned picture."""
    t = math.radians(abs(angle))
    scale = min(w / (w * math.cos(t) + h * math.sin(t)), h / (w * math.sin(t) + h * math.cos(t)))
    cw, ch = max(1, int(w * scale)), max(1, int(h * scale))
    return (w - cw) // 2, (h - ch) // 2, cw, ch


class Frame:
    """The crop tool's picture: size, and the convex part of it that holds picture (no empty wedge).
    Built from the upright picture's size and the straighten angles in order."""

    def __init__(self, w: int, h: int, angles: list[float]):
        self.source = (w, h)
        self.angles = [a for a in angles if a]
        poly: list[Point] = [(0, 0), (w, 0), (w, h), (0, h)]
        for a in self.angles:
            poly = _clip(turn_points(poly, w, h, a), w, h)
            left, top, w, h = straighten_frame(w, h, a)
            poly = _clip([(x - left, y - top) for x, y in poly], w, h)
        self.w, self.h, self.poly = w, h, poly

    def to_frame(self, points: list[Point]) -> list[Point]:
        """Points of the upright picture, where they land in the frame."""
        w, h = self.source
        for a in self.angles:
            points = turn_points(points, w, h, a)
            left, top, w, h = straighten_frame(w, h, a)
            points = [(x - left, y - top) for x, y in points]
        return points

    def largest(self, ratio: float) -> Box:
        """The largest box of this width-to-height ratio inside the picture part, as near the middle
        as it can be. For a fixed centre the size is a minimum of linear terms (each edge of the
        polygon), so it is concave in the centre: a pattern search from the middle finds the best."""
        cx0, cy0 = _centroid(self.poly)
        planes = []
        for i, p in enumerate(self.poly):
            q = self.poly[i - 1]
            nx, ny = q[1] - p[1], p[0] - q[0]
            if nx * cx0 + ny * cy0 > nx * p[0] + ny * p[1]:
                nx, ny = -nx, -ny
            norm = math.hypot(nx, ny)
            if norm > 1e-12:
                planes.append((nx / norm, ny / norm, (nx * p[0] + ny * p[1]) / norm))

        def size(cx: float, cy: float) -> float:   # the box's height
            return min((d - nx * cx - ny * cy) / (abs(nx) * ratio / 2 + abs(ny) / 2) for nx, ny, d in planes)

        cx, cy = self.w / 2, self.h / 2
        best = size(cx, cy)
        if best <= 0:
            cx, cy = cx0, cy0
            best = size(cx, cy)
        step = max(self.w, self.h) / 8
        while step > 1e-3:
            moved = False
            for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step),
                           (step, step), (step, -step), (-step, step), (-step, -step)):
                s = size(cx + dx, cy + dy)
                if s > best * (1 + 1e-9) + 1e-9:
                    cx, cy, best, moved = cx + dx, cy + dy, s, True
                    break
            if not moved:
                step /= 2
        bh = max(0.0, best)
        bw = bh * ratio
        return cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2


def _centroid(poly: list[Point]) -> Point:
    return sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)


def crop_params(box: Box, w: float, h: float, shape: str, orientation: str | None = None) -> dict[str, Any]:
    """The crop instruction for a pixel box: fractions rounded inwards to 4 places (the crop tool's
    precision), so rounding never takes in an empty pixel."""
    left, top, right, bottom = box
    edges = {"left": math.ceil(max(0.0, left / w) * 1e4 - 1e-6) / 1e4,
             "top": math.ceil(max(0.0, top / h) * 1e4 - 1e-6) / 1e4,
             "right": math.floor(min(1.0, right / w) * 1e4 + 1e-6) / 1e4,
             "bottom": math.floor(min(1.0, bottom / h) * 1e4 + 1e-6) / 1e4}
    if orientation is None:
        orientation = "wide" if right - left >= bottom - top else "tall"
    return {"shape": shape, "orientation": orientation, **edges}


def shape_ratio(shape: str, orientation: str, frame_ratio: float) -> float:
    """Width over height in pixels; free and as taken keep the frame's own shape."""
    r = RATIOS.get(shape)
    if r is None:
        return frame_ratio
    return 1 / r if orientation == "tall" else r


# -- the contract ----------------------------------------------------------

def _check(kinds: Any, angle: Any, shape: Any, orientation: Any) -> tuple[list[str], float | None]:
    if kinds is None:
        kinds = list(KINDS)
    if not isinstance(kinds, list) or not kinds or any(k not in KINDS for k in kinds):
        raise invalid("kinds", "choose corners, border, framing or several")
    if angle is not None and (not isinstance(angle, (int, float)) or isinstance(angle, bool) or not -45 <= angle <= 45):
        raise invalid("angle", "must be a number from -45 to 45")
    if shape is not None and shape not in _rules.SHAPES:
        raise invalid("shape", f"must be one of {', '.join(_rules.SHAPES)}")
    if orientation is not None and orientation not in ("wide", "tall"):
        raise invalid("orientation", "must be wide or tall")
    return list(dict.fromkeys(kinds)), None if angle is None else float(angle)


def find_crop_suggestions(ctx: Any, photo_id: PhotoId, kinds: Any = None, angle: Any = None,
                          shape: Any = None, orientation: Any = None) -> CropSuggestions:
    kinds, angle = _check(kinds, angle, shape, orientation)
    img = _draw.base(photo_id)          # NOT_FOUND, INVALID_INPUT for a video, EXTERNAL_FAILED
    active = _store.active(runtime.db().connection(), photo_id)
    saved = [float(e["params"].get("angle", 0)) for e in active if e["kind"] == "straighten"]
    angles = saved if angle is None else [angle]
    crop = next((e["params"] for e in active if e["kind"] == "crop"), None)
    if shape is None and crop is not None:
        shape, orientation = crop.get("shape"), orientation or crop.get("orientation")
    frame = Frame(img.width, img.height, angles)
    suggestions: list[dict[str, Any]] = []
    notes: list[str] = []

    if "corners" in kinds and frame.angles:
        own = frame.w / frame.h
        shape_now = shape if shape in RATIOS else "as_taken"
        ratio = shape_ratio(shape_now, orientation or ("wide" if own >= 1 else "tall"), own)
        orient = None if shape_now in ("as_taken", "square") else (orientation or ("wide" if ratio >= 1 else "tall"))
        suggestions.append({"kind": "corners", "crop": crop_params(frame.largest(ratio), frame.w, frame.h,
                                                                   shape_now, orient),
                            "angle": None, "reason": "Trims the empty corners left by straightening"})

    if "border" in kinds:
        from core.edits import _border
        found = _border.find_border(img)
        bframe = Frame(img.width, img.height, [found.angle if found else 0.0])
        inner = _border.inner_box(bframe.to_frame(found.corners), bframe.w, bframe.h) if found else None
        if found is None or inner is None:
            notes.append(_border.NO_PRINT)
        else:
            corners = [[round(min(1.0, max(0.0, x / img.width)), 4),
                        round(min(1.0, max(0.0, y / img.height)), 4)] for x, y in found.corners]
            border: dict[str, Any] = {"kind": "border", "crop": crop_params(inner, bframe.w, bframe.h, "free"),
                                      "angle": found.angle, "reason": found.reason, "print_corners": corners}
            if found.angle or found.at_an_angle:      # turned or seen at an angle: squared (CC-049)
                try:
                    border.update(crop=_rules.check_params("crop", {"shape": "free", "corners": corners}),
                                  angle=0.0, reason=_border.SQUARES)
                except ServiceError:          # no quad to square (a sliver): the straight crop
                    pass
            suggestions.append(border)
            if found.prints > 1:
                notes.append(f"{found.prints} prints were found; splitting them into separate photos is "
                             "not available yet")

    if "framing" in kinds:
        from core.edits import _framing
        small = img.copy()
        small.thumbnail((ANALYSIS_SIDE, ANALYSIS_SIDE), Image.Resampling.BILINEAR)
        for a in frame.angles:                 # the frame as edit_maths draws it, at analysis size
            small = straighten(small, a)
        sx, sy = small.width / frame.w, small.height / frame.h
        own = frame.w / frame.h
        clean = frame.largest(own) if frame.angles else (0.0, 0.0, float(frame.w), float(frame.h))
        clean_small = (clean[0] * sx, clean[1] * sy, clean[2] * sx, clean[3] * sy)
        found_framing, note = _framing.suggest(small, clean_small)
        if note:
            notes.append(note)
        for f in found_framing:
            box = (f.box[0] / sx, f.box[1] / sy, f.box[2] / sx, f.box[3] / sy)
            suggestions.append({"kind": "framing", "crop": crop_params(box, frame.w, frame.h, f.shape, f.orientation),
                                "angle": None, "reason": f.reason})

    return {"photo_id": photo_id, "angle": angles[0] if len(angles) == 1 else sum(angles),  # type: ignore[typeddict-item]
            "suggestions": suggestions, "notes": notes}

