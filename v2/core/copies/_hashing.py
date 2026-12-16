"""Fingerprints of one file from one read (Spec 3, Step 4: three hash layers).

- file hash: SHA-256 of the bytes (identical files). No partial hash (SD-09).
- content hash: SHA-256 of the pixels after the EXIF turn, as RGB, as today's
  hashing.hash_image_content (identical pixels, different metadata). Videos have
  none: today's video content hash needs ffmpeg and imagehash for five frames, too
  costly for one read, so a video groups by its file hash only.
- perceptual hash: 64-bit pHash (imagehash's method, done in NumPy), stored signed (D-13).
- sharpness: variance of the Laplacian, for the suggested pick of a similar group.
"""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()

_CHUNK = 1 << 20
_N = 32
# DCT-II basis (scale left out: only the order of coefficients matters against their median).
_DCT = np.cos(np.pi * np.outer(np.arange(_N), 2 * np.arange(_N) + 1) / (2 * _N))


@dataclass(frozen=True)
class Fingerprints:
    file_hash: str
    content_hash: str | None
    perceptual_hash: int | None


def to_signed(value: int) -> int:
    return value - (1 << 64) if value >= (1 << 63) else value


def to_unsigned(value: int) -> int:
    return value + (1 << 64) if value < 0 else value


def phash(img: Image.Image) -> int:
    """imagehash.phash: 32x32 grey, 2-D DCT, the 8x8 lowest frequencies against their median."""
    grey = np.asarray(img.convert("L").resize((_N, _N), Image.Resampling.LANCZOS), dtype=np.float64)
    low = (_DCT @ grey @ _DCT.T)[:8, :8]
    bits = (low > np.median(low)).flatten()
    return to_signed(int("".join("1" if b else "0" for b in bits), 2))


def fingerprint(path: Path, is_video: bool, want_perceptual: bool) -> Fingerprints:
    """Hash a file from one read. Raises OSError when it cannot be read; a picture Pillow
    cannot decode just has no content or perceptual hash."""
    sha = hashlib.sha256()
    if is_video:
        with path.open("rb") as f:
            for block in iter(lambda: f.read(_CHUNK), b""):
                sha.update(block)
        return Fingerprints(sha.hexdigest(), None, None)
    data = path.read_bytes()
    sha.update(data)
    try:
        with Image.open(io.BytesIO(data)) as raw:
            img = ImageOps.exif_transpose(raw)
            rgb = img if img.mode == "RGB" else img.convert("RGB")
            content = hashlib.sha256(rgb.tobytes()).hexdigest()
            perceptual = phash(rgb) if want_perceptual else None
    except (OSError, ValueError, Image.DecompressionBombError):
        content = perceptual = None
    return Fingerprints(sha.hexdigest(), content, perceptual)


def sharpness(path: Path) -> float | None:
    """Variance of the Laplacian of a grey copy at most 512 pixels wide; None when unreadable."""
    try:
        with Image.open(path) as raw:
            img = ImageOps.exif_transpose(raw).convert("L")
            img.thumbnail((512, 512))
            g = np.asarray(img, dtype=np.float64)
    except (OSError, ValueError):
        return None
    if g.shape[0] < 3 or g.shape[1] < 3:
        return None
    lap = g[1:-1, :-2] + g[1:-1, 2:] + g[:-2, 1:-1] + g[2:, 1:-1] - 4 * g[1:-1, 1:-1]
    return float(lap.var())
