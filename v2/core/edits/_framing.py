"""Crop for me, better framing (CC-028): crops that place the subject well.

What: suggest(img, clean) finds the subject of a picture (the faces, else the most eye-catching
part) and, for the picture's own shape and 4:3, 3:2, 16:9 and square, the crop that puts it on
the thirds or in the centre, as suits it.
Why: the operator asked for a "Crop for me" that improves the framing (2026-12-17).
Outcome: one Framing per shape that fits, inside the clean box (no empty corners); none when no
subject stands out. Rules: a face is never cut (each face is kept whole with a margin round it);
a crop keeps at least MIN_KEEP of the picture unless the subject is tiny, or the shape cannot.

Offline only: faces come from OpenCV's own Haar cascade file, shipped inside opencv-python-
headless (cv2.data); the eye-catching part from two saliency maps computed here with numpy
(spectral residual, Hou and Zhang 2007, and colour distinctness, Achanta et al. 2009). Nothing
is ever downloaded.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from core.edits._autocrop import Box

SHAPES = (("as_taken", None), ("4:3", 4 / 3), ("3:2", 3 / 2), ("16:9", 16 / 9), ("square", 1.0))
FACE_FILE = "haarcascade_frontalface_alt2.xml"
MIN_FACE = 0.06          # smallest face, as a fraction of the picture's short side
FACE_MARGIN = 0.25       # kept round each face, as a fraction of its size
SALIENT_SIDE = 160       # the saliency maps work at this long side
STANDS_OUT = 3.0         # the subject's saliency over the picture's mean, or there is no subject
MIN_KEEP = 0.70
TINY = 0.03              # a subject under this share of the picture may be cropped closer
TINY_KEEP = 0.45
SAME_SHAPE = 0.01
NO_CHANGE = 0.97         # an own-shape crop keeping more than this share of the picture is not offered
LOSS_WEIGHT = 0.25       # how much a smaller crop costs against a better placement


@dataclass(frozen=True)
class Framing:
    shape: str
    orientation: str | None
    box: Box
    reason: str


@dataclass(frozen=True)
class Subject:
    point: tuple[float, float]       # the point to place
    box: Box                         # what must stay inside the crop
    faces: int                       # 0: the eye-catching part


_cascade: cv2.CascadeClassifier | None = None
_cascade_lock = threading.RLock()


def _faces_detector() -> cv2.CascadeClassifier:
    global _cascade
    with _cascade_lock:
        if _cascade is None:
            _cascade = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, FACE_FILE))
            if _cascade.empty():  # pragma: no cover - the file ships inside opencv-python-headless
                raise RuntimeError(f"the face detector {FACE_FILE} is missing from OpenCV")
        # detectMultiScale is not safe to share between threads
        return _cascade


def find_faces(img: Image.Image) -> list[Box]:
    grey = cv2.equalizeHist(np.asarray(img.convert("L"), dtype=np.uint8))
    side = max(24, int(MIN_FACE * min(grey.shape)))
    with _cascade_lock:
        found = _faces_detector().detectMultiScale(grey, scaleFactor=1.1, minNeighbors=5, minSize=(side, side))
    return [(float(x), float(y), float(x + fw), float(y + fh)) for x, y, fw, fh in found]


def saliency(img: Image.Image) -> np.ndarray:
    """A 0..1 map of how eye-catching each part is, at SALIENT_SIDE."""
    small = img.convert("RGB")
    small.thumbnail((SALIENT_SIDE, SALIENT_SIDE), Image.Resampling.BILINEAR)
    rgb = np.asarray(small, dtype=np.uint8)
    # spectral residual: what the log spectrum has that its smoothed self lacks
    grey = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    f = np.fft.fft2(grey)
    log_amp = np.log(np.abs(f) + 1e-6)
    residual = log_amp - cv2.blur(log_amp.astype(np.float32), (3, 3))
    sr = np.abs(np.fft.ifft2(np.exp(residual + 1j * np.angle(f)))) ** 2
    # colour distinctness: how far each blurred pixel is from the picture's mean colour (Lab)
    lab = cv2.cvtColor(cv2.GaussianBlur(rgb, (5, 5), 0), cv2.COLOR_RGB2LAB).astype(np.float32)
    ft = np.linalg.norm(lab - lab.reshape(-1, 3).mean(axis=0), axis=2)
    out = np.zeros_like(grey)
    for m in (sr, ft):
        m = cv2.GaussianBlur(m.astype(np.float32), (0, 0), max(1.0, min(grey.shape) / 40))
        span = float(m.max() - m.min())
        if span > 1e-6:
            out += (m - m.min()) / span
    return out / 2


def find_subject(img: Image.Image, clean: Box) -> Subject | None:
    faces = [f for f in find_faces(img)
             if f[0] >= clean[0] - 1 and f[1] >= clean[1] - 1 and f[2] <= clean[2] + 1 and f[3] <= clean[3] + 1]
    if faces:
        xs0, ys0, xs1, ys1 = zip(*faces)
        box = (min(xs0), min(ys0), max(xs1), max(ys1))
        size = max(max(f[2] - f[0] for f in faces), 1.0)
        m = FACE_MARGIN * size
        keep = (max(clean[0], box[0] - m), max(clean[1], box[1] - m), min(clean[2], box[2] + m),
                min(clean[3], box[3] + m))
        weights = [(f[2] - f[0]) ** 2 for f in faces]
        cx = sum(w * (f[0] + f[2]) / 2 for w, f in zip(weights, faces)) / sum(weights)
        cy = sum(w * (f[1] * 0.6 + f[3] * 0.4) for w, f in zip(weights, faces)) / sum(weights)  # eye line
        return Subject((cx, cy), keep, len(faces))
    sal = saliency(img)
    sh, sw = sal.shape
    scale = img.width / sw
    x0, y0, x1, y1 = (int(clean[0] / scale), int(clean[1] / scale), int(np.ceil(clean[2] / scale)),
                      int(np.ceil(clean[3] / scale)))
    inside = sal[y0:y1, x0:x1]
    if inside.size == 0:
        return None
    mask = (inside >= max(0.5 * float(inside.max()), float(inside.mean()) + 2 * float(inside.std()))).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n < 2:
        return None
    mass = np.array([float(inside[labels == i].sum()) for i in range(1, n)])
    keep_labels = [i + 1 for i in range(n - 1) if mass[i] >= 0.5 * mass.max()]
    region = np.isin(labels, keep_labels)
    if region.all() or float(inside[region].mean()) < STANDS_OUT * float(inside[~region].mean()):
        return None   # nothing stands out clearly from the rest
    ys, xs = np.nonzero(region)
    wts = inside[ys, xs]
    cx = (float((xs * wts).sum() / wts.sum()) + 0.5 + x0) * scale
    cy = (float((ys * wts).sum() / wts.sum()) + 0.5 + y0) * scale
    box = ((xs.min() + x0) * scale, (ys.min() + y0) * scale, (xs.max() + 1 + x0) * scale, (ys.max() + 1 + y0) * scale)
    return Subject((cx, cy), box, 0)


def _targets(rel: float, extent: float, crop: float, faces_up: bool) -> list[float]:
    """Where along a side (fraction of the crop) the subject's point may go. rel is where it sits
    now (fraction of the clean box), extent its size: the centre for a large or central subject,
    else the third on its own side; faces go on the upper third."""
    if extent >= 0.45 * crop:
        return [0.5]
    if faces_up:
        return [1 / 3]
    return [0.5] if abs(rel - 0.5) < 0.08 else [1 / 3 if rel < 0.5 else 2 / 3]


def _place(p: float, need: tuple[float, float], lo: float, hi: float, size: float, target: float) -> float | None:
    """The crop's start along one side: the point at target, kept inside lo..hi and round need."""
    first, last = max(lo, need[1] - size), min(hi - size, need[0])
    if first > last + 1e-6:
        return None
    return min(max(p - target * size, first), last)


def _words(subject: Subject, tx: float, ty: float) -> str:
    who = {0: "the main subject", 1: "the face", 2: "the two faces", 3: "the three faces"}.get(
        subject.faces, f"the {subject.faces} faces")
    h = "left" if tx < 5 / 12 else "right" if tx > 7 / 12 else ""
    v = "upper" if ty < 5 / 12 else "lower" if ty > 7 / 12 else ""
    if not h and not v:
        return f"Centres {who}"
    if h and v:
        return f"Puts {who} on the {v} {h} third"
    return f"Puts {who} on the {h or v} third"


def frame_subject(subject: Subject, ratio: float, clean: Box, area: float) -> tuple[Box, float, float] | None:
    """The best crop of this ratio inside clean: the subject's point nearest its target place, with
    as little cut away as may be. Returns the box and where the point lands in it (fractions), or
    None when it cannot fit."""
    cl, ct, cr, cb = clean
    bw, bh = cr - cl, cb - ct
    fw = min(bw, bh * ratio)
    fh = fw / ratio
    sb = subject.box
    tiny = (sb[2] - sb[0]) * (sb[3] - sb[1]) < TINY * area
    floor = min((TINY_KEEP if tiny else MIN_KEEP) * area, fw * fh)
    best: tuple[float, Box, float, float] | None = None
    for i in range(13):
        k = 1 - (1 - (floor / (fw * fh)) ** 0.5) * i / 12
        w, h = fw * k, fh * k
        px, py = subject.point
        for tx in _targets((px - cl) / bw, sb[2] - sb[0], w, False):
            for ty in _targets((py - ct) / bh, sb[3] - sb[1], h, subject.faces > 0):
                x = _place(px, (sb[0], sb[2]), cl, cr, w, tx)
                y = _place(py, (sb[1], sb[3]), ct, cb, h, ty)
                if x is None or y is None:
                    continue
                miss = float(np.hypot((px - x) / w - tx, (py - y) / h - ty))
                score = miss + LOSS_WEIGHT * (1 - k * k)
                if best is None or score < best[0] - 1e-9:
                    best = (score, (x, y, x + w, y + h), (px - x) / w, (py - y) / h)
    return None if best is None else (best[1], best[2], best[3])


def suggest(img: Image.Image, clean: Box) -> tuple[list[Framing], str | None]:
    """The framing crops for a picture (the crop tool's frame, any size) inside its clean box."""
    subject = find_subject(img, clean)
    if subject is None:
        return [], "No clear subject was found to frame."
    area = float(img.width * img.height)
    own = (clean[2] - clean[0]) / (clean[3] - clean[1])
    wide = own >= 1
    out = []
    for shape, r in SHAPES:
        ratio = own if r is None else (r if wide else 1 / r)
        if r is not None and abs(ratio / own - 1) < SAME_SHAPE:
            continue                       # the same as the photo's own shape
        placed = frame_subject(subject, ratio, clean, area)
        if placed is None:
            continue
        box, tx, ty = placed
        if r is None and (box[2] - box[0]) * (box[3] - box[1]) > NO_CHANGE * (clean[2] - clean[0]) * (clean[3] - clean[1]):
            continue                       # the photo's own framing already does
        orientation = None if shape in ("as_taken", "square") else ("wide" if wide else "tall")
        out.append(Framing(shape, orientation, box, _words(subject, tx, ty)))
    return out, None if out else "The subject cannot be framed in these shapes without cutting it."
