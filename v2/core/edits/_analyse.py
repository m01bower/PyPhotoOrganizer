"""Looking at the pixels: red eyes to fix, and the angle that levels a photo.

Both read the photo as the edit view shows it (its screen-size copy with its
active instructions), with NumPy only. Nothing is saved.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image, ImageFilter

# -- red eyes --------------------------------------------------------------

EYE_SIDE = 1200          # long side the search runs at
MAX_CANDIDATES = 200_000  # more red than this is a red picture, not red eyes


def _components(mask: np.ndarray) -> list[np.ndarray]:
    """The 8-connected groups of True pixels, each as an array of (y, x)."""
    ys, xs = np.nonzero(mask)
    todo = set(zip(ys.tolist(), xs.tolist()))
    out = []
    while todo:
        seed = todo.pop()
        group, stack = [seed], [seed]
        while stack:
            y, x = stack.pop()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    n = (y + dy, x + dx)
                    if n in todo:
                        todo.remove(n)
                        group.append(n)
                        stack.append(n)
        out.append(np.array(group))
    return out


def find_red_eyes(img: Image.Image) -> list[dict[str, float]]:
    """Red pupils: small, round, strongly red patches with little red around them; two at the same
    height and size (a pair of eyes) are more certain. Most certain first."""
    if max(img.size) > EYE_SIDE:
        img = img.copy()
        img.thumbnail((EYE_SIDE, EYE_SIDE), Image.Resampling.BILINEAR)
    px = np.asarray(img, dtype=np.float32)
    h, w = px.shape[:2]
    r, g, b = px[..., 0], px[..., 1], px[..., 2]
    redness = (r - np.maximum(g, b)) / (r + 1)
    mask = (r > 70) & (redness > 0.4)
    if not mask.any() or mask.sum() > MAX_CANDIDATES:
        return []
    side = max(w, h)
    blobs = []
    for comp in _components(mask):
        area = len(comp)
        y0, x0 = comp.min(axis=0)
        y1, x1 = comp.max(axis=0) + 1
        bw, bh = x1 - x0, y1 - y0
        radius = max(bw, bh) / 2
        if not (side * 0.002 <= radius <= side * 0.03) or area < 4:
            continue
        fill = area / (bw * bh)
        aspect = bw / bh
        if fill < 0.5 or not 0.5 <= aspect <= 2.0:
            continue
        cy, cx = comp.mean(axis=0) + 0.5
        # the ring around the pupil (iris, white, skin) should hardly be red
        ry0, ry1 = max(0, int(cy - 2.5 * radius)), min(h, int(cy + 2.5 * radius) + 1)
        rx0, rx1 = max(0, int(cx - 2.5 * radius)), min(w, int(cx + 2.5 * radius) + 1)
        yy, xx = np.mgrid[ry0:ry1, rx0:rx1]
        d = np.hypot(yy + 0.5 - cy, xx + 0.5 - cx)
        ring = (d > 1.5 * radius) & (d <= 2.5 * radius)
        ring_red = float(mask[ry0:ry1, rx0:rx1][ring].mean()) if ring.any() else 1.0
        if ring_red > 0.2:
            continue
        mean_red = float(redness[comp[:, 0], comp[:, 1]].mean())
        score = (min(1.0, (mean_red - 0.4) / 0.4) * 0.4 + min(1.0, fill / 0.785) * 0.3
                 + (1 - ring_red / 0.2) * 0.3)
        blobs.append({"x": cx / w, "y": cy / h, "r": radius, "score": score})
    for a in blobs:
        paired = any(b is not a and 0.6 <= a["r"] / b["r"] <= 1 / 0.6
                     and abs(a["y"] - b["y"]) * h < 2 * a["r"]
                     and 2 * a["r"] < abs(a["x"] - b["x"]) * w < 15 * a["r"] for b in blobs)
        a["confidence"] = round(min(1.0, a["score"] * (1.0 if paired else 0.7) + (0.1 if paired else 0.0)), 3)
    eyes = [{"x": round(a["x"], 5), "y": round(a["y"], 5), "radius": round(a["r"] * 1.3 / w, 5),
             "confidence": a["confidence"]} for a in blobs if a["confidence"] >= 0.5]
    return sorted(eyes, key=lambda e: -e["confidence"])


# -- straighten ------------------------------------------------------------

LEVEL_SIDE = 640         # long side the search runs at
BLUR = 2.5               # smoothing before the gradients: removes the pixel staircase of slanted edges
MAX_TILT = 20.0          # degrees searched either way
BIN = 0.25               # histogram bin in degrees
WINDOW = 5.0             # degrees either side of the histogram peak used to refine it


def straighten_angle(img: Image.Image) -> dict[str, Any]:
    """The clockwise angle that levels the photo. The strong edges of a tilted horizon or a crooked
    scan lean the same way from level or upright: a histogram of edge directions finds that lean
    (not confident when no direction stands out), then the edges near it give the exact angle
    (their mean direction, folded so level and upright edges agree)."""
    grey = img.convert("L")
    grey.thumbnail((LEVEL_SIDE, LEVEL_SIDE), Image.Resampling.BILINEAR)
    if min(grey.size) < 16:
        return {"angle": 0.0, "confident": False}
    a = np.asarray(grey.filter(ImageFilter.GaussianBlur(BLUR)), dtype=np.float32)
    gx = (a[:-2, 2:] + 2 * a[1:-1, 2:] + a[2:, 2:]) - (a[:-2, :-2] + 2 * a[1:-1, :-2] + a[2:, :-2])
    gy = (a[2:, :-2] + 2 * a[2:, 1:-1] + a[2:, 2:]) - (a[:-2, :-2] + 2 * a[:-2, 1:-1] + a[:-2, 2:])
    mag = np.hypot(gx, gy)
    strong = mag > max(20.0, float(np.percentile(mag, 90)))
    if strong.sum() < 200:
        return {"angle": 0.0, "confident": False}
    theta = np.arctan2(gy[strong], gx[strong])
    dev = (np.degrees(theta) + 45.0) % 90.0 - 45.0                         # lean from level or upright
    weight = mag[strong] ** 2
    edges = np.arange(-MAX_TILT, MAX_TILT + BIN, BIN)
    keep = np.abs(dev) <= MAX_TILT
    hist, _ = np.histogram(dev[keep], bins=edges, weights=weight[keep])
    hist = np.convolve(hist, np.array([1, 2, 3, 4, 3, 2, 1], dtype=np.float64), mode="same")
    total = float(hist.sum())
    if total <= 0:
        return {"angle": 0.0, "confident": False}
    i = int(hist.argmax())
    peak = edges[i] + BIN / 2
    near = np.abs(dev - peak) <= WINDOW
    confident = float(weight[near].sum()) / float(weight[keep].sum()) >= 0.3 and \
        hist[i] / (float(np.median(hist)) or 1e-9) >= 3.0
    if not confident:
        return {"angle": 0.0, "confident": False}
    lean = float(np.degrees(np.angle((weight[near] * np.exp(4j * theta[near])).sum())) / 4)
    angle = round(-lean, 2)
    return {"angle": 0.0 if abs(angle) < BIN else max(-45.0, min(45.0, angle)), "confident": True}
