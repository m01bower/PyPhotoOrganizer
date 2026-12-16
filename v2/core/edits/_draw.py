"""Drawing a photo with edit instructions: the live preview, and the pixels the analysers read.

What: base() decodes a photo once, upright as its orientation flag says, at
screen size, and keeps it in memory (the newest few photos); apply() draws a
list of instructions on it; encode() makes browser bytes.
Why: while a slider moves the preview is drawn about every 150 ms, so decoding
a 12 MP original each time is too slow (SD-12).
Outcome: a preview of a 12 MP JPEG is drawn in tens of milliseconds once its
base copy is in memory.

The slider, crop and straighten maths is the same as core.images' _render, so the
preview and the thumbnails agree. Quick Fix, Auto Enhance and red-eye are drawn
here; core.images does not draw them yet (see the module report).
"""
from __future__ import annotations

import io
import math
import sqlite3
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageEnhance

from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.edits import _store
from core.shared import runtime, storage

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
        file_flag = int(img.info.get("original_orientation") or img.getexif().get(0x0112) or 1)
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


# -- instructions ----------------------------------------------------------

def _straighten(img: Image.Image, angle: float) -> Image.Image:
    """Turn by angle degrees clockwise and crop the angled edges away, keeping the shape (as core.images)."""
    if not angle:
        return img
    w, h = img.size
    t = math.radians(abs(angle))
    scale = min(w / (w * math.cos(t) + h * math.sin(t)), h / (w * math.sin(t) + h * math.cos(t)))
    turned = img.rotate(-angle, resample=Image.Resampling.BICUBIC)
    cw, ch = max(1, int(w * scale)), max(1, int(h * scale))
    left, top = (w - cw) // 2, (h - ch) // 2
    return turned.crop((left, top, left + cw, top + ch))


def _crop(img: Image.Image, p: dict[str, Any]) -> Image.Image:
    w, h = img.size
    box = (round(float(p.get("left", 0)) * w), round(float(p.get("top", 0)) * h),
           round(float(p.get("right", 1)) * w), round(float(p.get("bottom", 1)) * h))
    if box[2] - box[0] < 1 or box[3] - box[1] < 1:
        return img
    return img.crop(box)


def _factor(amount: float) -> float:
    return max(0.0, 1.0 + amount / 100.0)


def _sample(img: Image.Image) -> np.ndarray:
    """About 64,000 pixels of the picture as float RGB, for measuring."""
    small = img.copy()
    small.thumbnail((320, 320), Image.Resampling.NEAREST)
    return np.asarray(small, dtype=np.float32).reshape(-1, 3)


def quick_fix(img: Image.Image) -> Image.Image:
    """Auto levels, contrast and colour together (Picasa's I'm Feeling Lucky): each channel is
    stretched between its 0.5% and 99.5% points (removing a colour cast and widening the tones),
    then flat colours get a little more saturation."""
    px = _sample(img)
    lo = np.percentile(px, 0.5, axis=0)
    hi = np.percentile(px, 99.5, axis=0)
    ramp = np.arange(256, dtype=np.float32)
    lut: list[int] = []
    for c in range(3):
        span = max(float(hi[c] - lo[c]), 256 / 2.5)       # never stretch a channel more than 2.5 times
        low = min(float(lo[c]), 255 - span)
        lut += np.clip((ramp - low) * 255.0 / span, 0, 255).round().astype(np.uint8).tolist()
    img = img.point(lut)
    sat = _saturation(_sample(img))
    if sat < 0.25:
        img = ImageEnhance.Color(img).enhance(1.0 + min(0.3, 0.25 - sat))
    return img


def _saturation(px: np.ndarray) -> float:
    mx, mn = px.max(axis=1), px.min(axis=1)
    return float(np.mean(np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)))


def auto_amounts(img: Image.Image) -> dict[str, int]:
    """Today's Auto Enhance analysis (image_modifier.auto_enhance): brightness towards a mean of 128,
    contrast towards a spread of 64, saturation towards a lively mean, each kept within safe limits."""
    px = _sample(img)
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
    img = ImageEnhance.Brightness(img).enhance(_factor(a["brightness"]))
    img = ImageEnhance.Contrast(img).enhance(_factor(a["contrast"]))
    return ImageEnhance.Color(img).enhance(_factor(a["saturation"]))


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


def apply(img: Image.Image, edits: list[tuple[str, dict[str, Any]]]) -> Image.Image:
    """Draw the instructions in order. 'underwater' belongs to C16 and is not drawn here."""
    for kind, p in edits:
        if kind == "straighten":
            img = _straighten(img, float(p.get("angle", 0)))
        elif kind == "crop":
            img = _crop(img, p)
        elif kind == "brightness":
            img = ImageEnhance.Brightness(img).enhance(_factor(float(p.get("amount", 0))))
        elif kind == "contrast":
            img = ImageEnhance.Contrast(img).enhance(_factor(float(p.get("amount", 0))))
        elif kind == "saturation":
            img = ImageEnhance.Color(img).enhance(_factor(float(p.get("amount", 0))))
        elif kind == "quick_fix":
            img = quick_fix(img)
        elif kind == "auto_enhance":
            img = auto_enhance(img)
        elif kind == "red_eye":
            img = red_eye(img, p.get("eyes", []))
    return img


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
