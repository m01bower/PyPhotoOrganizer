"""Crop for me, scanner borders (CC-028): find a scanned print lying on a plain border.

What: find_border(img) finds the print on a scan: the plain white, black or grey border the
scanner's lid or glass left round it, and how crooked the print lies. inner_box() gives the
straight crop inside the print once it is squared.
Why: scans of old prints come with a border and often a slight tilt (operator, 2026-12-17).
Outcome: the print's four corners and the straighten angle, or None ("no border found") when
the edges of the picture are not a plain, neutral border round one rectangular print. Ordinary
photos must give None, so every test below leans towards None.

How: the picture is shrunk to WORK_SIDE and median-blurred (JPEG noise). Each side's outer
strip must be plain (most of it within TOLERANCE of its median) and neutral (no colour cast);
at least three sides must be. The border is every pixel like one of those colours that joins
the edge of the picture; what is left is the print, which must be one large piece that fills
its fitted rectangle (cv2.minAreaRect) and leaves a real border round it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from core.edits._autocrop import Box, Point

WORK_SIDE = 800
STRIP = 0.012            # the outer strip each side is judged by, as a fraction of the short side
TOLERANCE = 26           # largest channel difference from the border colour, after the blur
PLAIN = 0.85             # share of a strip that must be within TOLERANCE of its median
NEUTRAL = 30             # largest difference between a border colour's channels
MIN_SIDES = 3
MIN_PRINT = 0.25         # the print covers at least this share of the scan
MIN_BORDER = 0.02        # and the border at least this share
SOLID = 0.93             # the print fills at least this share of its fitted rectangle
MAX_TILT = 10.0          # degrees: a print lies only slightly crooked
INSET = 0.004            # fraction of each side trimmed inside the print's edge (its soft edge)


@dataclass(frozen=True)
class Border:
    corners: list[Point]      # the print's corners in the upright picture's pixels
    angle: float              # the straighten angle that squares it (clockwise positive)
    reason: str


def _colour_words(colours: list[np.ndarray]) -> str:
    names = []
    for c in colours:
        lum = float(c.mean())
        name = "white" if lum >= 190 else "black" if lum <= 60 else "grey"
        if name not in names:
            names.append(name)
    return " and ".join(names)


def find_border(img: Image.Image) -> Border | None:
    small = img.convert("RGB")
    small.thumbnail((WORK_SIDE, WORK_SIDE), Image.Resampling.BILINEAR)
    a = cv2.medianBlur(np.asarray(small, dtype=np.uint8), 5).astype(np.int16)
    h, w = a.shape[:2]
    if min(h, w) < 64:
        return None
    band = max(3, round(STRIP * min(h, w)))
    colours = []
    for strip in (a[:band], a[-band:], a[:, :band], a[:, -band:]):
        px = strip.reshape(-1, 3)
        med = np.median(px, axis=0)
        near = (np.abs(px - med).max(axis=1) <= TOLERANCE).mean()
        if near >= PLAIN and med.max() - med.min() <= NEUTRAL:
            colours.append(med)
    if len(colours) < MIN_SIDES:
        return None
    like = np.zeros((h, w), dtype=bool)
    for c in colours:
        like |= np.abs(a - c).max(axis=2) <= TOLERANCE
    # the border is what is like a border colour and joins the picture's edge
    n, labels = cv2.connectedComponents(like.astype(np.uint8), connectivity=4)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    border = np.isin(labels, edge[edge > 0])
    if border.mean() < MIN_BORDER:
        return None
    rest = (~border).astype(np.uint8)
    rest = cv2.morphologyEx(rest, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(rest, connectivity=8)
    if n < 2:
        return None
    biggest = 1 + int(stats[1:, cv2.CC_STAT_AREA].argmax())
    area = float(stats[biggest, cv2.CC_STAT_AREA])
    if area < MIN_PRINT * w * h:
        return None
    outline, _ = cv2.findContours((labels == biggest).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    rect = cv2.minAreaRect(max(outline, key=len))
    (rw, rh) = rect[1]
    if rw * rh <= 0 or area / (rw * rh) < SOLID or rw * rh > (1 - MIN_BORDER) * w * h:
        return None
    box = cv2.boxPoints(rect)                               # 4 corners
    # the lean of the print's edges from level or upright, folded to -45..45
    (x0, y0), (x1, y1) = box[0], box[1]
    lean = (math.degrees(math.atan2(y1 - y0, x1 - x0)) + 45.0) % 90.0 - 45.0
    if abs(lean) > MAX_TILT:
        return None
    angle = round(-lean, 2)
    if abs(angle) < 0.15:
        angle = 0.0
    scale = img.width / w
    corners = [((float(x) + 0.5) * scale, (float(y) + 0.5) * scale) for x, y in box]
    reason = f"Removes the scanner's {_colour_words(colours)} border"
    if angle:
        reason += " and squares the crooked print"
    return Border(corners, angle, reason)


def inner_box(corners: list[Point], w: float, h: float) -> Box | None:
    """The straight box inside a squared print (its corners where they land in the frame), trimmed
    by INSET and kept inside the frame; None when too little is left."""
    xs = sorted(p[0] for p in corners)
    ys = sorted(p[1] for p in corners)
    left, right, top, bottom = xs[1], xs[2], ys[1], ys[2]
    dx, dy = INSET * (right - left) + 1, INSET * (bottom - top) + 1
    left, right = max(0.0, left + dx), min(float(w), right - dx)
    top, bottom = max(0.0, top + dy), min(float(h), bottom - dy)
    if right - left < 0.2 * w or bottom - top < 0.2 * h:
        return None
    return left, top, right, bottom
