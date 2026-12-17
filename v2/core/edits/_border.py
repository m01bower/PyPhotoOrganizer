"""Crop for me, the print (CC-028, CC-044): crop a photo of a print to the print, squared.

What: find_border(img) finds the print in a photo of a print lying on a desk or a scanner
(core/edits/_printfinder.py) and works out the straighten angle that squares it; inner_box() gives
the straight crop inside the print once it is squared.
Why: old prints are photographed on a desk or scanned, crooked, with the desk or the scanner round
them; the operator wants the app to find the print's four edges, as phone scanner apps do, and to
say so when it cannot, never guess (2026-12-17).
Outcome: the largest print's corners, the angle, whether the print was photographed at an angle
(perspective, which crop and straighten cannot undo: the crop is then the largest straight box
inside the print), and how many prints were found; None when no print has clear edges.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PIL import Image

from core.edits import _printfinder
from core.edits._autocrop import Box, Point

NO_PRINT = "No print with clear edges was found."
AT_AN_ANGLE = "This print is photographed at an angle; a perspective fix is not available yet"
SQUARE = 1.5                 # degrees: a squared print whose corners are all this near 90 is a rectangle
INSET = 0.004                # fraction of each side trimmed inside the print's edge (its soft edge)


@dataclass(frozen=True)
class Border:
    corners: list[Point]      # the print's corners in the upright picture's pixels: TL, TR, BR, BL
    angle: float              # the straighten angle that squares it (clockwise positive)
    reason: str
    at_an_angle: bool         # the print is not a rectangle in the picture (seen in perspective)
    prints: int               # prints found; the largest is the one given


def lean(corners: list[Point]) -> float:
    """How far the print's sides lean from level and upright, in degrees (clockwise positive): the
    mean of the four sides' directions folded to a quarter turn, weighted by their lengths."""
    z = 0j
    for i, (x0, y0) in enumerate(corners):
        x1, y1 = corners[(i + 1) % 4]
        z += math.hypot(x1 - x0, y1 - y0) * complex(math.cos(4 * math.atan2(y1 - y0, x1 - x0)),
                                                    math.sin(4 * math.atan2(y1 - y0, x1 - x0)))
    return math.degrees(math.atan2(z.imag, z.real)) / 4


def corner_error(corners: list[Point]) -> float:
    """The largest difference of a corner from a right angle, in degrees."""
    worst = 0.0
    for i in range(4):
        a, b, c = np.array(corners[i - 1]), np.array(corners[i]), np.array(corners[(i + 1) % 4])
        v1, v2 = a - b, c - b
        cosv = float(np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-9))
        worst = max(worst, abs(math.degrees(math.acos(max(-1.0, min(1.0, cosv)))) - 90))
    return worst


def find_border(img: Image.Image) -> Border | None:
    prints = _printfinder.find_prints(img)
    if not prints:
        return None
    corners = prints[0].corners
    angle = round(-lean(corners), 2)
    if abs(angle) < 0.15:
        angle = 0.0
    reason = "Finds the print and squares it" if angle else "Finds the print and crops to it"
    return Border(corners, angle, reason, corner_error(corners) > SQUARE, len(prints))


def inner_box(corners: list[Point], w: float, h: float) -> Box | None:
    """The largest straight box inside a squared print (its corners, top left first and clockwise,
    where they land in the frame), trimmed by INSET and kept inside the frame; None when too little
    is left. For a print seen in perspective this is the box inside its slanted sides."""
    (tl, tr, br, bl) = corners
    left, right = max(tl[0], bl[0]), min(tr[0], br[0])
    top, bottom = max(tl[1], tr[1]), min(bl[1], br[1])
    dx, dy = INSET * (right - left) + 1, INSET * (bottom - top) + 1
    left, right = max(0.0, left + dx), min(float(w), right - dx)
    top, bottom = max(0.0, top + dy), min(float(h), bottom - dy)
    if right - left < 0.1 * w or bottom - top < 0.1 * h:
        return None
    return left, top, right, bottom
