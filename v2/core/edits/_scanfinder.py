"""Crop for me, the document-scanner path of the print finder (CC-049): find a print by its four straight edges.

What: quads(Gradients(pic)) gives every four-sided outline that looks like the edge of a print lying on a surface,
each with its measures; is_print_edge() says which of them are sure enough. _printfinder.find_prints
uses them beside its backdrop and salient-object pieces.
Why: the operator's verdict on the first print finder (2026-12-17): "Crop for me found no borders ...
not all pictures have big white borders, but if the photo is put on a dark surface it should find it.
Like if you scan receipts." A borderless print with dark content on dark wood is often like the desk
in colour, so the backdrop model sees no print; what a person sees is a straight line where the
texture or colour changes all along four sides. Scanner apps (Microsoft Lens, Adobe Scan) look for
exactly that.
Outcome: candidate quads (corners top left first, clockwise, in the Gradients' pixels: the working
copy shrunk to GRAD_SIDE) with measures; never a guess: a quad counts only when all four sides are
clear edges with a change across them and the surface outside, and its shape could be a print's.

How, on the print finder's working copy (_printfinder.Picture) shrunk to GRAD_SIDE:
1. Channels: grey level, Lab a and b, saturation, fine texture (local spread of the grey level), and
   the Lab distance from the colour of the picture's outer ring (the surface). Each one's gradient is
   scaled by its own typical gradient, so a grained desk's texture counts for less than a clean change.
2. Edges, at EDGE_SIDE: each channel median-blurred (grain and weave fade, a print's edge stays), its
   gradient in its own noise units, the strongest channel's kept; Canny on that, with Otsu's split as
   the high threshold.
3. Candidates: the outlines (findContours) whose hull simplifies (approxPolyDP) to a convex quad; and,
   for corners hidden by a thumb or edges that are broken, quads made of the strongest straight lines
   (probabilistic Hough, collinear runs joined), two roughly parallel pairs about a right angle apart.
   Only the MAX_TRIED quads whose sides best run along a change go on. When neither these nor the
   print finder's pieces give a print, GrabCut seeded with "the frame's border is surface" gives one
   more outline.
4. Each quad is pulled onto its edges (each side moved, per segment, to the strongest change across
   it; the segments that disagree, under a thumb or a glare spot, left out of the side's line), then
   measured (measure): per side, the share of its length with a clear edge along it (the gradient
   across the side against the gradient a little way off it), and the colour and texture step between
   thin strips just inside and outside; the surface just outside and inside each side (the backdrop
   model); how unlike the bands inside and outside are; its area, corner angles and the proportions of
   the print once squared (1:1 to MAX_RATIO). is_print_edge holds the bar, chosen on the benchmark.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:  # _printfinder imports this module
    from core.edits._printfinder import Picture

# what a print's edge must be (chosen on the benchmark's dev cases, tests/modules/edits/print_finder_bench)
MIN_AREA = 0.10              # share of the picture
MAX_CORNER = 35.0            # degrees from a right angle, at any corner (a phone held at an angle)
MAX_RATIO = 1.9              # long side over short side once squared (prints are 1:1 to about 1:1.8)
MIN_EDGE = 0.80              # each side: at least this share of its length is a clear edge
MIN_RIDGE = 1.6              # each side: the change across it, against the change a little way off it
MIN_CHANGE = 1.2             # each side: the colour and texture change across it, in noise units
MIN_CONTRAST = 1.6           # the bands inside and outside differ in colour or texture this much
MIN_OUTSIDE = 0.2            # at least this share just outside looks like the surface at the frame's edge
MAX_INSIDE = 0.7             # and at most this share just inside
WEAK_OUTSIDE = 0.5           # with less surface than this outside a side, the bands must differ more:
MIN_CONTRAST_WEAK = 2.2      # this much (a rectangle in an ordinary photo has picture round it)
POLISH_OUTSIDE = 0.3         # a polished side has at least this share of surface just outside it
GRAD_SIDE = 512              # quads are pulled onto their edges and measured at this long side
EDGE_SIDE = 384              # candidates are looked for at this long side
MAX_LINES = 14               # strongest Hough lines tried
MIN_COVER = 0.5              # a raw quad is refined only when each side runs along edges for this share
MAX_TRIED = 6                # and only the best covered ones
GRABCUT_SIDE = 160           # GrabCut works at this long side


# -- the channels and their gradients ---------------------------------------------------------------

class Gradients:
    """The scanner path's view of a picture: per channel, the gradient scaled to noise units, and
    smoothed features for the change across a side."""

    def __init__(self, pic: Picture):
        self.pic = pic
        self.k = min(1.0, GRAD_SIDE / max(pic.h, pic.w))   # its pixels per working-picture pixel
        rgb = pic.rgb if self.k == 1 else cv2.resize(pic.rgb, (round(pic.w * self.k), round(pic.h * self.k)),
                                                       interpolation=cv2.INTER_AREA)
        rgb = cv2.medianBlur(rgb, 3)
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.float32)
        lum = lab[..., 0]
        mean = cv2.GaussianBlur(lum, (0, 0), 2.0)
        var = cv2.GaussianBlur(lum * lum, (0, 0), 2.0) - mean * mean
        texture = 25 * np.log1p(np.sqrt(np.maximum(var, 0)))
        h, w = lum.shape
        b = max(4, round(0.015 * min(h, w)))
        ring = np.concatenate([lab[:b].reshape(-1, 3), lab[-b:].reshape(-1, 3),
                               lab[:, :b].reshape(-1, 3), lab[:, -b:].reshape(-1, 3)])
        surface = np.median(ring, axis=0)
        dist = np.sqrt(((lab - surface) ** 2).sum(axis=2))
        self.rgb = rgb
        self.channels = [lum, lab[..., 1], lab[..., 2], hsv[..., 1], texture, dist]
        self.h, self.w = h, w
        grads, self.u8 = [], []
        for c in self.channels:
            gx = cv2.Sobel(c, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(c, cv2.CV_32F, 0, 1, ksize=3)
            scale = float(np.median(np.hypot(gx[::4, ::4], gy[::4, ::4]))) + 4.0   # its typical gradient
            grads += [gx / scale, gy / scale]
            lo, hi = np.percentile(c[::4, ::4], (1, 99))
            self.u8.append(np.clip((c - lo) * 255 / max(hi - lo, 1e-3), 0, 255).astype(np.uint8))
        # features compared across a side: Lab and texture, smoothed a little
        self.features = cv2.GaussianBlur(np.dstack([lab, texture]), (0, 0), 1.2)
        fx = [cv2.Sobel(self.features[..., i], cv2.CV_32F, 1, 0, ksize=3) for i in range(4)]
        fy = [cv2.Sobel(self.features[..., i], cv2.CV_32F, 0, 1, ksize=3) for i in range(4)]
        self.noise = np.array([float(np.median(np.hypot(a[::4, ::4], b_[::4, ::4]))) + 1.0
                               for a, b_ in zip(fx, fy)], np.float32)
        self.grads = np.dstack(grads)                       # x and y gradient of each channel, in turn
        self.distance = cv2.resize(pic.distance.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA)

    def edges(self) -> tuple[np.ndarray, list[tuple[np.ndarray, np.ndarray]], float]:
        """The edge picture at EDGE_SIDE: Canny's thin edges (0/255), each channel's x and y gradient
        there in its own noise units (for coverage), and its pixels per Gradients pixel."""
        k = EDGE_SIDE / max(self.h, self.w)
        mag = None
        small = []
        for c in self.u8:
            c = cv2.medianBlur(cv2.resize(c, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), 5).astype(np.float32)
            gx, gy = cv2.Sobel(c, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(c, cv2.CV_32F, 0, 1, ksize=3)
            g = np.hypot(gx, gy)
            scale = float(np.median(g)) + 2.0
            small.append((gx / scale, gy / scale))
            mag = g / scale if mag is None else np.maximum(mag, g / scale)
        assert mag is not None
        u8 = np.clip(mag * 255 / (float(np.quantile(mag, 0.995)) + 1e-6), 0, 255).astype(np.uint8)
        hi, _ = cv2.threshold(u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        hi = max(hi, 40.0)
        return cv2.Canny(u8, 0.5 * hi, hi), small, k

    def across(self, xs: np.ndarray, ys: np.ndarray, n: np.ndarray) -> np.ndarray:
        """The strongest channel's gradient across the direction n, at the points (any shape)."""
        g = _sample(self.grads, xs, ys).reshape(-1, len(self.channels), 2)
        return np.abs(g[..., 0] * n[0] + g[..., 1] * n[1]).max(axis=1).reshape(xs.shape)


def _sample(img: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """The picture's values at the points, bilinear; shape: the points' shape, then the channels."""
    out = cv2.remap(img, xs.reshape(-1, 1).astype(np.float32), ys.reshape(-1, 1).astype(np.float32),
                    cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return out.reshape(xs.shape + img.shape[2:])


# -- geometry -----------------------------------------------------------------------------------------

def order(q: np.ndarray) -> np.ndarray:
    """Corners as top left, top right, bottom right, bottom left (clockwise on screen)."""
    c = q.mean(axis=0)
    q = q[np.argsort(np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0]))]
    return np.roll(q, -int(np.argmin(q[:, 0] + q[:, 1])), axis=0)


def _outward(quad: np.ndarray, i: int) -> np.ndarray:
    p, q = quad[i], quad[(i + 1) % 4]
    u = (q - p) / (np.linalg.norm(q - p) + 1e-9)
    n = np.array([u[1], -u[0]])
    return n if np.dot(n, (p + q) / 2 - quad.mean(axis=0)) >= 0 else -n


def _meet(l1: np.ndarray, l2: np.ndarray) -> np.ndarray | None:
    x = np.cross(l1, l2)
    return None if abs(x[2]) < 1e-9 else x[:2] / x[2]


def _line(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    return np.cross(np.append(p, 1.0), np.append(q, 1.0))


def corner_angles(quad: np.ndarray) -> list[float]:
    """Each corner's angle in degrees."""
    out = []
    for i in range(4):
        v1, v2 = quad[i - 1] - quad[i], quad[(i + 1) % 4] - quad[i]
        cosv = float(np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-9))
        out.append(math.degrees(math.acos(max(-1.0, min(1.0, cosv)))))
    return out


def squared_size(quad: np.ndarray) -> tuple[float, float]:
    """The print's width and height once squared: the longer of each pair of opposite sides."""
    s = [float(np.linalg.norm(quad[(i + 1) % 4] - quad[i])) for i in range(4)]
    return max(s[0], s[2]), max(s[1], s[3])


def shape_ok(quad: np.ndarray, w: int, h: int, min_area: float = MIN_AREA) -> bool:
    """Big enough, inside the picture, convex, corners near right angles, a print's proportions."""
    if not np.all(np.isfinite(quad)):
        return False
    if quad[:, 0].min() < -1 or quad[:, 1].min() < -1 or quad[:, 0].max() > w or quad[:, 1].max() > h:
        return False
    if abs(cv2.contourArea(quad.astype(np.float32))) < min_area * w * h:
        return False
    if not cv2.isContourConvex(np.round(quad * 4).astype(np.int32)):
        return False
    if max(abs(a - 90) for a in corner_angles(quad)) > MAX_CORNER:
        return False
    a, b = squared_size(quad)
    return max(a, b) / max(min(a, b), 1e-9) <= MAX_RATIO


# -- candidates ---------------------------------------------------------------------------------------

def _from_contours(edges: np.ndarray, w: int, h: int) -> list[np.ndarray]:
    """The closed outlines large enough whose hull simplifies to four corners."""
    cs, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cs:
        hull = cv2.convexHull(c)
        if cv2.contourArea(hull) < 0.8 * MIN_AREA * w * h:
            continue
        peri = cv2.arcLength(hull, True)
        for eps in (0.015, 0.025, 0.04, 0.06):
            ap = cv2.approxPolyDP(hull, eps * peri, True)
            if len(ap) == 4:
                out.append(order(ap.reshape(4, 2).astype(np.float64)))
                break
            if len(ap) < 4:
                break
    return out


def _lines(edges: np.ndarray) -> list[tuple[float, float, int]]:
    """The strongest straight lines (rho, theta, length): long straight runs of edge (probabilistic
    Hough), joined when they lie on the same line, strongest (most edge along them) first."""
    h, w = edges.shape
    segs = cv2.HoughLinesP(edges, 1, math.pi / 360, 25, minLineLength=0.1 * min(h, w), maxLineGap=3)
    if segs is None:
        return []
    found = []
    for x1, y1, x2, y2 in segs[:, 0, :].astype(np.float64):
        theta = math.atan2(x2 - x1, -(y2 - y1)) % math.pi          # the normal's direction
        rho = x1 * math.cos(theta) + y1 * math.sin(theta)
        found.append([rho, theta, math.hypot(x2 - x1, y2 - y1)])
    found.sort(key=lambda r: -r[2])
    groups: list[list[float]] = []                              # rho, theta, total length
    for rho, theta, length in found:
        for gp in groups:
            same = _angle_gap(theta, gp[1]) < math.radians(3)
            r = rho if abs(theta - gp[1]) < math.pi / 2 else -rho   # theta folded across 0/180
            if same and abs(r - gp[0]) < 3 + 0.01 * max(h, w):
                gp[2] += length
                break
        else:
            groups.append([rho, theta, length])
    groups.sort(key=lambda gp: -gp[2])
    return [(gp[0], gp[1], int(gp[2])) for gp in groups[:MAX_LINES]]


def _angle_gap(a: float, b: float) -> float:
    """How far apart two line directions are, folded to 0..90 degrees (radians)."""
    d = abs(a - b) % math.pi
    return min(d, math.pi - d)


def _hline(rho: float, theta: float) -> np.ndarray:
    return np.array([math.cos(theta), math.sin(theta), -rho])


def _from_lines(lines: list[tuple[float, float, int]], w: int, h: int) -> list[np.ndarray]:
    """Quads of four lines: two pairs, each roughly parallel (a print seen at an angle), the pairs
    about a right angle apart, shaped like a print."""
    pairs = []
    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            if _angle_gap(lines[i][1], lines[j][1]) < math.radians(25):
                pairs.append((i, j))
    out = []
    for a in range(len(pairs)):
        for b in range(a + 1, len(pairs)):
            i, j = pairs[a]
            k, m = pairs[b]
            if len({i, j, k, m}) < 4:
                continue
            gap = _angle_gap(lines[i][1], lines[k][1])
            if gap < math.radians(90 - MAX_CORNER):
                continue
            l1, l2, l3, l4 = (_hline(*lines[x][:2]) for x in (i, k, j, m))
            pts = [_meet(l1, l2), _meet(l2, l3), _meet(l3, l4), _meet(l4, l1)]
            if any(p is None for p in pts):
                continue
            q = order(np.array(pts, dtype=np.float64))
            if shape_ok(q, w, h, 0.8 * MIN_AREA):
                out.append(q)
    return out


def _from_grabcut(rgb: np.ndarray) -> list[np.ndarray]:
    """GrabCut's object, told only that the frame's border is surface: its outline as a quad."""
    h, w = rgb.shape[:2]
    k = GRABCUT_SIDE / max(h, w)
    small = cv2.resize(rgb, (max(8, round(w * k)), max(8, round(h * k))), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    mask = np.full((sh, sw), cv2.GC_PR_FGD, np.uint8)
    b = max(2, round(0.02 * min(sh, sw)))
    mask[:b] = mask[-b:] = cv2.GC_BGD
    mask[:, :b] = mask[:, -b:] = cv2.GC_BGD
    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(cv2.cvtColor(small, cv2.COLOR_RGB2BGR), mask, None, bgd, fgd, 3, cv2.GC_INIT_WITH_MASK)
    except cv2.error:  # pragma: no cover - a picture with one colour only
        return []
    fg = ((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(fg)
    if n < 2:
        return []
    big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    cs, _ = cv2.findContours((labels == big).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    hull = cv2.convexHull(max(cs, key=cv2.contourArea))
    peri = cv2.arcLength(hull, True)
    for eps in (0.02, 0.04, 0.06):
        ap = cv2.approxPolyDP(hull, eps * peri, True)
        if len(ap) == 4:
            return [order(ap.reshape(4, 2).astype(np.float64) / k)]
    return [order(cv2.boxPoints(cv2.minAreaRect(hull)).astype(np.float64) / k)]


# -- pulling a quad onto its edges, and measuring it --------------------------------------------------

def refine(gr: Gradients, quad: np.ndarray, reach: float, segments: int = 6) -> np.ndarray:
    """Each side moved, within reach, to where the change across it is strongest, segment by segment;
    the segments' points give the side's line (up to two that disagree are left out); the corners
    are where the lines meet."""
    lines = []
    ts = np.arange(-reach, reach + 0.5, 0.5)
    for i in range(4):
        p, q = quad[i], quad[(i + 1) % 4]
        if np.hypot(*(q - p)) < 8:
            return quad
        n = _outward(quad, i)
        a = 0.06 + 0.88 * (np.arange(12 * segments) + 0.5) / (12 * segments)
        base = p[None, :] + a[:, None] * (q - p)[None, :]
        xs = base[:, 0][None, :] + ts[:, None] * n[0]            # offsets by points along the side
        ys = base[:, 1][None, :] + ts[:, None] * n[1]
        prof = gr.across(xs, ys, n).reshape(len(ts), segments, 12).mean(axis=2)
        best = ts[np.argmax(prof, axis=0)]
        pa = base.reshape(segments, 12, 2).mean(axis=1) + best[:, None] * n[None, :]
        for _ in range(2):                  # drop up to two segments that disagree (a thumb, a glare spot)
            if len(pa) < 4:
                break
            resid = []
            for m in range(len(pa)):
                vx, vy, x0, y0 = cv2.fitLine(np.delete(pa, m, axis=0).astype(np.float32), cv2.DIST_L2, 0, 0.01, 0.01).ravel()
                resid.append(abs((pa[m, 0] - x0) * vy - (pa[m, 1] - y0) * vx))
            if max(resid) <= 1.5:
                break
            pa = np.delete(pa, int(np.argmax(resid)), axis=0)
        vx, vy, x0, y0 = cv2.fitLine(pa.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        lines.append(_line(np.array([x0, y0]), np.array([x0 + vx, y0 + vy])))
    out = [_meet(lines[i - 1], lines[i]) for i in range(4)]
    return quad if any(m is None for m in out) else order(np.array(out))


def measure(gr: Gradients, quad: np.ndarray, piece: bool = False) -> dict[str, float]:
    """Per side: `edge`, the share of its length where the change across it stands out; `ridge`, the
    change across it against the change 4 to 9 pixels off it, both sides; `change`, the colour and
    texture step between strips 2 to 6 pixels inside and outside, in noise units (lower quartile of 8
    segments, so it must hold all along). The weakest side's value of each is given; with `contrast`,
    `inside` and `outside` (region_contrast, surface_share; `piece`: the quad is a piece's) and the shape."""
    edge, ridge, change = [], [], []
    on_t = np.array([-1.5, -0.75, 0, 0.75, 1.5])
    off_t = np.array([-9, -8, -7, -6, -5, -4, 4, 5, 6, 7, 8, 9], np.float64)
    strip_t = np.array([-6, -5, -4, -3, -2, 2, 3, 4, 5, 6], np.float64)        # inside first
    a = np.linspace(0.05, 0.95, 48)
    a8 = (0.04 + 0.92 * (np.arange(64) + 0.5) / 64)                            # 8 segments of 8
    for i in range(4):
        p, q = quad[i], quad[(i + 1) % 4]
        n = _outward(quad, i)
        base = p[None, :] + a[:, None] * (q - p)[None, :]
        ts = np.concatenate([on_t, off_t])
        g = gr.across(base[:, 0][None, :] + ts[:, None] * n[0], base[:, 1][None, :] + ts[:, None] * n[1], n)
        on, away = g[:len(on_t)].max(axis=0), g[len(on_t):].mean(axis=0)
        edge.append(float(np.mean(on > np.maximum(2.0, 1.5 * away))))
        ridge.append(float(np.median(on) / (np.median(away) + 0.25)))
        b8 = p[None, :] + a8[:, None] * (q - p)[None, :]
        f = _sample(gr.features, b8[:, 0][None, :] + strip_t[:, None] * n[0],
                    b8[:, 1][None, :] + strip_t[:, None] * n[1]).reshape(len(strip_t), 8, 8, 4)
        step = (f[:5].mean(axis=(0, 2)) - f[5:].mean(axis=(0, 2))) / gr.noise           # 8 segments by 4 features
        change.append(float(np.quantile(np.linalg.norm(step, axis=1), 0.25)))
    w, h = squared_size(quad)
    inside, outside = surface_share(gr, quad, piece)
    return {"area": abs(cv2.contourArea(quad.astype(np.float32))) / (gr.w * gr.h),
            "corner": max(abs(x - 90) for x in corner_angles(quad)),
            "ratio": max(w, h) / max(min(w, h), 1e-9),
            "edge": min(edge), "ridge": min(ridge), "change": min(change),
            "contrast": region_contrast(gr, quad), "inside": inside, "outside": outside,
            "strength": float(np.mean(edge) + 0.1 * min(np.mean(ridge), 6) + 0.05 * min(np.mean(change), 10))}


def surface_share(gr: Gradients, quad: np.ndarray, piece: bool = False) -> tuple[float, float]:
    """How much of a thin band just inside, and of one just outside, each side looks like the surface
    learnt from the picture's outer ring (the print finder's backdrop model; inside, not what
    Picture.not_surface clears, by its rule for a piece's quad when `piece`): the most of any side
    inside, the least of any side outside. A quad
    cut short inside the print has a side with picture outside it; one reaching past the print has a
    side with surface inside it."""
    a = np.linspace(0.05, 0.95, 40)
    t = np.array([-10, -7, -4, 4, 7, 10], np.float64)
    inside, outside = [], []
    for i in range(4):
        p, q = quad[i], quad[(i + 1) % 4]
        n = _outward(quad, i)
        base = p[None, :] + a[:, None] * (q - p)[None, :]
        xs, ys = base[:, 0][None, :] + t[:, None] * n[0], base[:, 1][None, :] + t[:, None] * n[1]
        like = _sample(gr.distance, xs, ys) < gr.pic.threshold
        like[:3] &= ~gr.pic.not_surface((xs[:3] / gr.k, ys[:3] / gr.k), (xs[3:] / gr.k, ys[3:] / gr.k), piece)
        inside.append(float(like[:3].mean()))
        outside.append(float(like[3:].mean()))
    return max(inside), min(outside)


def region_contrast(gr: Gradients, quad: np.ndarray, depth: float = 0.12) -> float:
    """How unlike the band just inside the quad is the band just outside it (each `depth` of the quad's
    size deep), in colour and texture: the largest of the per-feature differences of mean and spread,
    each against the two bands' pooled spread. A print on a surface differs from it; a quad drawn on
    a patterned cloth or a building's windows has the same thing inside and out."""
    f = gr.features[::2, ::2]
    h, w = f.shape[:2]
    q = quad / 2
    c = q.mean(axis=0)
    masks = []
    for scale in (1 - depth, 1.0, 1 + depth):
        m = np.zeros((h, w), np.uint8)
        cv2.fillPoly(m, [np.round(c + (q - c) * scale).astype(np.int32)], 1)
        masks.append(m.astype(bool))
    inner, outer = masks[1] & ~masks[0], masks[2] & ~masks[1]
    if inner.sum() < 50 or outer.sum() < 50:
        return 0.0
    fi, fo = f[inner], f[outer]
    mi, mo, si, so = fi.mean(axis=0), fo.mean(axis=0), fi.std(axis=0), fo.std(axis=0)
    pooled = np.sqrt((si ** 2 + so ** 2) / 2) + gr.noise / 4
    spread = np.abs(np.log((si + 1) / (so + 1)))
    return float(max(np.max(np.abs(mi - mo) / pooled), 2 * np.max(spread)))


def polish(gr: Gradients, quad: np.ndarray) -> np.ndarray:
    """The quad's sides pulled, a little, onto the edge where it is visible (a thumb or a glare spot
    over part of a side is left out of the line); kept only when every side is at least as clear an
    edge as before, with the surface outside it (POLISH_OUTSIDE: so a side never moves in from a
    white paper border onto the picture inside it)."""
    size = math.sqrt(abs(cv2.contourArea(quad.astype(np.float32))))
    q2 = order(quad)
    for reach in (0.03 * size + 2, 0.008 * size + 1.5):
        q2 = refine(gr, q2, reach, segments=8)
    if not shape_ok(q2, gr.w, gr.h, 0.0):
        return quad
    before, after = measure(gr, order(quad)), measure(gr, q2)
    if after["edge"] >= before["edge"] and after["outside"] >= max(before["outside"] - 0.02, POLISH_OUTSIDE) \
            and after["strength"] > before["strength"]:
        return q2
    return quad


def is_print_edge(m: dict[str, float], min_area: float = MIN_AREA) -> bool:
    """All four sides are clear edges with a change across them, and the quad could be a print."""
    return (m["area"] >= min_area and m["corner"] <= MAX_CORNER and m["ratio"] <= MAX_RATIO
            and m["edge"] >= MIN_EDGE and m["ridge"] >= MIN_RIDGE and m["change"] >= MIN_CHANGE
            and m["contrast"] >= MIN_CONTRAST and m["outside"] >= MIN_OUTSIDE and m["inside"] <= MAX_INSIDE
            and (m["outside"] >= WEAK_OUTSIDE or m["contrast"] >= MIN_CONTRAST_WEAK))


def coverage(small: list[tuple[np.ndarray, np.ndarray]], quad: np.ndarray) -> float:
    """On the edge picture (its channels' gradients `small`): the weakest side's share of its length
    where some channel changes clearly across it (within a pixel of it)."""
    h, w = small[0][0].shape
    worst = 1.0
    a = np.linspace(0.05, 0.95, 32)
    for i in range(4):
        p, q = quad[i], quad[(i + 1) % 4]
        n = _outward(quad, i)
        best = np.zeros(len(a), np.float32)
        for t in (-1.0, 0.0, 1.0):
            xs = np.clip(np.round(p[0] + a * (q[0] - p[0]) + t * n[0]).astype(int), 0, w - 1)
            ys = np.clip(np.round(p[1] + a * (q[1] - p[1]) + t * n[1]).astype(int), 0, h - 1)
            for gx, gy in small:
                best = np.maximum(best, np.abs(gx[ys, xs] * n[0] + gy[ys, xs] * n[1]))
        worst = min(worst, float(np.mean(best > 3.0)))
        if worst < MIN_COVER:
            break
    return worst


def _dedupe(qs: list[np.ndarray], gap: float) -> list[np.ndarray]:
    """The quads without near repeats (every corner within gap of another quad's)."""
    out: list[np.ndarray] = []
    for q in qs:
        if all(np.abs(q - o).max() > gap for o in out):
            out.append(q)
    return out


def quads(gr: Gradients, source: str = "edges") -> list[tuple[np.ndarray, dict[str, float]]]:
    """The scanner path's quads shaped like a print, each pulled onto its edges, with its measures.
    source "edges": the outlines and straight lines of the edge picture (the best covered MAX_TRIED);
    "grabcut": GrabCut's outline."""
    w, h = gr.w, gr.h
    size = math.sqrt(w * h)
    if source == "grabcut":
        raw = _from_grabcut(gr.rgb)
    else:
        edges, small, k = gr.edges()
        eh, ew = edges.shape
        closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        raw = _dedupe(_from_contours(closed, ew, eh) + _from_lines(_lines(edges), ew, eh), 0.02 * EDGE_SIDE)
        scored = sorted(((coverage(small, q), i) for i, q in enumerate(raw)), reverse=True)
        raw = [raw[i] / k for c, i in scored if c >= MIN_COVER][:MAX_TRIED]
    out: list[tuple[np.ndarray, dict[str, float]]] = []
    for q in raw:
        if not shape_ok(q, w, h, 0.8 * MIN_AREA):
            continue
        for reach in (0.015 * size + 2, 0.005 * size + 1.5):
            q = refine(gr, q, reach)
        if shape_ok(q, w, h) and all(np.abs(q - o).max() > 1.5 for o, _ in out):
            out.append((q, measure(gr, q)))
    return out
