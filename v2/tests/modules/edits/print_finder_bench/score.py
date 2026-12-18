"""Scoring a print finder on the benchmark (Crop for me, CC-028).

What: iou() and corner_error() compare a found quad with the true one; run() scores a finder on a
list of cases and table() prints the result per background.
Outcome: per background, how many prints were found, the mean IoU, the share with IoU >= 0.92 and
the mean corner error in % of the picture's diagonal; for the "no print" cases, the share where a
print was wrongly found.

A finder is any callable taking a PIL image and returning a list of quads (largest first), or an
empty list when it finds none.
"""
from __future__ import annotations

import math
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable

import cv2
import numpy as np
from PIL import Image

from tests.modules.edits.print_finder_bench.generate import Case, Quad, make

GOOD_IOU = 0.92
GOOD_CORNER = 1.0            # % of the diagonal: a scanner-app case is found when its corners are this near (CC-049)
DARK_SURFACES = ("dark_wood", "black_cloth")
Finder = Callable[[Image.Image], list[Quad]]


def iou(a: Quad, b: Quad) -> float:
    pa = cv2.convexHull(np.array(a, np.float32))
    pb = cv2.convexHull(np.array(b, np.float32))
    inter, _ = cv2.intersectConvexConvex(pa, pb)
    union = cv2.contourArea(pa) + cv2.contourArea(pb) - inter
    return float(inter / union) if union > 0 else 0.0


def corner_error(found: Quad, truth: Quad, diagonal: float) -> float:
    """Mean distance between matching corners, in % of the diagonal (best of the 8 orderings)."""
    t = np.array(truth, float)
    best = math.inf
    for seq in (found, found[::-1]):
        f = np.array(seq, float)
        for k in range(4):
            best = min(best, float(np.linalg.norm(np.roll(f, k, axis=0) - t, axis=1).mean()))
    return 100 * best / diagonal


@dataclass
class Result:
    case: Case
    found: list[Quad]
    iou: float
    corner: float
    seconds: float


def run_one(finder: Finder, case: Case) -> Result:
    img, truth = make(case)
    case.prints = truth
    t0 = time.perf_counter()
    found = finder(img)
    dt = time.perf_counter() - t0
    if not truth or not found:
        return Result(case, found, 0.0, math.inf, dt)
    diag = math.hypot(img.width, img.height)
    # the finder's first quad against the largest print; for a multi-print case, the best match
    q = found[0]
    best = max(truth, key=lambda t: iou(q, t)) if case.group == "multi" else truth[0]
    return Result(case, found, iou(q, best), corner_error(q, best, diag), dt)


def run(finder: Finder, all_cases: list[Case]) -> list[Result]:
    return [run_one(finder, c) for c in all_cases]


def summary(results: list[Result]) -> dict[str, dict[str, float]]:
    by: dict[str, list[Result]] = defaultdict(list)
    for r in results:
        if r.case.group in ("none", "scan_none"):
            by["none"].append(r)
            by["none " + ("scanner" if r.case.group == "scan_none" else "photos")].append(r)
            continue
        if r.case.group == "scan":
            content, hazard = r.case.notes.split()
            for k in (r.case.background, content, hazard):
                by["scan " + k].append(r)
            by["ALL scan"].append(r)
            if r.case.background in DARK_SURFACES:
                by["scan dark surface"].append(r)
            continue
        key = "multi" if r.case.group == "multi" else r.case.background
        by[key].append(r)
        if r.case.group == "single":
            by["ALL single"].append(r)
            if r.case.background.startswith("wood"):
                by["ALL wood"].append(r)
    out = {}
    for key, rs in by.items():
        if key.startswith("none"):
            out[key] = {"n": len(rs), "false_pos": 100 * sum(bool(r.found) for r in rs) / len(rs),
                        "ms": 1000 * float(np.mean([r.seconds for r in rs]))}
            continue
        ious = [r.iou for r in rs]
        corners = [r.corner for r in rs if r.found and math.isfinite(r.corner)]
        out[key] = {"n": len(rs), "found": 100 * sum(bool(r.found) for r in rs) / len(rs),
                    "mean_iou": float(np.mean(ious)), "good": 100 * sum(i >= GOOD_IOU for i in ious) / len(rs),
                    "corner": float(np.median(corners)) if corners else math.nan,
                    "near": 100 * sum(r.corner <= GOOD_CORNER for r in rs) / len(rs),
                    "ms": 1000 * float(np.mean([r.seconds for r in rs])),
                    "count": 100 * sum(len(r.found) == len(r.case.prints) for r in rs) / len(rs)}
    return out


def table(results: list[Result], title: str = "") -> str:
    s = summary(results)
    lines = [title, f"{'category':<20} {'n':>4} {'found%':>7} {'meanIoU':>8} {'IoU>=.92%':>10} "
                    f"{'corner%diag':>12} {'corner<=1%':>11} {'ms':>6}"]
    special = ("multi", "ALL single", "ALL wood", "ALL scan", "scan dark surface")
    order = [k for k in s if not k.startswith("none") and k not in special] + [k for k in special if k in s]
    for k in order:
        v = s[k]
        lines.append(f"{k:<20} {v['n']:>4} {v['found']:>7.1f} {v['mean_iou']:>8.3f} {v['good']:>10.1f} "
                     f"{v['corner']:>12.2f} {v['near']:>11.1f} {v['ms']:>6.0f}")
    if "multi" in s:
        lines.append(f"{'multi':<12} the number of prints found is right in {s['multi']['count']:.1f}%")
    for k in ("none photos", "none scanner", "none"):
        if k in s:
            v = s[k]
            lines.append(f"{k:<20} {v['n']:>4} false positives {v['false_pos']:.1f}%  {v['ms']:.0f} ms")
    return "\n".join(lines)


def draw(img: Image.Image, found: list[Quad], truth: list[Quad]) -> Image.Image:
    """The picture with the true quads in thin green and the found ones in thick red."""
    a = np.asarray(img.convert("RGB")).copy()
    t = max(2, round(max(a.shape) / 400))
    for q in truth:
        cv2.polylines(a, [np.array(q, np.int32)], True, (0, 255, 0), t)
    for i, q in enumerate(found):
        cv2.polylines(a, [np.array(q, np.int32)], True, (255, 0, 0) if i == 0 else (255, 160, 0), 2 * t)
    return Image.fromarray(a)
