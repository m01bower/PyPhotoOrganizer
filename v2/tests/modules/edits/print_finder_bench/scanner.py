"""The print finder benchmark's scanner-app cases (Crop for me, CC-049): generated, never the operator's photos.

What: cases(split): borderless prints photographed with a phone the way a receipt is scanned with a
scanner app: lying on dark wood, black cloth, a grey desk, a granite counter or a patterned
tablecloth, filling 20 to 85% of the picture (up to about 1% from its edge), turned 0 to 25 degrees, seen at an angle (keystone up
to 20 degrees), with light, mid or very dark content, and one hazard each: none, a soft shadow over
one side, a glare spot, a finger over one corner, a curled print (bowed edges), JPEG at quality 60,
or low light with noise. Also the same surfaces with no print, for the false-positive rate.
Why: the operator's verdict on the first print finder (2026-12-17): "Crop for me found no borders ...
not all pictures have big white borders, but if the photo is put on a dark surface it should find
it. Like if you scan receipts." The first benchmark's prints were mostly mid-toned on lighter
desks and small in the frame; these are the cases a scanner app is good at.
Outcome: Case objects (group "scan", or "scan_none" with no print) that generate.make() draws, each
knowing its true corners; notes is "<content> <hazard>".
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from tests.modules.edits.print_finder_bench import generate as g

SURFACES = ("dark_wood", "black_cloth", "grey_desk", "granite_counter", "tablecloth")
CONTENTS = ("light", "mid", "dark")
HAZARDS = ("plain", "shadow", "glare", "finger", "curl", "jpeg60", "lowlight")
CONTENT_MEAN = {"light": (150, 200), "mid": (90, 130), "dark": (28, 55)}   # the print's mean grey level


# -- the surfaces -----------------------------------------------------------------

def surface(rng: np.random.Generator, kind: str, h: int, w: int) -> np.ndarray:
    if kind == "dark_wood":
        return g.wood(rng, h, w, "wood_dark") * rng.uniform(0.6, 1.0)
    if kind == "black_cloth":
        base = rng.uniform(14, 34)
        u, v = g._rotated_coords(h, w, rng.uniform(-30, 30))
        weave = np.sin(u * 2 * math.pi / 3.2) * np.sin(v * 2 * math.pi / 3.2)
        folds = g.smooth_noise(rng, h, w, 5)
        f = 1 + 0.15 * weave + 0.25 * folds + 0.08 * rng.normal(0, 1, (h, w)).astype(np.float32)
        return (base * f)[..., None] * np.array([1.0, 1.0, rng.uniform(1.0, 1.15)], np.float32)
    if kind == "grey_desk":
        base = np.array([1, 1, 1], np.float32) * rng.uniform(95, 165) + rng.normal(0, 4, 3).astype(np.float32)
        fine = cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 0.8)
        f = 1 + 0.03 * fine + 0.04 * g.smooth_noise(rng, h, w, 4)
        return base[None, None, :] * f[..., None]
    if kind == "granite_counter":
        return g.granite(rng, h, w)
    return tablecloth(rng, h, w)


def tablecloth(rng: np.random.Generator, h: int, w: int) -> np.ndarray:
    """A gingham check or a small repeated flower print, with folds."""
    light = np.array(rng.choice([(235, 232, 222), (245, 240, 225)]), np.float32)
    dark = np.array(rng.choice([(170, 40, 45), (40, 70, 150), (50, 110, 60), (120, 80, 50)]), np.float32)
    u, v = g._rotated_coords(h, w, rng.uniform(-20, 20))
    if rng.random() < 0.6:                          # gingham: stripes both ways, darker where they cross
        p = rng.uniform(18, 45)
        a = (np.floor(u / p) % 2).astype(np.float32)
        b = (np.floor(v / p) % 2).astype(np.float32)
        t = 0.5 * a + 0.5 * b
    else:                                           # flowers on a plain ground
        p = rng.uniform(30, 60)
        du, dv = (u % p) - p / 2, (v % p) - p / 2
        r = np.hypot(du, dv)
        petals = 0.5 + 0.5 * np.cos(5 * np.arctan2(dv, du))
        t = ((r < p * 0.32 * (0.6 + 0.4 * petals)) & (r > p * 0.06)).astype(np.float32)
    t = cv2.GaussianBlur(t, (0, 0), 0.8)
    out = light[None, None, :] * (1 - t[..., None]) + dark[None, None, :] * t[..., None]
    out *= (1 + 0.1 * g.smooth_noise(rng, h, w, 4))[..., None]
    return out


# -- the print ---------------------------------------------------------------------

def content(rng: np.random.Generator, h: int, w: int, tone: str) -> np.ndarray:
    """A borderless photo-like picture whose mean grey level is in the tone's range."""
    look = "colour" if rng.random() < 0.7 else "sepia"
    pic = g.scene(rng, h, w, look)
    lo, hi = CONTENT_MEAN[tone]
    target = rng.uniform(lo, hi)
    mean = float(pic.mean())
    if tone == "dark":                              # a dim, muddy night or indoor scene, close to a dark desk's colour
        grey = pic.mean(axis=2, keepdims=True)
        warm = np.array([1.0, 0.85, 0.7], np.float32) * rng.uniform(0.9, 1.1, 3).astype(np.float32)
        pic = 0.35 * pic + 0.65 * grey * warm
        pic = pic * (target / max(float(pic.mean()), 1.0))
    else:
        pic = pic + (target - mean)
    return np.clip(pic, 0, 255)


def bowed(pic: np.ndarray, bow: float) -> tuple[np.ndarray, np.ndarray, int]:
    """The print curled: its top and bottom edges bow outwards by `bow` of its height in the middle,
    corners in place. Returns the picture and its alpha on a canvas padded by `pad` rows each side."""
    h, w = pic.shape[:2]
    pad = int(math.ceil(bow * h)) + 2
    hh = h + 2 * pad
    yy, xx = np.mgrid[0:hh, 0:w].astype(np.float32)
    s = bow * h * np.sin(np.pi * (xx + 0.5) / w)           # how far the edge moves at this x
    v = yy - pad                                             # rows of the padded canvas in print rows
    # forward: row r goes to r + s * (2r/h - 1); inverse for each canvas row
    src = (v + s) / (1 + 2 * s / h)
    a = np.ones((h, w), np.float32)
    out = cv2.remap(pic.astype(np.float32), xx, src, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    alpha = cv2.remap(a, xx, src, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    return out, alpha, pad


def make(case: g.Case) -> tuple[np.ndarray, list[g.Quad], int]:
    """The picture (uint8 RGB), its true quads and its JPEG quality."""
    rng = np.random.default_rng(case.seed)
    w, h = g.SIZES[case.seed % 3]
    canvas = surface(rng, case.background, h, w).astype(np.float32)
    tone, hazard = (case.notes.split() + ["plain"])[:2] if case.notes else ("mid", "plain")
    quads: list[g.Quad] = []
    if case.group == "scan":
        q, canvas = _put_down(rng, canvas, tone, hazard)
        quads.append([(float(x), float(y)) for x, y in q])
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    gdir = rng.uniform(0, 2 * math.pi)
    light = 1 + rng.uniform(0.05, 0.35) * ((xx / w - 0.5) * math.cos(gdir) + (yy / h - 0.5) * math.sin(gdir))
    light *= 1 - rng.uniform(0.05, 0.25) * ((xx / w - 0.5) ** 2 + (yy / h - 0.5) ** 2) * 2
    canvas = canvas * light[..., None]
    quality = int(rng.integers(75, 93))
    if hazard == "lowlight":
        canvas = canvas * rng.uniform(0.3, 0.45)
        canvas += rng.normal(0, rng.uniform(5, 10), canvas.shape[:2]).astype(np.float32)[..., None]
        canvas += rng.normal(0, rng.uniform(2, 5), canvas.shape).astype(np.float32)
    else:
        canvas += rng.normal(0, rng.uniform(1.5, 4), canvas.shape).astype(np.float32)
    if hazard == "jpeg60":
        quality = 60
    return np.clip(canvas, 0, 255).astype(np.uint8), quads, quality


def _put_down(rng: np.random.Generator, canvas: np.ndarray, tone: str, hazard: str) -> tuple[np.ndarray, np.ndarray]:
    h, w = canvas.shape[:2]
    focal = rng.uniform(0.75, 1.3) * max(h, w)   # a phone's wide lens
    for _ in range(400):
        share = rng.uniform(0.2, 0.85)
        aspect = float(rng.choice([1.5, 4 / 3, 1.4, 1.25, 1.0]))
        if rng.random() < 0.5:
            aspect = 1 / aspect
        ph = math.sqrt(share * w * h / aspect)
        pw = ph * aspect
        q = g.projected(rng, pw, ph, rng.uniform(0, 25) * rng.choice([-1, 1]), rng.uniform(0, 20), focal)
        span = q.max(axis=0) - q.min(axis=0)
        margin = rng.uniform(0.008, 0.04) * min(h, w)
        if span[0] <= w - 2 * margin and span[1] <= h - 2 * margin:
            break
    cx = rng.uniform(margin - q[:, 0].min(), w - margin - q[:, 0].max())
    cy = rng.uniform(margin - q[:, 1].min(), h - margin - q[:, 1].max())
    q = q + np.array([cx, cy])
    sw, sh = max(8, round(pw)), max(8, round(ph))
    pic = content(rng, sh, sw, tone)
    pad = 0
    alpha_src = np.ones((sh, sw), np.float32)
    if hazard == "curl":
        pic, alpha_src, pad = bowed(pic, rng.uniform(0.008, 0.02))
    src = np.array([[0, pad], [sw, pad], [sw, pad + sh], [0, pad + sh]], np.float32)
    m = cv2.getPerspectiveTransform(src, q.astype(np.float32))
    alpha = cv2.warpPerspective(alpha_src, m, (w, h), flags=cv2.INTER_LINEAR)
    # the print's own contact shadow, slight
    s = 0.006 * min(h, w) * rng.uniform(0.5, 1.5)
    shift = np.float32([[1, 0, s * rng.uniform(-1, 1)], [0, 1, s * rng.uniform(0.2, 1)]])
    shadow = cv2.GaussianBlur(cv2.warpAffine(alpha, shift, (w, h)), (0, 0), max(1.0, s))
    canvas = canvas * (1 - rng.uniform(0.1, 0.3) * shadow)[..., None]
    warped = cv2.warpPerspective(pic, m, (w, h), flags=cv2.INTER_LINEAR)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    if hazard == "glare":                           # a bright spot on the glossy print, near an edge or inside
        t = rng.uniform(0.15, 0.85, 2)
        gx, gy = q[0] + t[0] * (q[1] - q[0]) + t[1] * (q[3] - q[0])
        g_ = np.exp(-(((xx - gx) / (rng.uniform(0.06, 0.15) * pw)) ** 2 + ((yy - gy) / (rng.uniform(0.05, 0.1) * ph)) ** 2))
        warped = warped + (255 - warped) * (rng.uniform(0.7, 0.95) * g_)[..., None]
    canvas = canvas * (1 - alpha[..., None]) + warped * alpha[..., None]
    if hazard == "shadow":                          # a soft shadow (a hand or the phone) over one side
        i = int(rng.integers(0, 4))
        a, b = q[i], q[(i + 1) % 4]
        n = np.array([b[1] - a[1], a[0] - b[0]])
        n /= np.linalg.norm(n) + 1e-9
        if np.dot(n, (a + b) / 2 - q.mean(axis=0)) < 0:
            n = -n                                  # n points out of the print through side i
        depth = rng.uniform(0.1, 0.35) * min(pw, ph)
        d = (xx - a[0]) * n[0] + (yy - a[1]) * n[1] + depth
        soft = rng.uniform(0.03, 0.08) * min(h, w)
        shade = 1 - rng.uniform(0.35, 0.6) / (1 + np.exp(-d / soft))
        canvas = canvas * shade[..., None]
    if hazard == "finger":                          # a thumb over one corner, coming in from outside
        i = int(rng.integers(0, 4))
        c = q[i]
        out = c - q.mean(axis=0)
        out /= np.linalg.norm(out) + 1e-9
        length, width = rng.uniform(0.07, 0.11) * min(h, w), rng.uniform(0.035, 0.05) * min(h, w)
        tip = c - out * rng.uniform(0.8, 1.6) * width
        centre = tip + out * length
        u = (xx - centre[0]) * out[0] + (yy - centre[1]) * out[1]
        v = -(xx - centre[0]) * out[1] + (yy - centre[1]) * out[0]
        f = (u / length) ** 2 + (v / width) ** 2
        mask = cv2.GaussianBlur((f < 1).astype(np.float32), (0, 0), 1.2)
        skin = np.array(rng.choice([(225, 180, 150), (190, 140, 110), (140, 95, 70)]), np.float32)
        skin_img = skin[None, None, :] * (0.85 + 0.2 * np.clip(1 - f, 0, 1))[..., None]
        canvas = canvas * (1 - mask[..., None]) + skin_img * mask[..., None]
    return q, canvas


def cases(split: str = "dev", per: int = 2, none_per_surface: int = 10) -> list[g.Case]:
    """`per` cases of each surface, content and hazard (5 x 3 x 7 x per), and `none_per_surface` photos
    of each surface with no print. The splits differ only in their seeds; "holdout" is the one reported."""
    base = {"dev": 0, "test": 100_000, "holdout": 200_000}[split]
    out = []
    seed = 50_000 + base
    for s in SURFACES:
        for c in CONTENTS:
            for hz in HAZARDS:
                for i in range(per):
                    seed += 1
                    out.append(g.Case(f"scan_{s}_{c}_{hz}_{i}", s, "scan", seed, notes=f"{c} {hz}"))
        for i in range(none_per_surface):
            seed += 1
            hz = ("plain", "lowlight", "shadow", "jpeg60")[i % 4]
            out.append(g.Case(f"scannone_{s}_{i:02d}", s, "scan_none", seed, notes=f"mid {hz}"))
    return out
