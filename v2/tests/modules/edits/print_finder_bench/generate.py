"""The print finder benchmark's pictures (Crop for me, CC-028): generated, never the operator's photos.

What: cases(): every benchmark case, made on demand from its seed. A case is a photo-like print (or
2 to 4 of them) composited onto a desk, carpet, fabric, granite, scanner glass or a scanner lid,
turned 0 to 25 degrees, seen at an angle (keystone up to about 15 degrees), with a lighting
gradient, a soft shadow, sensor noise and JPEG; or an ordinary photo with no print at all.
Why: the operator's verdict on the first two print finders was "it just guesses and does not find a
picture on a desk top with a brown background"; this is the test bed the finder is chosen on.
Outcome: each Case knows its four true corners per print (top left, top right, bottom right,
bottom left, in pixels), so a finder is scored by IoU and corner error, and the "no print" cases
by how often a finder wrongly finds one.
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image

Quad = list[tuple[float, float]]

DESK = ("wood_light", "wood_mid", "wood_dark", "carpet", "fabric", "granite")
SCANNER = ("glass_white", "glass_grey", "lid_black")
BACKGROUNDS = DESK + SCANNER


@dataclass
class Case:
    name: str
    background: str                  # one of BACKGROUNDS, or "none" for an ordinary photo
    group: str                       # single, multi or none
    seed: int
    prints: list[Quad] = field(default_factory=list)   # the true corners, the largest first
    notes: str = ""

    def image(self) -> Image.Image:
        return make(self)[0]


# -- noise and textures ----------------------------------------------------------

def smooth_noise(rng: np.random.Generator, h: int, w: int, cells: int) -> np.ndarray:
    """Noise of about `cells` blobs across the long side, -1..1-ish."""
    gh, gw = max(2, round(cells * h / max(h, w))) + 2, max(2, round(cells * w / max(h, w))) + 2
    return cv2.resize(rng.normal(0, 1, (gh, gw)).astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)


def _rotated_coords(h: int, w: int, angle: float) -> tuple[np.ndarray, np.ndarray]:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    a = math.radians(angle)
    return xx * math.cos(a) + yy * math.sin(a), -xx * math.sin(a) + yy * math.cos(a)


WOOD_TONES = {"wood_light": (196, 150, 102), "wood_mid": (150, 100, 62), "wood_dark": (92, 58, 36)}


def wood(rng: np.random.Generator, h: int, w: int, tone: str) -> np.ndarray:
    """Planks of wood grain: rings warped by low-frequency noise, fine streaks along the grain."""
    base = np.array(WOOD_TONES[tone], np.float32) * rng.uniform(0.9, 1.08, 3)
    u, v = _rotated_coords(h, w, rng.choice([0.0, 90.0]) + rng.uniform(-8, 8))
    warp = smooth_noise(rng, h, w, 6) * rng.uniform(8, 25)
    rings = np.sin((v + warp) * rng.uniform(0.05, 0.12)) * np.sin((v + warp * 1.7) * rng.uniform(0.01, 0.03))
    streak = _along(rng.normal(0, 1, (h, w)).astype(np.float32), u, v)
    plank_h = rng.uniform(0.18, 0.4) * max(h, w)
    plank = np.floor(v / plank_h)
    shift = (np.sin(plank * 12.9898) * 43758.5453) % 1 - 0.5
    seam = np.exp(-((v % plank_h) ** 2) / 4.0) + np.exp(-(((v % plank_h) - plank_h) ** 2) / 4.0)
    f = 1 + 0.13 * rings + 0.06 * streak + 0.12 * shift - 0.35 * seam
    out = base[None, None, :] * f[..., None]
    out[..., 2] *= 1 + 0.05 * rings      # darker grain is a little less blue
    return out


def _along(noise: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Noise stretched along the grain direction (u)."""
    h, w = noise.shape
    k = cv2.getGaussianKernel(61, 15)
    horiz = cv2.sepFilter2D(noise, -1, k, np.array([[1.0]]))
    vert = cv2.sepFilter2D(noise, -1, np.array([[1.0]]), k)
    # which way the grain runs: u is mostly x when |du/dx| is large
    du = abs(float(u[0, 1] - u[0, 0])) if w > 1 else 1.0
    out = horiz if du > 0.7 else vert
    return out / (out.std() + 1e-6)


def carpet(rng: np.random.Generator, h: int, w: int) -> np.ndarray:
    base = np.array(rng.choice([(170, 150, 120), (120, 120, 125), (90, 100, 130), (140, 70, 60), (200, 190, 170)]),
                    np.float32) * rng.uniform(0.85, 1.1)
    fine = cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 1.2)
    tufts = cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 3.5)
    blotch = smooth_noise(rng, h, w, 10)
    f = 1 + 0.18 * fine / (fine.std() + 1e-6) + 0.1 * tufts / (tufts.std() + 1e-6) + 0.05 * blotch
    colour = rng.normal(0, 1, (h, w, 3)).astype(np.float32) * 6
    return base[None, None, :] * f[..., None] + colour


def fabric(rng: np.random.Generator, h: int, w: int) -> np.ndarray:
    base = np.array(rng.choice([(200, 195, 180), (110, 120, 140), (160, 60, 50), (70, 90, 70), (180, 150, 110)]),
                    np.float32)
    u, v = _rotated_coords(h, w, rng.uniform(-30, 30))
    p = rng.uniform(3, 6)
    weave = np.sin(u * 2 * math.pi / p) * np.sin(v * 2 * math.pi / p)
    folds = smooth_noise(rng, h, w, 4)
    f = 1 + 0.12 * weave + 0.12 * folds + 0.04 * rng.normal(0, 1, (h, w)).astype(np.float32)
    out = base[None, None, :] * f[..., None]
    if rng.random() < 0.4:                       # a check or stripe pattern
        stripe = (np.floor(u / rng.uniform(30, 80)) % 2).astype(np.float32)
        out *= (1 - 0.15 * stripe)[..., None]
    return out


def granite(rng: np.random.Generator, h: int, w: int) -> np.ndarray:
    base = np.array(rng.choice([(150, 145, 140), (190, 175, 160), (70, 70, 75), (160, 120, 110)]), np.float32)
    out = np.empty((h, w, 3), np.float32)
    out[:] = base
    out *= (1 + 0.08 * smooth_noise(rng, h, w, 8))[..., None]
    for colour, share, size in (((20, 20, 22), 0.25, 2.0), ((235, 230, 225), 0.12, 1.5), ((140, 90, 80), 0.1, 2.5),
                                ((90, 90, 95), 0.25, 1.2)):
        n = cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), size)
        m = n > np.quantile(n, 1 - share)
        out[m] = 0.3 * out[m] + 0.7 * np.array(colour, np.float32)
    return cv2.GaussianBlur(out, (0, 0), 0.7)


def scanner(rng: np.random.Generator, h: int, w: int, kind: str) -> np.ndarray:
    level = {"glass_white": rng.uniform(232, 252), "glass_grey": rng.uniform(150, 205),
             "lid_black": rng.uniform(8, 35)}[kind]
    out = np.full((h, w, 3), level, np.float32) + rng.normal(0, 1, 3).astype(np.float32) * 2
    out += smooth_noise(rng, h, w, 3)[..., None] * 3
    return out


def background(rng: np.random.Generator, kind: str, h: int, w: int) -> np.ndarray:
    if kind.startswith("wood"):
        return wood(rng, h, w, kind)
    if kind in ("carpet", "fabric", "granite"):
        return {"carpet": carpet, "fabric": fabric, "granite": granite}[kind](rng, h, w)
    return scanner(rng, h, w, kind)


# -- photo-like pictures --------------------------------------------------------

def scene(rng: np.random.Generator, h: int, w: int, look: str = "colour") -> np.ndarray:
    """A photo-like picture: sky, horizon, ground with texture, a few subjects and blobs."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    horizon = rng.uniform(0.3, 0.7) * h + smooth_noise(rng, 1, w, 5)[0] * 0.05 * h
    sky_top, sky_low = rng.uniform(60, 230, 3), rng.uniform(120, 250, 3)
    t = (yy / max(1.0, float(horizon.mean())))[..., None]
    sky = sky_top * (1 - t) + sky_low * t
    ground_col = rng.uniform(30, 180, 3)
    ground = ground_col * (1 + 0.25 * smooth_noise(rng, h, w, 12)[..., None]) \
        + rng.normal(0, 1, (h, w, 1)).astype(np.float32) * 8
    out = np.where((yy < horizon[None, :])[..., None], sky, ground).astype(np.float32)
    shade = 1 + 0.2 * smooth_noise(rng, h, w, 20)
    for _ in range(rng.integers(2, 7)):            # subjects: people, trees, houses
        cx, cy = rng.uniform(0, w), rng.uniform(0.2 * h, 0.95 * h)
        rx, ry = rng.uniform(0.03, 0.2) * w, rng.uniform(0.05, 0.3) * h
        col = rng.uniform(10, 245, 3)
        m = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 < 1
        if rng.random() < 0.3:
            m = (abs(xx - cx) < rx) & (abs(yy - cy) < ry)
        out[m] = col * shade[m][:, None]
    out = cv2.GaussianBlur(out, (0, 0), 1.0)
    if look == "sepia":
        g = out.mean(axis=2, keepdims=True)
        out = g * np.array([1.07, 0.86, 0.62], np.float32) * rng.uniform(0.8, 1.0) + 15
    elif look == "faded":
        out = 0.55 * out + 0.45 * np.array([215, 200, 170], np.float32)
    elif look == "dark":
        out *= 0.35
    return out


def make_print(rng: np.random.Generator, h: int, w: int, look: str, border: float,
               edge_tint: np.ndarray | None) -> np.ndarray:
    """A print: a scene, maybe a white border round it, maybe its outer part close to a colour."""
    out = np.empty((h, w, 3), np.float32)
    if border > 0:
        b = max(2, round(border * min(h, w)))
        paper = np.array(rng.choice([(245, 244, 238), (236, 230, 212), (250, 250, 250)]), np.float32)
        out[:] = paper
        out[b:h - b, b:w - b] = scene(rng, h - 2 * b, w - 2 * b, look)
    else:
        out[:] = scene(rng, h, w, look)
    if edge_tint is not None:     # the print's edge is close to the background's colour
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        d = np.minimum(np.minimum(xx, w - 1 - xx), np.minimum(yy, h - 1 - yy)) / (0.25 * min(h, w))
        a = np.clip(1 - d, 0, 1)[..., None] * 0.75
        out = out * (1 - a) + edge_tint * a
    return out


# -- putting a print down -------------------------------------------------------

def projected(rng: np.random.Generator, pw: float, ph: float, tilt: float, keystone: float,
              focal: float) -> np.ndarray:
    """The four corners of a pw by ph print turned tilt degrees in the picture and seen keystone
    degrees off straight down (a pinhole camera), centred on 0,0."""
    pts = np.array([[-pw / 2, -ph / 2, 0], [pw / 2, -ph / 2, 0], [pw / 2, ph / 2, 0], [-pw / 2, ph / 2, 0]], float)
    a = math.radians(keystone)
    axis = rng.uniform(0, 2 * math.pi)            # which way the camera leans
    ux, uy = math.cos(axis), math.sin(axis)
    # Rodrigues rotation about the in-plane axis (ux, uy, 0)
    k = np.array([[0, 0, uy], [0, 0, -ux], [-uy, ux, 0]], float)
    r = np.eye(3) + math.sin(a) * k + (1 - math.cos(a)) * (k @ k)
    p = pts @ r.T
    z = focal + p[:, 2]
    flat = p[:, :2] * (focal / z)[:, None]
    t = math.radians(tilt)
    rot = np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]])
    return flat @ rot.T


def _area(q: np.ndarray) -> float:
    return float(cv2.contourArea(q.astype(np.float32)))


def compose(rng: np.random.Generator, kind: str, n_prints: int, h: int, w: int, opts: dict) -> tuple[np.ndarray, list[Quad]]:
    canvas = background(rng, kind, h, w)
    desk = kind in DESK
    focal = rng.uniform(1.0, 1.6) * max(h, w)
    quads: list[np.ndarray] = []
    layers = []
    tries = 0
    while len(quads) < n_prints and tries < 400:
        tries += 1
        share = rng.uniform(*opts["share"]) / (n_prints ** 0.8)
        aspect = rng.choice([1.5, 4 / 3, 1.4, 1.25, 1.0])
        if rng.random() < 0.5:
            aspect = 1 / aspect
        ph = math.sqrt(share * w * h / aspect)
        pw = ph * aspect
        tilt = rng.uniform(*opts["tilt"]) * rng.choice([-1, 1])
        keystone = rng.uniform(*opts["keystone"])
        q = projected(rng, pw, ph, tilt, keystone, focal)
        span = q.max(axis=0) - q.min(axis=0)
        margin = 0.02 * min(h, w)
        if span[0] > w - 2 * margin or span[1] > h - 2 * margin:
            continue
        cx = rng.uniform(margin - q[:, 0].min(), w - margin - q[:, 0].max())
        cy = rng.uniform(margin - q[:, 1].min(), h - margin - q[:, 1].max())
        q = q + np.array([cx, cy])
        if any(cv2.intersectConvexConvex(q.astype(np.float32), o.astype(np.float32))[0] > 0
               or _too_close(q, o, 0.03 * min(h, w)) for o in quads):
            continue
        quads.append(q)
        layers.append((pw, ph))
    order = sorted(range(len(quads)), key=lambda i: -_area(quads[i]))
    bg_mean = canvas.reshape(-1, 3).mean(axis=0)
    for i in range(len(quads)):
        q = quads[i]
        pw, ph = layers[i]
        sw, sh = max(8, round(pw)), max(8, round(ph))
        tint = bg_mean if opts.get("camouflage") else None
        look = opts.get("look") or rng.choice(["colour", "colour", "colour", "sepia", "faded", "dark"])
        border = opts["border"] if opts.get("border") is not None else (rng.uniform(0.03, 0.08) if rng.random() < 0.4 else 0)
        pic = make_print(rng, sh, sw, look, border, tint)
        src = np.array([[0, 0], [sw, 0], [sw, sh], [0, sh]], np.float32)
        m = cv2.getPerspectiveTransform(src, q.astype(np.float32))
        alpha = cv2.warpPerspective(np.ones((sh, sw), np.float32), m, (w, h), flags=cv2.INTER_LINEAR)
        # soft shadow: the print's footprint, blurred and moved away from the light
        if opts.get("shadow", True):
            s = 0.012 * min(h, w) * rng.uniform(0.4, 1.5)
            shift = np.float32([[1, 0, s * rng.uniform(-1, 1)], [0, 1, s * rng.uniform(0.3, 1)]])
            shadow = cv2.warpAffine(alpha, shift, (w, h))
            shadow = cv2.GaussianBlur(shadow, (0, 0), max(1.0, s * 1.2))
            canvas *= (1 - rng.uniform(0.15, 0.45 if desk else 0.25) * shadow)[..., None]
        warped = cv2.warpPerspective(pic, m, (w, h), flags=cv2.INTER_LINEAR)
        if desk and rng.random() < 0.25:        # glare on a glossy print
            gx, gy = q.mean(axis=0) + rng.uniform(-0.2, 0.2, 2) * np.array([pw, ph])
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            g = np.exp(-(((xx - gx) / (0.15 * pw)) ** 2 + ((yy - gy) / (0.08 * ph)) ** 2))
            warped = warped + (255 - warped) * (0.6 * g)[..., None]
        canvas = canvas * (1 - alpha[..., None]) + warped * alpha[..., None]
    # lighting: a gradient across the picture, a vignette on a phone photo
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    gdir = rng.uniform(0, 2 * math.pi)
    grad = ((xx / w - 0.5) * math.cos(gdir) + (yy / h - 0.5) * math.sin(gdir))
    light = 1 + opts["light"] * grad
    if desk:
        r2 = ((xx / w - 0.5) ** 2 + (yy / h - 0.5) ** 2) * 2
        light *= 1 - rng.uniform(0.05, 0.25) * r2
        light *= rng.uniform(0.75, 1.1)
    canvas = canvas * light[..., None]
    canvas += rng.normal(0, rng.uniform(1.5, 5), canvas.shape).astype(np.float32)
    canvas = np.clip(canvas, 0, 255)
    ordered = [[(float(x), float(y)) for x, y in quads[i]] for i in order]
    return canvas.astype(np.uint8), ordered


def _too_close(a: np.ndarray, b: np.ndarray, gap: float) -> bool:
    ra = cv2.boundingRect(a.astype(np.float32))
    rb = cv2.boundingRect(b.astype(np.float32))
    return not (ra[0] + ra[2] + gap < rb[0] or rb[0] + rb[2] + gap < ra[0] or
                ra[1] + ra[3] + gap < rb[1] or rb[1] + rb[3] + gap < ra[1])


def to_jpeg(a: np.ndarray, quality: int) -> Image.Image:
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, "JPEG", quality=int(quality))
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


# -- the ordinary photos ----------------------------------------------------------

def ordinary(rng: np.random.Generator, h: int, w: int, variant: int) -> np.ndarray:
    """A photo with no print in it: landscapes, a portrait, a street of windows, an empty desk,
    a plain wall with a door, a close-up of a print (no edge shows)."""
    v = variant % 8
    if v in (0, 1):
        return scene(rng, h, w, rng.choice(["colour", "colour", "faded", "sepia"]))
    if v == 2:                                   # a building front: many small rectangles
        out = np.empty((h, w, 3), np.float32)
        out[:] = rng.uniform(90, 200, 3)
        out *= (1 + 0.1 * smooth_noise(rng, h, w, 8))[..., None]
        cell = rng.uniform(0.08, 0.14) * min(h, w)
        for yi in np.arange(0.5 * cell, h - cell, 1.6 * cell):
            for xi in np.arange(0.5 * cell, w - cell, 1.5 * cell):
                out[int(yi):int(yi + cell), int(xi):int(xi + 0.8 * cell)] = rng.uniform(20, 80, 3)
        return cv2.GaussianBlur(out, (0, 0), 1.0)
    if v == 3:                                   # an empty desk or floor
        kind = rng.choice(DESK)
        return background(rng, str(kind), h, w)
    if v == 4:                                   # a wall with a door or a window
        out = np.empty((h, w, 3), np.float32)
        out[:] = rng.uniform(120, 230, 3)
        out *= (1 + 0.05 * smooth_noise(rng, h, w, 6))[..., None]
        x0, x1 = sorted(rng.uniform(0.2, 0.8, 2) * w)
        out[int(0.25 * h):, int(x0):int(x0 + max(0.15 * w, x1 - x0))] = rng.uniform(40, 140, 3)
        return cv2.GaussianBlur(out, (0, 0), 1.0)
    if v == 5:                                   # a portrait: a face-like blob on a blurred background
        out = cv2.GaussianBlur(scene(rng, h, w), (0, 0), 8)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        m = ((xx - w / 2) / (0.18 * w)) ** 2 + ((yy - 0.45 * h) / (0.3 * h)) ** 2 < 1
        out[m] = np.array([200, 160, 130], np.float32)
        out[(yy > 0.7 * h) & (abs(xx - w / 2) < 0.3 * w)] = rng.uniform(20, 120, 3)
        return out
    if v == 6:                                   # a sky over a dark foreground
        out = scene(rng, h, w)
        out[: h // 3] = rng.uniform(200, 245)
        out[int(0.75 * h):] *= 0.2
        return out
    # a close-up of a print: only the picture, no edge
    return make_print(rng, h, w, str(rng.choice(["colour", "sepia"])), 0, None)


# -- the benchmark --------------------------------------------------------------

SIZES = ((1400, 1050), (1050, 1400), (1400, 933), (1240, 1700))


def make(case: Case) -> tuple[Image.Image, list[Quad]]:
    if case.group in ("scan", "scan_none"):           # the scanner-app cases (CC-049)
        from tests.modules.edits.print_finder_bench import scanner
        a, quads, quality = scanner.make(case)
        return to_jpeg(a, quality), quads
    rng = np.random.default_rng(case.seed)
    if case.group == "none":
        w, h = SIZES[case.seed % 3]
        a = ordinary(rng, h, w, case.seed)
        a = a * (1 + 0.3 * (np.mgrid[0:h, 0:w][1] / w - 0.5))[..., None]
        a = np.clip(a + rng.normal(0, 3, a.shape), 0, 255).astype(np.uint8)
        return to_jpeg(a, rng.integers(60, 93)), []
    desk = case.background in DESK
    w, h = SIZES[3] if (not desk and case.seed % 2) else SIZES[case.seed % 3]
    opts: dict = {"share": (0.12, 0.55) if desk else (0.3, 0.8),
                  "tilt": (0, 25) if desk else (0, 8),
                  "keystone": (0, 15) if desk else (0, 0),
                  "light": rng.uniform(0.1, 0.5) if desk else rng.uniform(0.0, 0.1),
                  "shadow": desk or rng.random() < 0.5}
    hard = case.notes
    if "camouflage" in hard:
        opts["camouflage"] = True
        opts["border"] = 0
    if "white_border" in hard:
        opts["border"] = rng.uniform(0.03, 0.07)
    if "borderless" in hard:
        opts["border"] = 0
    n = 1 if case.group == "single" else int(rng.integers(2, 5))
    a, quads = compose(rng, case.background, n, h, w, opts)
    return to_jpeg(a, rng.integers(60, 93)), quads


def cases(split: str = "dev", per_background: int = 24, multi: int = 24, none: int = 100) -> list[Case]:
    """Every case, by seed. Single prints per background (twice as many on wood): a third
    white-bordered, a third borderless, a sixth with the print's edge close to the background's
    colour. The splits differ only in their seeds: the finder was tuned on "dev" and "test"; "holdout"
    was never looked at while tuning, and is the one reported."""
    out = []
    base = {"dev": 0, "test": 100_000, "holdout": 200_000}[split]
    seed = 1000 + base
    for bg in BACKGROUNDS:
        n = per_background * (2 if bg.startswith("wood") else 1)
        for i in range(n):
            seed += 1
            hard = ("white_border", "borderless", "camouflage", "", "white_border", "borderless")[i % 6]
            out.append(Case(f"{bg}_{i:02d}", bg, "single", seed, notes=hard))
    for i in range(multi):
        seed += 1
        bg = ("glass_white", "glass_grey", "lid_black", "wood_mid", "granite", "wood_light")[i % 6]
        out.append(Case(f"multi_{bg}_{i:02d}", bg, "multi", seed))
    for i in range(none):
        out.append(Case(f"none_{i:03d}", "none", "none", 9000 + base + i))
    return out


def with_truth(case: Case) -> tuple[Image.Image, Case]:
    img, quads = make(case)
    case.prints = quads
    return img, case
