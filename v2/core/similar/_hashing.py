"""The perceptual hash of a file and the distance between two hashes.

The pHash and sharpness maths is core.shared.image_hash, the same as the import's
(core.copies), so a hash made at import and one made by the Find similar photos job agree.
Stored signed (D-13); scanned unsigned.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from core.shared.image_hash import DECODE_ERRORS, phash, to_unsigned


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
            return phash(ImageOps.exif_transpose(raw).convert("RGB"))
    except DECODE_ERRORS:
        return None
