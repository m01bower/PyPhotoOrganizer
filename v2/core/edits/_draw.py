"""Drawing a photo with edit instructions: the live preview, and the pixels the analysers read.

What: base() decodes a photo once, upright as its orientation flag says, at
screen size, and keeps it in memory (the newest few photos); apply() draws a
list of instructions on it; encode() makes browser bytes.
Why: while a slider moves the preview is drawn about every 150 ms, so decoding
a 12 MP original each time is too slow (SD-12).
Outcome: a preview of a 12 MP JPEG is drawn in tens of milliseconds once its
base copy is in memory.

Every instruction, the underwater fix included, is drawn by core.shared.edit_maths,
the same code core.images draws thumbnails with, so the preview and the thumbnails agree.
"""
from __future__ import annotations

import io
import sqlite3
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.edits import _store
from core.shared import heif, runtime, storage
from core.shared.edit_maths import apply

try:  # HEIC support; the version 2 venv has pillow_heif
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pass

Image.MAX_IMAGE_PIXELS = 500_000_000

BASE_SIDE = 1600                       # the base copy's long side: the screen size
SIZES = {"screen": 1600, "large": 800, "medium": 400}
QUALITY = 85
KEEP = 6                               # base copies kept in memory

_OPS: dict[int, Image.Transpose | None] = {
    1: None, 2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_90}


# -- the base copy ---------------------------------------------------------

@dataclass(frozen=True)
class _Base:
    key: tuple[str, int]               # (file hash, orientation flag)
    image: Image.Image


_bases: OrderedDict[int, _Base] = OrderedDict()
_lock = threading.Lock()


def _current_file(conn: sqlite3.Connection, photo_id: int) -> tuple[str, int, str]:
    """(file hash, root, relative path) of the photo's current file: the newest archive revision, or
    the kept copy in staging while the photo waits for review."""
    row = conn.execute(
        "SELECT u.file_hash, u.root_id, u.relative_path FROM UniquePhotos u WHERE u.photo_id = ? "
        "AND u.root_id IS NOT NULL AND u.relative_path IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
        "ORDER BY u.revision_timestamp DESC LIMIT 1", (photo_id,)).fetchone()
    if row is None:
        row = conn.execute("SELECT file_hash, staging_root_id, staging_relative_path FROM ImportStaging "
                           "WHERE photo_id = ? AND status = 'Queued' AND staging_root_id IS NOT NULL "
                           "ORDER BY is_kept DESC, id DESC LIMIT 1", (photo_id,)).fetchone()
    if row is None:
        raise ServiceError(ErrorCode.NOT_FOUND, f"photo {photo_id} has no file", {"kind": "photo", "id": photo_id})
    return row[0] or "", int(row[1]), row[2]


def _decode(path: Path, orientation: int) -> Image.Image:
    """The picture upright as the orientation flag says, RGB, long side at most BASE_SIDE."""
    try:
        img = Image.open(path)
        if img.format == "JPEG":
            img.draft("RGB", (BASE_SIDE, BASE_SIDE))
        # a HEIC is shown by its irot box, whatever EXIF flag was written into it since (a written turn)
        heif_flag = heif.container_flag(path) if img.format in ("HEIF", "AVIF") or heif.is_heif(path) else None
        file_flag = heif_flag or int(img.info.get("original_orientation") or img.getexif().get(0x0112) or 1)
        img.load()
        left = int(img.getexif().get(0x0112) or 1)          # what the decoder has not applied
        if _OPS.get(left) is not None:
            img = img.transpose(_OPS[left])  # type: ignore[arg-type]
        if file_flag in _OPS and orientation in _OPS:
            for _ in range(_store.turns_between(file_flag, orientation)):
                img = img.transpose(Image.Transpose.ROTATE_270)
        img = img.convert("RGB")
    except FileNotFoundError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"{path.name} could not be read",
                           {"reason": "the file is missing"}) from exc
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"{path.name} could not be read", {"reason": str(exc)}) from exc
    if max(img.size) > BASE_SIDE:
        img.thumbnail((BASE_SIDE, BASE_SIDE), Image.Resampling.BILINEAR, reducing_gap=2.0)
    return img


def base(photo_id: int) -> Image.Image:
    """The photo's screen-size base copy (kept in memory). NOT_FOUND; INVALID_INPUT for a video;
    EXTERNAL_FAILED when the file cannot be read."""
    db = runtime.db()
    conn = db.connection()
    row = _store.photo(conn, photo_id)
    if row is None:
        raise not_found("photo", photo_id)
    if row["media_kind"] == "video":
        raise ServiceError(ErrorCode.INVALID_INPUT, "videos cannot be edited", {"field": "photo_id"})
    file_hash, root_id, rel = _current_file(conn, photo_id)
    key = (file_hash, int(row["orientation"] or 1))
    with _lock:
        hit = _bases.get(photo_id)
        if hit is not None and hit.key == key:
            _bases.move_to_end(photo_id)
            return hit.image
    img = _decode(storage.resolve(db, root_id, rel), key[1])
    with _lock:
        _bases[photo_id] = _Base(key, img)
        _bases.move_to_end(photo_id)
        while len(_bases) > KEEP:
            _bases.popitem(last=False)
    return img


def forget() -> None:
    with _lock:
        _bases.clear()


def preview(photo_id: int, edits: list[tuple[str, dict[str, Any]]], size: str) -> dict[str, Any]:
    """The photo drawn with the instructions at a size, as JPEG bytes."""
    img = base(photo_id)
    side = SIZES[size]
    if max(img.size) > side:   # shrink first: every instruction works in fractions of the picture
        img = img.copy()
        img.thumbnail((side, side), Image.Resampling.BILINEAR)
    img = apply(img, edits)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=QUALITY)
    return {"data": buf.getvalue(), "media_type": "image/jpeg", "width": img.width, "height": img.height}
