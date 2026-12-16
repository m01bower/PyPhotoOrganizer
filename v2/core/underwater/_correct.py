"""The underwater colour correction itself, in NumPy (no OpenCV, no language model).

What: the operator's method "G", settled on real dive photos (2026-12-15):
1. remove each channel's black offset (the haze floor water adds);
2. rebuild red from green (Ancuti-style compensation; for green lake water
   blue is rebuilt from green as well), more for parts the depth map says
   are far away;
3. a partial white balance on the brightest unclipped pixels, each channel's
   gain capped at 3x;
4. a light CLAHE (contrast-limited adaptive histogram equalisation) on the
   brightness only, so colours do not shift;
then the touch-ups: strength, warmth, tint, brightness, contrast, saturation.
Grey-world balance and plain channel matching are deliberately not used:
on the test dive they gave a violet cast and banding.
Why: in most dive photos the red channel is nearly flat, so lost red can only
be rebuilt from green, not stretched back.
Outcome: correct(rgb, touchups, depth) returns the corrected picture; the
original pixels are never changed in place.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

BLACK_PERCENTILE = 0.5         # per channel, percent of pixels treated as black
WHITE_SHARE = 0.02             # the brightest 2% of unclipped pixels set the white balance
WB_PART = 0.75                 # partial: three quarters of the way to neutral
GAIN_CAP = 3.0
CLIPPED = 0.98
CLAHE_TILES = 8
CLAHE_CLIP = 2.0               # light: at most twice the even share per histogram bin
CLAHE_AMOUNT = 0.5             # and only half of its effect is used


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
    """The whole fix on an HxWx3 float array (0..1). depth: HxW, 0 near .. 1 far, or None."""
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
