"""Fingerprints of one file from one read (Spec 3, Step 4: three hash layers).

- file hash: SHA-256 of the bytes (identical files). No partial hash (SD-09).
- content hash: SHA-256 of the pixels after the EXIF turn, as RGB, as today's
  hashing.hash_image_content (identical pixels, different metadata). Videos have
  none: today's video content hash needs ffmpeg and imagehash for five frames, too
  costly for one read, so a video groups by its file hash only.
- perceptual hash: 64-bit pHash, stored signed (D-13), from core.shared.image_hash.
"""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from core.shared.damage import picture_damage, video_damage
from core.shared.image_hash import DECODE_ERRORS, content_hash, phash, upright_rgb

_CHUNK = 1 << 20


@dataclass(frozen=True)
class Fingerprints:
    file_hash: str
    content_hash: str | None
    perceptual_hash: int | None
    damage: str | None = None      # it was read, and it is not whole (core.shared.damage)


def fingerprint(path: Path, is_video: bool, want_perceptual: bool) -> Fingerprints:
    """Hash a file from one read. Raises OSError when it cannot be read; a picture Pillow
    cannot decode has no content or perceptual hash, and says when it is damaged or cut off."""
    sha = hashlib.sha256()
    if is_video:
        with path.open("rb") as f:
            for block in iter(lambda: f.read(_CHUNK), b""):
                sha.update(block)
        return Fingerprints(sha.hexdigest(), None, None, video_damage(path))
    data = path.read_bytes()
    sha.update(data)
    error: Exception | None = None
    try:
        with Image.open(io.BytesIO(data)) as raw:
            rgb = upright_rgb(raw)
            content = content_hash(rgb)
            perceptual = phash(rgb) if want_perceptual else None
    except DECODE_ERRORS as exc:
        content = perceptual = None
        error = exc
    return Fingerprints(sha.hexdigest(), content, perceptual, picture_damage(path.name, data, error))
