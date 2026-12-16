"""Drawing a photo at a size: decode, turn, apply edit instructions, shrink, encode.

What: render() turns one source file into browser-ready bytes at one or more
sizes, decoding the original once.
Why: browsers cannot show HEIC or TIFF, and every screen must see the photo
turned and edited the same way (SD-16).
Outcome: JPEG or WebP bytes keeping the colour profile; videos give a frame
(ffmpeg) or a plain placeholder.
"""
from __future__ import annotations

import io
import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance

from core.contracts.errors import ErrorCode, ServiceError

try:  # HEIC support; the version 2 venv has pillow_heif
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pass

# Medium-format and stitched panoramas pass Pillow's default 89 MP bomb guard.
Image.MAX_IMAGE_PIXELS = 500_000_000

# Long side in pixels; full is the original size. Phone is the ~10 KB WebP (SD-13).
SIZES: dict[str, int | None] = {"phone": 160, "small": 200, "medium": 400, "large": 800,
                                "screen": 1600, "full": None}
THUMB_SIZES = ("phone", "small", "medium", "large")
WEBP_SIZES = frozenset({"phone"})
QUALITY = {"phone": 60, "small": 82, "medium": 85, "large": 85, "screen": 88, "full": 92}
FULL_PIXELS = 0  # thumbnail_size value used for "full" (never cached)

VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".m4v", ".avi", ".mpg", ".mpeg", ".3gp", ".mts", ".m2ts",
                              ".wmv", ".mkv", ".webm"})

# EXIF orientation -> the Pillow transpose that shows it upright, and that turn as a matrix on (x, y), y down.
_OPS: dict[int, Image.Transpose | None] = {
    1: None, 2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_90}
_MATRIX: dict[int, tuple[int, int, int, int]] = {
    1: (1, 0, 0, 1), 2: (-1, 0, 0, 1), 3: (-1, 0, 0, -1), 4: (1, 0, 0, -1),
    5: (0, 1, 1, 0), 6: (0, -1, 1, 0), 7: (0, -1, -1, 0), 8: (0, 1, -1, 0)}


@dataclass(frozen=True)
class Rendered:
    data: bytes
    media_type: str
    width: int
    height: int


def media_type(size: str) -> str:
    return "image/webp" if size in WEBP_SIZES else "image/jpeg"


def extension(size: str) -> str:
    return "webp" if size in WEBP_SIZES else "jpg"


def _failed(path: Path, why: str) -> ServiceError:
    return ServiceError(ErrorCode.EXTERNAL_FAILED, f"{path.name} could not be read", {"reason": why})


# -- orientation -----------------------------------------------------------

def _turn_between(file_orientation: int, wanted: int) -> Image.Transpose | None:
    """The transpose that takes the photo shown upright for file_orientation to wanted."""
    a, b, c, d = _MATRIX[wanted]
    e, f, g, h = _MATRIX[file_orientation]
    # wanted · inverse(file); these matrices are orthogonal, so the inverse is the transpose.
    m = (a * e + b * f, a * g + b * h, c * e + d * f, c * g + d * h)
    return _OPS[next(o for o, mat in _MATRIX.items() if mat == m)]


def _open_upright(path: Path, orientation: int | None, draft_px: int | None) -> tuple[Image.Image, bytes | None]:
    """Decode the file shown as its orientation flag says. orientation None: the file's own flag.

    Pillow turns TIFFs on load and pillow_heif shows HEIC by its irot box,
    leaving the EXIF flag in original_orientation; JPEG and PNG keep the flag.
    """
    img = Image.open(path)
    if draft_px and img.format == "JPEG":
        img.draft("RGB", (draft_px, draft_px))
    file_flag = int(img.info.get("original_orientation") or img.getexif().get(0x0112) or 1)
    img.load()
    left = int(img.getexif().get(0x0112) or 1)  # what the decoder has not applied
    icc = img.info.get("icc_profile")
    if left in _OPS and _OPS[left] is not None:
        img = img.transpose(_OPS[left])  # type: ignore[arg-type]
    wanted = orientation or file_flag
    if file_flag in _MATRIX and wanted in _MATRIX:
        turn = _turn_between(file_flag, wanted)
        if turn is not None:
            img = img.transpose(turn)
    return img, icc


def _to_rgb(img: Image.Image) -> tuple[Image.Image, bool]:
    """RGB pixels, and whether the colour profile still fits them."""
    if img.mode == "RGB":
        return img, True
    if img.mode in ("I;16", "I;16B", "I;16L", "I"):
        arr = np.asarray(img).astype(np.uint32)
        if arr.max(initial=0) > 255:
            arr = arr >> 8
        return Image.fromarray(arr.astype(np.uint8), "L").convert("RGB"), False
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        base = Image.new("RGB", rgba.size, (255, 255, 255))
        base.paste(rgba, mask=rgba.getchannel("A"))
        return base, img.mode == "RGBA"
    return img.convert("RGB"), False


# -- edit instructions -----------------------------------------------------

def _straighten(img: Image.Image, angle: float) -> Image.Image:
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


def _crop(img: Image.Image, p: dict[str, Any]) -> Image.Image:
    w, h = img.size
    left, top = float(p.get("left", 0)), float(p.get("top", 0))
    right, bottom = float(p.get("right", 1)), float(p.get("bottom", 1))
    box = (round(left * w), round(top * h), round(right * w), round(bottom * h))
    if box[2] - box[0] < 1 or box[3] - box[1] < 1:
        return img
    return img.crop(box)


def _amount(p: dict[str, Any]) -> float:
    return max(0.0, 1.0 + float(p.get("amount", 0)) / 100.0)


def apply_edits(img: Image.Image, edits: list[tuple[str, dict[str, Any]]]) -> Image.Image:
    """Apply the active instructions in order. quick_fix, auto_enhance, red_eye and
    underwater are not drawn yet (they need C12's and C16's algorithms)."""
    for kind, p in edits:
        if kind == "straighten":
            img = _straighten(img, float(p.get("angle", 0)))
        elif kind == "crop":
            img = _crop(img, p)
        elif kind == "brightness":
            img = ImageEnhance.Brightness(img).enhance(_amount(p))
        elif kind == "contrast":
            img = ImageEnhance.Contrast(img).enhance(_amount(p))
        elif kind == "saturation":
            img = ImageEnhance.Color(img).enhance(_amount(p))
    return img


# -- encoding --------------------------------------------------------------

def _encode(img: Image.Image, size: str, icc: bytes | None) -> Rendered:
    long_side = SIZES[size]
    if long_side is not None and max(img.size) > long_side:
        img = img.copy()
        img.thumbnail((long_side, long_side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    extra: dict[str, Any] = {"icc_profile": icc} if icc else {}
    if size in WEBP_SIZES:
        img.save(buf, "WEBP", quality=QUALITY[size], method=4, **extra)
    else:
        img.save(buf, "JPEG", quality=QUALITY[size], optimize=True, **extra)
    return Rendered(buf.getvalue(), media_type(size), img.width, img.height)


def render(path: Path, sizes: list[str], *, video: bool, orientation: int | None,
           edits: list[tuple[str, dict[str, Any]]]) -> dict[str, Rendered]:
    """Draw the file at each size (largest first, decoding once). EXTERNAL_FAILED when unreadable."""
    sizes = sorted(sizes, key=lambda s: SIZES[s] or 10**9, reverse=True)
    if video or path.suffix.lower() in VIDEO_EXTENSIONS:
        img, icc = _video_frame(path, SIZES[sizes[0]] or 1600), None
    else:
        draft = None if any(k in ("crop", "straighten") for k, _ in edits) else SIZES[sizes[0]]
        try:
            img, icc = _open_upright(path, orientation, draft)
            img, icc_fits = _to_rgb(img)
        except FileNotFoundError as exc:
            raise _failed(path, "the file is missing") from exc
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            raise _failed(path, str(exc)) from exc
        icc = icc if icc_fits else None
        img = apply_edits(img, edits)
    out: dict[str, Rendered] = {}
    for size in sizes:
        out[size] = _encode(img, size, icc)
    return out


# -- videos ----------------------------------------------------------------

def _video_frame(path: Path, long_side: int) -> Image.Image:
    """A frame from about one second in (ffmpeg), or a plain placeholder without ffmpeg."""
    if not path.exists():
        raise _failed(path, "the file is missing")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        for seek in (["-ss", "1"], []):
            try:
                run = subprocess.run([ffmpeg, "-v", "error", *seek, "-i", str(path), "-frames:v", "1",
                                      "-f", "image2pipe", "-vcodec", "png", "-"],
                                     capture_output=True, timeout=60, check=False)
            except (OSError, subprocess.TimeoutExpired):
                break
            if run.stdout:
                try:
                    return Image.open(io.BytesIO(run.stdout)).convert("RGB")
                except OSError:
                    break
    return placeholder(long_side)


def placeholder(long_side: int) -> Image.Image:
    """A dark 16:9 frame with a play triangle, for videos ffmpeg cannot read."""
    w, h = long_side, max(1, long_side * 9 // 16)
    img = Image.new("RGB", (w, h), (48, 48, 52))
    r = h // 5
    cx, cy = w // 2, h // 2
    ImageDraw.Draw(img).polygon([(cx - r // 2, cy - r), (cx - r // 2, cy + r), (cx + r, cy)], fill=(220, 220, 220))
    return img
