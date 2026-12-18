"""The drawing maths of every edit instruction (CC-004 items 18 and 24).

What: apply(img, edits) draws a photo's active PhotoEdits instructions in order on an
upright RGB picture: straighten, crop (with four corners, a perspective crop: CC-049), the
brightness, contrast and saturation sliders, Quick Fix, Auto Enhance, red-eye and the underwater fix. The pieces (quick_fix,
auto_amounts, red_eye, correct, ...) are here too, for the analysers and their tests.
Why: the edit preview (C12) and the thumbnails (C7) must look the same; with one copy of
the maths they cannot drift apart.
Outcome: core.edits draws its preview and core.images its thumbnails through apply(); the
original pixels are never changed in place.

The underwater fix is the operator's method "G", settled on real dive photos (2026-12-15):
1. remove each channel's black offset (the haze floor water adds);
2. rebuild red from green (Ancuti-style compensation; for green lake water blue is rebuilt
   from green as well), more for parts the depth map says are far away;
3. a partial white balance on the brightest unclipped pixels, each channel's gain capped at 3x;
4. a light CLAHE (contrast-limited adaptive histogram equalisation) on the brightness only,
   so colours do not shift;
then the touch-ups: strength, warmth, tint, brightness, contrast, saturation. Grey-world
balance and plain channel matching are deliberately not used: on the test dive they gave a
violet cast and banding. In most dive photos the red channel is nearly flat, so lost red can
only be rebuilt from green, not stretched back. apply() draws it without a depth map: the
depth map is a per-machine cache of C16, so the preview and the thumbnails both use the
plain amount and agree.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
from PIL import Image, ImageEnhance

Edits = list[tuple[str, dict[str, Any]]]


# -- straighten, crop and the sliders ---------------------------------------

def straighten(img: Image.Image, angle: float) -> Image.Image:
    """Turn by angle degrees clockwise and crop the angled edges away, keeping the shape."""
    if not angle:
        return img
    w, h = img.size
    t = math.radians(abs(angle))
    scale = min(w / (w * math.cos(t) + h * math.sin(t)), h / (w * math.sin(t) + h * math.cos(t)))
    turned = img.rotate(-angle, resample=Image.Resampling.BICUBIC)
    cw, ch = max(1, int(w * scale)), max(1, int(h * scale))
    left, top = (w - cw) // 2, (h - ch) // 2
    return turned.crop((left, top, left + cw, top + ch))


def crop(img: Image.Image, p: dict[str, Any]) -> Image.Image:
    """Crop to the box given as fractions of the width and height; a box under a pixel is ignored.
    A crop with four corners squares them instead (perspective, CC-049)."""
    if p.get("corners"):
        return perspective(img, p)
    w, h = img.size
    box = (round(float(p.get("left", 0)) * w), round(float(p.get("top", 0)) * h),
           round(float(p.get("right", 1)) * w), round(float(p.get("bottom", 1)) * h))
    if box[2] - box[0] < 1 or box[3] - box[1] < 1:
        return img
    return img.crop(box)


def perspective_size(corners: list[list[float]], w: float, h: float) -> tuple[float, float]:
    """The squared picture's width and height in pixels: the longer of the quad's top and bottom
    sides, and the longer of its left and right sides, measured on a w x h picture (CC-049)."""
    q = [(float(x) * w, float(y) * h) for x, y in corners]
    side = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1])   # noqa: E731
    return max(side(q[0], q[1]), side(q[3], q[2])), max(side(q[0], q[3]), side(q[1], q[2]))


def perspective(img: Image.Image, p: dict[str, Any]) -> Image.Image:
    """Square a quad (a crop's corners, CC-049): its four corners, fractions of the picture, top left first and clockwise,
    are drawn onto the corners of an upright rectangle sized from the quad's measured sides
    (perspective_size). A print photographed at an angle comes out flat and square. A quad that
    cannot be drawn (not four corners, or no area) leaves the picture as it is."""
    corners = p.get("corners") or []
    if len(corners) != 4:
        return img
    w, h = img.size
    tw, th = perspective_size(corners, w, h)
    out_w, out_h = max(1, round(tw)), max(1, round(th))
    rows, rhs = [], []
    # Pillow's PERSPECTIVE coefficients take each output point to the input point it samples
    for (x, y), (cx, cy) in zip(((0, 0), (out_w, 0), (out_w, out_h), (0, out_h)), corners):
        u, v = float(cx) * w, float(cy) * h
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        rhs += [u, v]
    try:
        coeffs = np.linalg.solve(np.array(rows, float), np.array(rhs, float))
    except np.linalg.LinAlgError:
        return img
    if not np.all(np.isfinite(coeffs)):
        return img
    return img.transform((out_w, out_h), Image.Transform.PERSPECTIVE, tuple(float(c) for c in coeffs),
                         Image.Resampling.BICUBIC)


def factor(amount: float) -> float:
    """A slider amount (-100..100) as a Pillow enhance factor."""
    return max(0.0, 1.0 + amount / 100.0)


# -- Quick Fix and Auto Enhance ----------------------------------------------

def sample(img: Image.Image) -> np.ndarray:
    """About 64,000 pixels of the picture as float RGB, for measuring."""
    small = img.copy()
    small.thumbnail((320, 320), Image.Resampling.NEAREST)
    return np.asarray(small, dtype=np.float32).reshape(-1, 3)


def _saturation(px: np.ndarray) -> float:
    mx, mn = px.max(axis=1), px.min(axis=1)
    return float(np.mean(np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)))


def quick_fix(img: Image.Image) -> Image.Image:
    """Auto levels, contrast and colour together (Picasa's I'm Feeling Lucky): each channel is
    stretched between its 0.5% and 99.5% points (removing a colour cast and widening the tones),
    then flat colours get a little more saturation."""
    px = sample(img)
    lo = np.percentile(px, 0.5, axis=0)
    hi = np.percentile(px, 99.5, axis=0)
    ramp = np.arange(256, dtype=np.float32)
    lut: list[int] = []
    for c in range(3):
        span = max(float(hi[c] - lo[c]), 256 / 2.5)       # never stretch a channel more than 2.5 times
        low = min(float(lo[c]), 255 - span)
        lut += np.clip((ramp - low) * 255.0 / span, 0, 255).round().astype(np.uint8).tolist()
    img = img.point(lut)
    sat = _saturation(sample(img))
    if sat < 0.25:
        img = ImageEnhance.Color(img).enhance(1.0 + min(0.3, 0.25 - sat))
    return img


def auto_amounts(img: Image.Image) -> dict[str, int]:
    """Today's Auto Enhance analysis (image_modifier.auto_enhance): brightness towards a mean of 128,
    contrast towards a spread of 64, saturation towards a lively mean, each kept within safe limits."""
    px = sample(img)
    grey = px.mean(axis=1)
    brightness = int(max(-50, min(50, (128 - float(grey.mean())) / 1.28)))
    spread = float(px.std(axis=0).mean())
    contrast = int((64 - spread) * 1.5) if spread < 40 else int((64 - spread) * 0.5) if spread > 80 else 0
    sat = _saturation(px) * 255
    saturation = int((100 - sat) / 2) if sat < 80 else int((128 - sat) / 3) if sat > 180 else 0
    return {"brightness": brightness, "contrast": max(-40, min(60, contrast)),
            "saturation": max(-30, min(40, saturation))}


def auto_enhance(img: Image.Image) -> Image.Image:
    a = auto_amounts(img)
    img = ImageEnhance.Brightness(img).enhance(factor(a["brightness"]))
    img = ImageEnhance.Contrast(img).enhance(factor(a["contrast"]))
    return ImageEnhance.Color(img).enhance(factor(a["saturation"]))


# -- red-eye -----------------------------------------------------------------

def red_eye(img: Image.Image, eyes: list[dict[str, float]]) -> Image.Image:
    """Inside each eye's circle (x, y as fractions of width and height, radius as a fraction of the
    width), red pixels take the mean of green and blue, softened towards the circle's edge."""
    arr = np.asarray(img).copy()
    h, w = arr.shape[:2]
    for e in eyes:
        cx, cy, r = e["x"] * w, e["y"] * h, max(1.0, e["radius"] * w)
        x0, x1 = max(0, int(cx - r)), min(w, int(math.ceil(cx + r)) + 1)
        y0, y1 = max(0, int(cy - r)), min(h, int(math.ceil(cy + r)) + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        patch = arr[y0:y1, x0:x1].astype(np.float32)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        d = np.hypot(xx + 0.5 - cx, yy + 0.5 - cy) / r
        red, gb = patch[..., 0], (patch[..., 1] + patch[..., 2]) / 2
        weight = np.clip((1.0 - d) * 4, 0, 1) * np.clip((red - gb) / np.maximum(red, 1) * 3, 0, 1)
        patch[..., 0] = red - (red - gb * 0.9) * weight
        arr[y0:y1, x0:x1] = patch.clip(0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


# -- the underwater fix --------------------------------------------------------

BLACK_PERCENTILE = 0.5         # per channel, percent of pixels treated as black
WHITE_SHARE = 0.02             # the brightest 2% of unclipped pixels set the white balance
WB_PART = 0.75                 # partial: three quarters of the way to neutral
GAIN_CAP = 3.0
CLIPPED = 0.98
CLAHE_TILES = 8
CLAHE_CLIP = 2.0               # light: at most twice the even share per histogram bin
CLAHE_AMOUNT = 0.5             # and only half of its effect is used
UNDERWATER_DEFAULTS: dict[str, Any] = {"water_type": "blue_ocean", "depth": 50, "strength": 100}


def _luma(x: np.ndarray) -> np.ndarray:
    return x[..., 0] * 0.299 + x[..., 1] * 0.587 + x[..., 2] * 0.114


def remove_black_offset(x: np.ndarray) -> np.ndarray:
    """Subtract each channel's near-black level and stretch the rest back to 0..1."""
    low = np.percentile(x.reshape(-1, 3), BLACK_PERCENTILE, axis=0)
    low = np.minimum(low, 0.9)
    return np.clip((x - low) / (1.0 - low), 0.0, 1.0)


def compensate(x: np.ndarray, water_type: str, amount: float, depth: np.ndarray | None) -> np.ndarray:
    """Ancuti-style: R' = R + a (mean G - mean R)(1 - R) G, and for green lake water the same for blue.

    amount: the Depth slider over 50 (1.0 standard). With a depth map, far parts (1.0) get
    1.25 times the standard amount and near parts (0.0) 0.75 of it. Rebuilt red never
    passes green, so open blue water does not turn violet.
    """
    alpha: np.ndarray | float = amount if depth is None else amount * (0.75 + 0.5 * depth)
    out = x.copy()
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    mg = float(g.mean())
    out[..., 0] = np.minimum(r + alpha * max(mg - float(r.mean()), 0.0) * (1.0 - r) * g, np.maximum(r, g))
    if water_type == "green_lake":
        out[..., 2] = b + alpha * max(mg - float(b.mean()), 0.0) * (1.0 - b) * g
    return np.clip(out, 0.0, 1.0)


def white_balance(x: np.ndarray) -> np.ndarray:
    """Partial white balance on the brightest unclipped pixels: weaker channels raised towards the
    strongest, each gain at most 3x."""
    flat = x.reshape(-1, 3)
    unclipped = flat[(flat < CLIPPED).all(axis=1)]
    if len(unclipped) < 16:
        return x
    y = _luma(unclipped)
    n = max(16, int(len(y) * WHITE_SHARE))
    bright = unclipped[np.argpartition(y, len(y) - n)[-n:]]
    mean = np.maximum(bright.mean(axis=0), 1e-4)
    gains = np.minimum(1.0 + WB_PART * (mean.max() / mean - 1.0), GAIN_CAP)   # weak channels raised, never lowered
    return np.clip(x * gains, 0.0, 1.0)


def clahe(v: np.ndarray, tiles: int = CLAHE_TILES, clip: float = CLAHE_CLIP) -> np.ndarray:
    """Contrast-limited adaptive histogram equalisation of a 0..1 channel, in NumPy.

    Each tile's histogram is clipped at `clip` times the even share, the excess spread over
    all bins, and each pixel's new value interpolated between the four nearest tiles' maps.
    """
    h, w = v.shape
    ty, tx = min(tiles, h), min(tiles, w)
    q = np.clip((v * 255.0).round(), 0, 255).astype(np.intp)
    ey = np.linspace(0, h, ty + 1).astype(int)
    ex = np.linspace(0, w, tx + 1).astype(int)
    luts = np.empty((ty, tx, 256), dtype=np.float32)
    for i in range(ty):
        for j in range(tx):
            tile = q[ey[i]:ey[i + 1], ex[j]:ex[j + 1]]
            hist = np.bincount(tile.ravel(), minlength=256).astype(np.float64)
            limit = clip * tile.size / 256.0
            excess = np.maximum(hist - limit, 0.0).sum()
            hist = np.minimum(hist, limit) + excess / 256.0
            cdf = hist.cumsum()
            luts[i, j] = (cdf - cdf[0]) / max(cdf[-1] - cdf[0], 1e-9)
    cy = (ey[:-1] + ey[1:]) / 2.0
    cx = (ex[:-1] + ex[1:]) / 2.0
    fy = np.interp(np.arange(h) + 0.5, cy, np.arange(ty))
    fx = np.interp(np.arange(w) + 0.5, cx, np.arange(tx))
    y0 = np.floor(fy).astype(np.intp); y1 = np.minimum(y0 + 1, ty - 1); wy = (fy - y0)[:, None]
    x0 = np.floor(fx).astype(np.intp); x1 = np.minimum(x0 + 1, tx - 1); wx = (fx - x0)[None, :]
    top = luts[y0[:, None], x0[None, :], q] * (1 - wx) + luts[y0[:, None], x1[None, :], q] * wx
    bottom = luts[y1[:, None], x0[None, :], q] * (1 - wx) + luts[y1[:, None], x1[None, :], q] * wx
    return (top * (1 - wy) + bottom * wy).astype(np.float32)


def light_clahe(x: np.ndarray) -> np.ndarray:
    """CLAHE on the brightness only (colours scaled with it), half strength."""
    y = _luma(x)
    target = y + CLAHE_AMOUNT * (clahe(y) - y)
    ratio = target / np.maximum(y, 1e-4)
    return np.clip(x * ratio[..., None], 0.0, 1.0)


def touch_up(x: np.ndarray, t: dict[str, Any]) -> np.ndarray:
    """Warmth, tint, brightness, contrast and saturation (each -100..100, 0 = unchanged)."""
    out = x.copy()
    warmth, tint = t.get("warmth", 0) / 100.0, t.get("tint", 0) / 100.0
    out[..., 0] *= 1.0 + 0.15 * warmth
    out[..., 2] *= 1.0 - 0.15 * warmth
    out[..., 1] *= 1.0 - 0.12 * tint            # positive tint: towards magenta
    out = out + 0.25 * t.get("brightness", 0) / 100.0
    out = (out - 0.5) * (1.0 + t.get("contrast", 0) / 100.0) + 0.5
    y = _luma(out)[..., None]
    out = y + (out - y) * (1.0 + t.get("saturation", 0) / 100.0)
    return np.clip(out, 0.0, 1.0)


def correct(rgb: np.ndarray, t: dict[str, Any], depth: np.ndarray | None = None) -> np.ndarray:
    """The whole underwater fix on an HxWx3 float array (0..1). depth: HxW, 0 near .. 1 far, or None.
    t: the instruction's touch-ups; water_type, depth and strength default to the standard fix."""
    t = {**UNDERWATER_DEFAULTS, **t}
    x = remove_black_offset(rgb)
    x = compensate(x, t["water_type"], t["depth"] / 50.0, depth)
    x = white_balance(x)
    x = light_clahe(x)
    x = rgb + (x - rgb) * (t["strength"] / 100.0)
    return touch_up(x, t)


def correct_image(img: Image.Image, t: dict[str, Any], depth: Image.Image | None = None) -> Image.Image:
    """correct() for a Pillow picture; depth is the stored depth map (light near, dark far), any size."""
    rgb = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
    d = None
    if depth is not None:
        d = 1.0 - np.asarray(depth.convert("L").resize(img.size, Image.Resampling.BILINEAR), np.float32) / 255.0
    out = correct(rgb, t, d)
    return Image.fromarray((out * 255.0 + 0.5).astype(np.uint8), "RGB")


# -- every instruction in order ----------------------------------------------------

def apply(img: Image.Image, edits: Edits) -> Image.Image:
    """Draw the instructions in order on an upright RGB picture. An unknown kind is skipped."""
    for kind, p in edits:
        if kind == "straighten":
            img = straighten(img, float(p.get("angle", 0)))
        elif kind == "crop":
            img = crop(img, p)
        elif kind == "brightness":
            img = ImageEnhance.Brightness(img).enhance(factor(float(p.get("amount", 0))))
        elif kind == "contrast":
            img = ImageEnhance.Contrast(img).enhance(factor(float(p.get("amount", 0))))
        elif kind == "saturation":
            img = ImageEnhance.Color(img).enhance(factor(float(p.get("amount", 0))))
        elif kind == "quick_fix":
            img = quick_fix(img)
        elif kind == "auto_enhance":
            img = auto_enhance(img)
        elif kind == "red_eye":
            img = red_eye(img, p.get("eyes", []))
        elif kind == "underwater":
            img = correct_image(img, p)
    return img
