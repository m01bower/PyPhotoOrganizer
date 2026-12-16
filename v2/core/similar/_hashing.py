"""The perceptual hash, the distance between two of them, and sharpness (the suggested pick).

The pHash is imagehash's method done in NumPy, the same as the import's (core.copies), so a
hash made at import and one made by the Find similar photos job agree: 32x32 grey, 2-D DCT,
the 8x8 lowest frequencies against their median. Stored signed (D-13); scanned unsigned.
Sharpness is the variance of the Laplacian of a grey copy at most 512 pixels wide, a plain
calculation with no AI.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()

_N = 32
_DCT = np.cos(np.pi * np.outer(np.arange(_N), 2 * np.arange(_N) + 1) / (2 * _N))
_DECODE_ERRORS = (OSError, ValueError, Image.DecompressionBombError)


def to_signed(value: int) -> int:
    return value - (1 << 64) if value >= (1 << 63) else value


def to_unsigned(value: int) -> int:
    return value + (1 << 64) if value < 0 else value


def as_array(hashes: list[int]) -> np.ndarray:
    return np.array([to_unsigned(h) for h in hashes], dtype=np.uint64)


def distances(base: int, others: np.ndarray) -> np.ndarray:
    """Hamming distance in bits from one hash to each of an array of unsigned hashes."""
    if not len(others):
        return np.zeros(0, dtype=np.int64)
    xor = np.bitwise_xor(others, np.uint64(to_unsigned(base)))
    return np.unpackbits(xor.view(np.uint8).reshape(-1, 8), axis=1).sum(axis=1)


def bits(a: int, b: int) -> int:
    return bin(to_unsigned(a) ^ to_unsigned(b)).count("1")


def phash_file(path: Path) -> int | None:
    """The file's perceptual hash (signed), or None when it cannot be decoded."""
    try:
        with Image.open(path) as raw:
            raw.draft("RGB", (256, 256))           # JPEG: decode small; the hash is made at 32x32
            img = ImageOps.exif_transpose(raw).convert("RGB")
            grey = np.asarray(img.convert("L").resize((_N, _N), Image.Resampling.LANCZOS), dtype=np.float64)
    except _DECODE_ERRORS:
        return None
    low = (_DCT @ grey @ _DCT.T)[:8, :8]
    flat = (low > np.median(low)).flatten()
    return to_signed(int("".join("1" if b else "0" for b in flat), 2))


def sharpness(path: Path | None) -> float | None:
    if path is None:
        return None
    try:
        with Image.open(path) as raw:
            img = ImageOps.exif_transpose(raw).convert("L")
            img.thumbnail((512, 512))
            g = np.asarray(img, dtype=np.float64)
    except _DECODE_ERRORS:
        return None
    if g.shape[0] < 3 or g.shape[1] < 3:
        return None
    lap = g[1:-1, :-2] + g[1:-1, 2:] + g[:-2, 1:-1] + g[2:, 1:-1] - 4 * g[1:-1, 1:-1]
    return float(lap.var())
