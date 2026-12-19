"""The perceptual hash and sharpness of a picture (CC-004 item 24).

What: phash(img) is imagehash's pHash done in NumPy (32x32 grey, 2-D DCT, the 8x8 lowest
frequencies against their median), as a signed 64-bit number (D-13); to_signed and
to_unsigned convert between the stored and the scanned form. sharpness(path) is the
variance of the Laplacian of a grey copy at most 512 pixels wide, a plain calculation with
no AI, for the suggested pick of a similar group.
Why: the import (C2, copies) and Find similar photos (L4) must make the same numbers, or a
hash made at import and one made later would not agree.
Outcome: one copy of the maths, used by core.copies and core.similar. content_hash(upright_rgb(img)) is the
import's content hash (SHA-256 of the pixels after the EXIF turn, as RGB); export (core.checkout)
records it for each copy it writes, so a copy coming back through an import is known (CC-080).
"""
from __future__ import annotations

from pathlib import Path

import hashlib

import numpy as np
import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()

DECODE_ERRORS = (OSError, ValueError, Image.DecompressionBombError)
"""What Pillow raises for a file it cannot decode."""

_N = 32
# DCT-II basis (scale left out: only the order of coefficients matters against their median).
_DCT = np.cos(np.pi * np.outer(np.arange(_N), 2 * np.arange(_N) + 1) / (2 * _N))


def upright_rgb(img: Image.Image) -> Image.Image:
    """The picture as shown (its EXIF turn applied), as RGB."""
    upright = ImageOps.exif_transpose(img)
    return upright if upright.mode == "RGB" else upright.convert("RGB")


def content_hash(rgb: Image.Image) -> str:
    """SHA-256 of upright_rgb's pixels: identical pictures, whatever their metadata."""
    return hashlib.sha256(rgb.tobytes()).hexdigest()


def to_signed(value: int) -> int:
    return value - (1 << 64) if value >= (1 << 63) else value


def to_unsigned(value: int) -> int:
    return value + (1 << 64) if value < 0 else value


def phash(img: Image.Image) -> int:
    """imagehash.phash of an upright picture, signed."""
    grey = np.asarray(img.convert("L").resize((_N, _N), Image.Resampling.LANCZOS), dtype=np.float64)
    low = (_DCT @ grey @ _DCT.T)[:8, :8]
    bits = (low > np.median(low)).flatten()
    return to_signed(int("".join("1" if b else "0" for b in bits), 2))


def sharpness(path: Path | None) -> float | None:
    """Variance of the Laplacian of a grey copy at most 512 pixels wide; None when unreadable."""
    if path is None:
        return None
    try:
        with Image.open(path) as raw:
            img = ImageOps.exif_transpose(raw).convert("L")
            img.thumbnail((512, 512))
            g = np.asarray(img, dtype=np.float64)
    except DECODE_ERRORS:
        return None
    if g.shape[0] < 3 or g.shape[1] < 3:
        return None
    lap = g[1:-1, :-2] + g[1:-1, 2:] + g[:-2, 1:-1] + g[2:, 1:-1] - 4 * g[1:-1, 1:-1]
    return float(lap.var())
