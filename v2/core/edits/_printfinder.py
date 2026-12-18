"""Crop for me, the print finder (CC-028, CC-044, CC-049): find a printed photo lying on a desk or a scanner.

What: find_prints(img) finds each print in a picture: a photo lying on wood, carpet, fabric or stone
and photographed with a phone, or on a scanner's glass or lid. It gives each print's four corners,
turned and seen at an angle (perspective) as they are.
Why: the operator's verdict on the scanner-border finder was "it just guesses and does not find a
picture on a desk top with a brown background" (2026-12-17); he expects what phone scanner apps do.
Then on this finder: "Crop for me found no borders ... if the photo is put on a dark surface it
should find it. Like if you scan receipts" (2026-12-17): a borderless print with dark content on a
dark desk, which the backdrop model cannot tell from the desk, is found by its straight edges
(_scanfinder.py).
Outcome: the prints found with clear edges on all four sides, largest first; none when it is not
sure. It never guesses: an ordinary photo gives none (benchmark: tests/modules/edits/
print_finder_bench, where it was chosen against other designs).

How, on a copy shrunk to WORK_SIDE:
1. The backdrop is learnt from the picture's outer ring (RING): each of colour (Lab) and fine texture
   as a smooth surface over the picture (the lighting) plus the spread round it. Every pixel gets its
   distance from the backdrop (Mahalanobis).
2. Candidate pieces come from two masks: what is unlike the backdrop, and the eye-catching object
   found by a small salient-object model (U-2-Net-p, MODEL_FILE: Apache 2.0, 4.6 MB, run by OpenCV's
   own dnn module, so no extra runtime). Each piece gives a quad (approxPolyDP, else minAreaRect).
3. Each side is moved to the edge between print and backdrop: the strip-averaged colour step,
   weighted by the backdrop lying outside and not inside, first along the whole side, then per
   segment for the exact angle; corners are where the sides meet. A white paper border round the
   picture, which the side may stop inside, is then taken in.
4. A quad counts only when it is a real print (is_print): big enough, a plausible shape, filling the
   piece it came from, with a clear colour step all round and no backdrop inside. Of quads for the
   same print, the one that best matches its piece wins.
5. Then the scanner path (_scanfinder): quads from the edges (outlines and straight lines), and if
   still nothing, from GrabCut, each counted only when its four sides are clear edges with surface
   outside (is_print_edge). A print found by both keeps the piece's quad.
6. Last, each print's sides are polished onto the edge where it is visible (_scanfinder.polish), so
   a thumb over a corner does not pull the corner out.
"""
from __future__ import annotations

import math
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from core.edits import _scanfinder

Point = tuple[float, float]

WORK_SIDE = 768
RING = 0.015                 # the backdrop is learnt from this outer share of the short side
MODEL_FILE = Path(__file__).with_name("models") / "u2netp.onnx"
MODEL_SIDE = 320
MIN_PIECE = 0.02             # pieces smaller than this share of the picture are not looked at

# what a print must be (shares of the picture, degrees, Lab steps; chosen on the benchmark)
MIN_AREA = 0.10              # a print covers at least this share of the picture
MIN_AREA_MORE = 0.03         # once one does, more prints beside it may be this small
MAX_CORNER = 30.0            # no corner further than this from a right angle
MIN_SIDE_RATIO = 0.6         # opposite sides: the shorter at least this share of the longer
MIN_FILL = 0.93              # the piece fills at least this share of the quad
MAX_SPILL = 0.25             # and no more than this share of the piece lies outside it
MAX_BACKDROP_INSIDE = 0.25   # just inside the sides, at most this share looks like the backdrop
MIN_STEP = 2.0               # the colour step across the weakest side (its lower quarter)
SAME = 0.5                   # quads overlapping more than this are the same print


@dataclass(frozen=True)
class Print:
    corners: list[Point]     # top left, top right, bottom right, bottom left, in the picture's pixels
    area: float              # share of the picture


def _order(q: np.ndarray) -> np.ndarray:
    """Corners as top left, top right, bottom right, bottom left (clockwise on screen)."""
    c = q.mean(axis=0)
    q = q[np.argsort(np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0]))]
    return np.roll(q, -int(np.argmin(q[:, 0] + q[:, 1])), axis=0)


class Picture:
    """The working copy and its backdrop: `distance` from the backdrop per pixel, and the
    `threshold` under which a pixel is like the backdrop."""

    def __init__(self, img: Image.Image):
        small = img.convert("RGB")
        self.scale = max(small.size) / WORK_SIDE if max(small.size) > WORK_SIDE else 1.0
        if self.scale > 1:
            small = small.resize((round(small.width / self.scale), round(small.height / self.scale)),
                                 Image.Resampling.BILINEAR)
        self.rgb = cv2.medianBlur(np.asarray(small, dtype=np.uint8), 3)
        self.h, self.w = self.rgb.shape[:2]
        lab = cv2.cvtColor(self.rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
        self.smooth = cv2.GaussianBlur(lab, (0, 0), 2.0)
        lum = lab[..., 0]
        mean = cv2.GaussianBlur(lum, (0, 0), 1.5)
        var = cv2.GaussianBlur(lum * lum, (0, 0), 1.5) - mean * mean
        texture = np.log1p(np.sqrt(np.maximum(var, 0)))
        self._learn_backdrop(np.dstack([self.smooth, 12 * texture]))

    def _basis(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        x, y = xs / self.w - 0.5, ys / self.h - 0.5
        return np.stack([np.ones_like(x), x, y, x * x, y * y, x * y], axis=1).astype(np.float64)

    def _learn_backdrop(self, features: np.ndarray) -> None:
        h, w = self.h, self.w
        b = max(4, round(RING * min(h, w)))
        ring = np.zeros((h, w), bool)
        ring[:b] = ring[-b:] = True
        ring[:, :b] = ring[:, -b:] = True
        ys, xs = np.nonzero(ring)
        step = max(1, len(ys) // 6000)
        ys, xs = ys[::step], xs[::step]
        f = features[ys, xs]
        basis = self._basis(xs, ys)
        keep = np.ones(len(ys), bool)
        for _ in range(3):        # robust: refit without the ring's least backdrop-like 15%
            coef, *_ = np.linalg.lstsq(basis[keep], f[keep], rcond=None)
            res = f - basis @ coef
            inv = np.linalg.inv(np.cov(res[keep].T) + np.eye(f.shape[1]))
            d = np.einsum("ij,jk,ik->i", res, inv, res)
            keep = d <= np.quantile(d, 0.85)
        yy, xx = np.mgrid[0:h, 0:w]
        res = features - (self._basis(xx.ravel(), yy.ravel()) @ coef).reshape(h, w, -1)
        self.distance = np.sqrt(np.einsum("hwi,ij,hwj->hw", res, inv, res))
        self.threshold = max(3.0, float(np.quantile(self.distance[ring], 0.98)) * 1.15)


# -- the salient-object model ----------------------------------------------------

_net: cv2.dnn.Net | None = None
_net_lock = threading.Lock()


def salient(rgb: np.ndarray) -> np.ndarray:
    """U-2-Net-p's 0..1 map of the eye-catching object, at the picture's size."""
    global _net
    a = cv2.resize(rgb, (MODEL_SIDE, MODEL_SIDE), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    a = (a - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    blob = a.transpose(2, 0, 1)[None].astype(np.float32)
    with _net_lock:              # a Net is not safe to share between threads
        if _net is None:
            if not MODEL_FILE.exists():  # pragma: no cover - the file ships with the engine
                raise RuntimeError(f"the print finder's model {MODEL_FILE.name} is missing")
            _net = cv2.dnn.readNetFromONNX(str(MODEL_FILE))
        _net.setInput(blob)
        out = _net.forward(_net.getUnconnectedOutLayersNames()[0])[0, 0]   # d1, the fused map
    out = (out - out.min()) / (float(out.max() - out.min()) + 1e-9)
    return cv2.resize(out, (rgb.shape[1], rgb.shape[0]))


# -- quads -------------------------------------------------------------------------

def _quad_from_mask(mask: np.ndarray) -> np.ndarray | None:
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return None
    c = max(cs, key=cv2.contourArea)
    hull = cv2.convexHull(c)
    peri = cv2.arcLength(hull, True)
    for eps in (0.01, 0.02, 0.03, 0.04, 0.06, 0.08):
        ap = cv2.approxPolyDP(hull, eps * peri, True)
        if len(ap) == 4:
            return _order(ap.reshape(4, 2).astype(np.float64))
        if len(ap) < 4:
            break
    return _order(cv2.boxPoints(cv2.minAreaRect(c)).astype(np.float64))


def _line(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    return np.cross(np.append(p, 1.0), np.append(q, 1.0))


def _meet(l1: np.ndarray, l2: np.ndarray) -> np.ndarray | None:
    x = np.cross(l1, l2)
    return None if abs(x[2]) < 1e-9 else x[:2] / x[2]


def _sample(img: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    return cv2.remap(img, xs.astype(np.float32), ys.astype(np.float32), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REPLICATE)


def _outward(quad: np.ndarray, i: int) -> np.ndarray:
    """The unit normal of side i (corner i to i+1), pointing out of the quad."""
    p, q = quad[i], quad[(i + 1) % 4]
    u = (q - p) / (np.linalg.norm(q - p) + 1e-9)
    n = np.array([u[1], -u[0]])
    return n if np.dot(n, (p + q) / 2 - quad.mean(axis=0)) >= 0 else -n


def _strips(pic: Picture, p: np.ndarray, q: np.ndarray, n: np.ndarray, ts: np.ndarray,
            a0: float = 0.1, a1: float = 0.9) -> tuple[np.ndarray, np.ndarray]:
    """Mean colour and backdrop share of thin strips along part a0..a1 of the side p-q, at offsets ts along n."""
    d = q - p
    along = np.linspace(a0, a1, max(4, int(np.hypot(*d) * (a1 - a0) / 2)))
    base = p[None, :] + along[:, None] * d[None, :]
    xs = base[:, 0][None, :] + ts[:, None] * n[0]
    ys = base[:, 1][None, :] + ts[:, None] * n[1]
    return (_sample(pic.smooth, xs, ys).mean(axis=1),
            (_sample(pic.distance, xs, ys) < pic.threshold).mean(axis=1))


def _refine(pic: Picture, quad: np.ndarray, reach: float, size: float, segments: int) -> np.ndarray:
    """Each side moved, within reach, to its edge, in segments; the corners where the new sides meet."""
    lines = []
    k = 3                                         # the step compares k offsets either side
    wide = max(5, int(0.025 * size))              # backdrop share is judged over this many offsets
    r = max(8, int(reach))
    ts = np.arange(-r - wide - 4, r + wide + wide // 2 + 5, dtype=np.float64)
    j = np.nonzero(np.abs(ts) <= r)[0]
    for i in range(4):
        p, q = quad[i], quad[(i + 1) % 4]
        if np.hypot(*(q - p)) < 4:
            return quad
        n = _outward(quad, i)
        pts = []
        for s in range(segments):
            a0, a1 = 0.08 + 0.84 * s / segments, 0.08 + 0.84 * (s + 1) / segments
            col, like = _strips(pic, p, q, n, ts, a0, a1)
            cs = np.vstack([np.zeros((1, 3)), np.cumsum(col, axis=0)])
            ls = np.concatenate([[0.0], np.cumsum(like)])
            step = np.linalg.norm((cs[j + 1 + k] - cs[j + 1]) / k - (cs[j] - cs[j - k]) / k, axis=1)
            outside = (ls[j + k + 1 + wide] - ls[j + k + 1]) / wide
            inside = (ls[j] - ls[j - wide]) / wide
            t = ts[j[int(np.argmax(step * (0.05 + outside) * (1.2 - inside)))]] + 0.5
            pts.append(p + (q - p) * (a0 + a1) / 2 + t * n)
        pts_a = np.array(pts)
        if len(pts_a) == 1:
            pts_a = np.array([pts_a[0], pts_a[0] + (q - p)])
        if len(pts_a) >= 4:                       # drop the one segment that disagrees most
            resid = []
            for m in range(len(pts_a)):
                vx, vy, x0, y0 = cv2.fitLine(np.delete(pts_a, m, axis=0).astype(np.float32),
                                             cv2.DIST_L2, 0, 0.01, 0.01).ravel()
                resid.append(abs((pts_a[m, 0] - x0) * vy - (pts_a[m, 1] - y0) * vx))
            if max(resid) > 2.0:
                pts_a = np.delete(pts_a, int(np.argmax(resid)), axis=0)
        vx, vy, x0, y0 = cv2.fitLine(pts_a.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        lines.append(_line(np.array([x0, y0]), np.array([x0 + vx, y0 + vy])))
    out = [_meet(lines[i - 1], lines[i]) for i in range(4)]
    return quad if any(m is None for m in out) else np.array(out)


def _paper_border(pic: Picture, quad: np.ndarray, size: float) -> np.ndarray:
    """A white paper border round the picture, which the sides may have stopped inside: a bright,
    even band just outside at least three sides, of similar widths, ending in a colour step with the
    backdrop beyond. The sides move out to its outer edge."""
    widths: list[float | None] = []
    far = max(10, int(0.12 * size))
    ts = np.arange(0, far + 8, dtype=np.float64)

    def step_at(col: np.ndarray, t: int) -> float:
        return float(np.linalg.norm(col[t + 1:t + 4].mean(axis=0) - col[t - 3:t].mean(axis=0)))

    for i in range(4):
        col, like = _strips(pic, quad[i], quad[(i + 1) % 4], _outward(quad, i), ts)
        found = None
        for t in range(7, far):
            band = col[2:t - 1]
            m = band.mean(axis=0)
            if m[0] < 150 or abs(m[1] - 128) > 18 or abs(m[2] - 128) > 22 or np.abs(band - m).max() > 6:
                break                                   # not even white or cream paper
            step = step_at(col, t)
            if step >= 1.5 and like[t + 2:t + 8].mean() >= 0.5:
                found = t + 0.5
                for t2 in range(t + 1, min(far, t + 4)):   # the strongest edge just there
                    if step_at(col, t2) > step:
                        step, found = step_at(col, t2), t2 + 0.5
                break
        widths.append(found)
    got = [w for w in widths if w is not None]
    if len(got) < 3 or max(got) > 2.2 * min(got) + 2:
        return quad
    fill = float(np.median(got))
    lines = []
    for i in range(4):
        n = _outward(quad, i)
        w = widths[i] if widths[i] is not None else fill
        lines.append(_line(quad[i] + w * n, quad[(i + 1) % 4] + w * n))
    out = [_meet(lines[i - 1], lines[i]) for i in range(4)]
    return quad if any(m is None for m in out) else np.array(out)


# -- judging a quad ------------------------------------------------------------------

def _evidence(pic: Picture, quad: np.ndarray, segments: int = 8) -> np.ndarray:
    """Per side and segment: the colour step across the side, and the backdrop share just inside.
    Shape (4, segments, 2)."""
    out = np.zeros((4, segments, 2))
    ts = np.arange(-12, 13, dtype=np.float64)         # index 12 is the side itself
    for i in range(4):
        n = _outward(quad, i)
        for s in range(segments):
            col, like = _strips(pic, quad[i], quad[(i + 1) % 4], n, ts,
                                0.05 + 0.9 * s / segments, 0.05 + 0.9 * (s + 1) / segments)
            out[i, s] = (np.linalg.norm(col[14:18].mean(axis=0) - col[7:11].mean(axis=0)), like[0:9].mean())
    return out


def judge(pic: Picture, quad: np.ndarray, piece: np.ndarray) -> dict[str, float]:
    """The measures is_print looks at."""
    h, w = pic.h, pic.w
    inside = np.zeros((h, w), np.uint8)
    cv2.fillPoly(inside, [np.round(quad).astype(np.int32)], 1)
    inside_b, piece_b = inside.astype(bool), piece.astype(bool)
    corners, sides = [], []
    for i in range(4):
        a, b, c = quad[i - 1], quad[i], quad[(i + 1) % 4]
        v1, v2 = a - b, c - b
        cosv = float(np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-9))
        corners.append(abs(math.degrees(math.acos(max(-1.0, min(1.0, cosv)))) - 90))
        sides.append(float(np.linalg.norm(c - b)))
    ev = _evidence(pic, quad)
    return {"area": abs(cv2.contourArea(quad.astype(np.float32))) / (w * h),
            "margin": float(min(quad[:, 0].min(), quad[:, 1].min(), w - 1 - quad[:, 0].max(),
                                h - 1 - quad[:, 1].max())),
            "corner": max(corners),
            "sides": min(min(sides[0], sides[2]) / max(sides[0], sides[2], 1e-9),
                         min(sides[1], sides[3]) / max(sides[1], sides[3], 1e-9)),
            "convex": float(cv2.isContourConvex(np.round(quad).astype(np.int32))),
            "fill": float((piece_b & inside_b).sum() / max(1, inside_b.sum())),
            "spill": float((piece_b & ~inside_b).sum() / max(1, piece_b.sum())),
            "step": float(np.quantile(ev[:, :, 0], 0.25, axis=1).min()),
            "backdrop_inside": float(ev[:, :, 1].mean())}


def is_print(m: dict[str, float], min_area: float = MIN_AREA) -> bool:
    """The quad has clear edges all round and is shaped and placed like a print."""
    return (m["area"] >= min_area and m["margin"] > 0 and bool(m["convex"]) and m["corner"] <= MAX_CORNER
            and m["sides"] >= MIN_SIDE_RATIO and m["fill"] >= MIN_FILL and m["spill"] <= MAX_SPILL
            and m["backdrop_inside"] <= MAX_BACKDROP_INSIDE and m["step"] >= MIN_STEP)


def _pieces(pic: Picture, fg: np.ndarray) -> list[np.ndarray]:
    """The large pieces of a mask, their holes filled."""
    n, labels, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
    out = []
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= MIN_PIECE * pic.w * pic.h:
            piece = (labels == i).astype(np.uint8)
            cs, _ = cv2.findContours(piece, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(piece, cs, -1, 1, -1)
            out.append(piece)
    return out


def _unlike_backdrop(pic: Picture) -> np.ndarray:
    fg = (pic.distance > pic.threshold).astype(np.uint8)
    k = max(3, round(0.008 * min(pic.h, pic.w))) | 1
    big = max(5, round(0.02 * min(pic.h, pic.w))) | 1
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, np.ones((3 * k, 3 * k), np.uint8))
    # a wide opening also cuts off thin things joined to a print: a plank's seam, a cable
    return cv2.morphologyEx(fg, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (big, big)))


def candidates(pic: Picture, sources: tuple[str, ...] = ("backdrop", "salient"),
               saliency: np.ndarray | None = None) -> list[tuple[np.ndarray, dict[str, float]]]:
    """Every quad tried, with its measures. Sources: "backdrop" (pieces unlike the backdrop, refined)
    and "salient" (the model's object, as it is and refined; `saliency` is its map when already made)."""
    masks = []
    if "backdrop" in sources:
        masks.append((_unlike_backdrop(pic), False))
    if "salient" in sources:
        masks.append((((salient(pic.rgb) if saliency is None else saliency) > 0.5).astype(np.uint8), True))
    out = []
    for fg, keep_raw in masks:
        for piece in _pieces(pic, fg):
            quad = _quad_from_mask(piece)
            if quad is None:
                continue
            if keep_raw:
                out.append((quad, judge(pic, quad, piece)))
            size = math.sqrt(abs(cv2.contourArea(quad.astype(np.float32))))
            for reach, segments in ((0.15 * size, 1), (0.05 * size, 1), (0.015 * size + 2, 4)):
                quad = _refine(pic, quad, reach, size, segments)
            quad = _order(_paper_border(pic, _order(quad), size))
            out.append((quad, judge(pic, quad, piece)))
    return out


def _overlap(a: np.ndarray, b: np.ndarray) -> float:
    pa, pb = a.astype(np.float32), b.astype(np.float32)
    inter, _ = cv2.intersectConvexConvex(pa, pb)
    union = cv2.contourArea(pa) + cv2.contourArea(pb) - inter
    return float(inter / union) if union > 0 else 0.0


SOURCES = ("backdrop", "scanner", "grabcut", "salient")
_ahead = ThreadPoolExecutor(1, thread_name_prefix="print-finder")


def find_prints(img: Image.Image, sources: tuple[str, ...] = SOURCES) -> list[Print]:
    """The prints with clear edges in the picture, largest first; [] when there is none. The largest
    covers at least MIN_AREA of the picture; more prints beside it at least MIN_AREA_MORE.

    Sources, in turn: the pieces unlike the backdrop and the salient model's pieces (as before
    CC-049), the scanner path's quads from edges (_scanfinder), and GrabCut's outline only while no
    print is found. The model, the slowest, starts at once in its own thread, beside the backdrop
    and the scanner path's gradients. Where two sources find the same print, the first one's quad is
    kept; then every print's sides are polished."""
    pic = Picture(img)
    ahead = _ahead.submit(salient, pic.rgb) if "salient" in sources else None
    good: list[tuple[np.ndarray, float]] = []          # quad, area

    def found_one() -> bool:
        return any(a >= MIN_AREA for _, a in good)

    def add_pieces(which: tuple[str, ...], saliency: np.ndarray | None = None) -> None:
        found = [(q, m) for q, m in candidates(pic, which, saliency) if is_print(m, MIN_AREA_MORE)]
        found.sort(key=lambda c: -(c[1]["fill"] - c[1]["spill"]))   # the best match with its piece first
        good.extend((q, m["area"]) for q, m in found)

    gr = _scanfinder.Gradients(pic) if "scanner" in sources or "grabcut" in sources else None

    def add_quads(source: str) -> None:
        assert gr is not None
        found = [(q / gr.k, m) for q, m in _scanfinder.quads(gr, source) if _scanfinder.is_print_edge(m)]
        found.sort(key=lambda c: -c[1]["strength"])
        for q, _m in found:         # a white paper border round the picture is part of the print
            wide = _order(_paper_border(pic, _order(q), math.sqrt(abs(cv2.contourArea(q.astype(np.float32))))))
            if _scanfinder.shape_ok(wide, pic.w, pic.h):
                q = wide
            good.append((q, abs(cv2.contourArea(q.astype(np.float32))) / (pic.w * pic.h)))

    pieces = tuple(x for x in ("backdrop", "salient") if x in sources)
    if pieces:
        add_pieces(pieces, ahead.result() if ahead is not None else None)
    if "scanner" in sources:
        add_quads("edges")
    if "grabcut" in sources and not found_one():
        add_quads("grabcut")
    chosen: list[tuple[np.ndarray, float]] = []
    for q, a in good:
        if all(_overlap(q, c[0]) <= SAME for c in chosen):
            chosen.append((q, a))
    chosen.sort(key=lambda c: -c[1])
    if not chosen or chosen[0][1] < MIN_AREA:
        return []
    if gr is not None:
        chosen = [(_scanfinder.polish(gr, q * gr.k) / gr.k, a) for q, a in chosen]
    s = pic.scale
    return [Print([(float(x) * s, float(y) * s) for x, y in q], a) for q, a in chosen]
