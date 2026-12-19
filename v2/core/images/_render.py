"""Drawing a photo at a size: decode, turn, apply edit instructions, shrink, encode.

What: render() turns one source file into browser-ready bytes at one or more
sizes, decoding the original once.
Why: browsers cannot show HEIC or TIFF, and every screen must see the photo
turned and edited the same way (SD-16).
Outcome: JPEG or WebP bytes keeping the colour profile; videos give a frame
(ffmpeg) or a plain placeholder. Edit instructions are drawn by
core.shared.edit_maths, the same code as C12's preview (CC-004 item 18).
"""
from __future__ import annotations

import io
import math
import shutil
import subprocess
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from core.contracts.errors import ErrorCode, ServiceError
from core.shared import edit_maths, heif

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
MARGIN = 1.25    # decode at least this much more than the size drawn, so straightening stays sharp
WORK_SIDE = 2400  # long side of the reduced working copy kept of a HEIC, PNG or TIFF
WORK_KEEP = 4     # working copies kept in memory (about 13 MB each at 2400 x 1800)

VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".m4v", ".avi", ".mpg", ".mpeg", ".3gp", ".mts", ".m2ts",
                              ".wmv", ".mkv", ".webm"})

VIDEO_MEDIA_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
                     ".mkv": "video/x-matroska", ".3gp": "video/3gpp", ".avi": "video/x-msvideo",
                     ".wmv": "video/x-ms-wmv", ".mpg": "video/mpeg", ".mpeg": "video/mpeg", ".mts": "video/mp2t",
                     ".m2ts": "video/mp2t"}
"""What a video file is sent as (CC-070). Chromium plays by what is inside, not by this name."""


def video_media_type(name: str) -> str:
    return VIDEO_MEDIA_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")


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

def _own_flag(img: Image.Image, path: Path) -> int:
    """The orientation flag the decoded picture is shown by: a HEIC's irot box (the decoder turns it so,
    whatever EXIF flag was written into it since), else the file's EXIF flag."""
    if img.format in ("HEIF", "AVIF") or heif.is_heif(path):
        flag = heif.container_flag(path)
        if flag is not None:
            return flag
    return int(img.info.get("original_orientation") or img.getexif().get(0x0112) or 1)


def _turn_between(file_orientation: int, wanted: int) -> Image.Transpose | None:
    """The transpose that takes the photo shown upright for file_orientation to wanted."""
    a, b, c, d = _MATRIX[wanted]
    e, f, g, h = _MATRIX[file_orientation]
    # wanted · inverse(file); these matrices are orthogonal, so the inverse is the transpose.
    m = (a * e + b * f, a * g + b * h, c * e + d * f, c * g + d * h)
    return _OPS[next(o for o, mat in _MATRIX.items() if mat == m)]


def edited_long_side(w: float, h: float, edits: list[tuple[str, dict[str, Any]]]) -> float:
    """The long side, in source pixels, of what the straightens and crops keep of a w x h picture."""
    for kind, p in edits:
        if kind == "straighten" and float(p.get("angle", 0) or 0):
            t = math.radians(abs(float(p["angle"])))
            scale = min(w / (w * math.cos(t) + h * math.sin(t)), h / (w * math.sin(t) + h * math.cos(t)))
            w, h = max(1.0, w * scale), max(1.0, h * scale)
        elif kind == "crop":
            fw = min(1.0, float(p.get("right", 1))) - max(0.0, float(p.get("left", 0)))
            fh = min(1.0, float(p.get("bottom", 1))) - max(0.0, float(p.get("top", 0)))
            if fw * w >= 1 and fh * h >= 1:
                w, h = w * fw, h * fh
    return max(w, h)


def _share(size: tuple[int, int], long_side: int | None, edits: list[tuple[str, dict[str, Any]]]) -> float:
    """The part of the full resolution a picture drawn at long_side needs (1.0: all of it). Crops are
    measured on the picture as shown, so both ways round are tried and the larger need is kept."""
    if long_side is None:
        return 1.0
    kept = min(edited_long_side(size[0], size[1], edits), edited_long_side(size[1], size[0], edits))
    return min(1.0, long_side * MARGIN / max(kept, 1.0))


@dataclass(frozen=True)
class _Decoded:
    image: Image.Image          # as the decoder gave it, before any turn
    file_flag: int              # the file's own orientation flag
    left: int                   # the flag the decoder has not applied
    icc: bytes | None
    full: tuple[int, int]       # the decoded size at full resolution


_work: OrderedDict[tuple[str, int, int], _Decoded] = OrderedDict()
_work_lock = threading.Lock()


def _file_key(path: Path) -> tuple[str, int, int]:
    st = path.stat()
    return str(path), st.st_mtime_ns, st.st_size


def _decode(path: Path, long_side: int | None, edits: list[tuple[str, dict[str, Any]]]) -> _Decoded:
    """The file decoded at the smallest size that still draws long_side well (None: full size).

    A JPEG is decoded reduced by the decoder itself (draft mode, 1/2 to 1/8). Other formats
    (HEIC above all) cannot be: they are decoded whole once and a reduced working copy (long
    side WORK_SIDE, or more when a crop needs it) is kept in memory for the next few drawings
    of the same file, so saving edit after edit stays fast."""
    key = _file_key(path)
    if long_side is not None:
        with _work_lock:
            hit = _work.get(key)
            if hit is not None:
                need = _share(hit.full, long_side, edits)
                if max(hit.image.size) >= math.ceil(max(hit.full) * need):
                    _work.move_to_end(key)
                    return hit
    img = Image.open(path)
    file_flag = _own_flag(img, path)
    need = _share(img.size, long_side, edits)
    if img.format == "JPEG" and need < 1.0:
        img.draft("RGB", (math.ceil(img.size[0] * need), math.ceil(img.size[1] * need)))
        img.load()
        return _Decoded(img, file_flag, int(img.getexif().get(0x0112) or 1), img.info.get("icc_profile"),
                        (img.size[0], img.size[1]))
    full = img.size
    img.load()
    out = _Decoded(img, file_flag, int(img.getexif().get(0x0112) or 1), img.info.get("icc_profile"), full)
    if long_side is None or need >= 1.0:
        return out
    side = max(math.ceil(max(full) * need), WORK_SIDE)
    if side >= max(full) or img.mode not in ("RGB", "RGBA", "L", "LA"):
        return out
    scale = side / max(full)
    small = img.resize((max(1, round(full[0] * scale)), max(1, round(full[1] * scale))),
                       Image.Resampling.LANCZOS, reducing_gap=2.0)
    work = _Decoded(small, out.file_flag, out.left, out.icc, full)
    with _work_lock:
        _work[key] = work
        _work.move_to_end(key)
        while len(_work) > WORK_KEEP:
            _work.popitem(last=False)
    return work


def forget() -> None:
    """Drop the working copies kept in memory."""
    with _work_lock:
        _work.clear()


def _open_upright(path: Path, orientation: int | None, long_side: int | None,
                  edits: list[tuple[str, dict[str, Any]]]) -> tuple[Image.Image, bytes | None]:
    """Decode the file shown as its orientation flag says. orientation None: the file's own flag.

    Pillow turns TIFFs on load and pillow_heif shows HEIC by its irot box (_own_flag reads that box,
    not the EXIF flag, which a written turn changes alone); JPEG and PNG keep the flag.
    """
    d = _decode(path, long_side, edits)
    img = d.image
    if d.left in _OPS and _OPS[d.left] is not None:
        img = img.transpose(_OPS[d.left])  # type: ignore[arg-type]
    wanted = orientation or d.file_flag
    if d.file_flag in _MATRIX and wanted in _MATRIX:
        turn = _turn_between(d.file_flag, wanted)
        if turn is not None:
            img = img.transpose(turn)
    return img, d.icc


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
        try:
            img, icc = _open_upright(path, orientation, SIZES[sizes[0]], edits)
            img, icc_fits = _to_rgb(img)
        except FileNotFoundError as exc:
            raise _failed(path, "the file is missing") from exc
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            raise _failed(path, str(exc)) from exc
        icc = icc if icc_fits else None
        img = edit_maths.apply(img, edits)
    out: dict[str, Rendered] = {}
    for size in sizes:
        out[size] = _encode(img, size, icc)
    return out


# -- full-size copies --------------------------------------------------------

# Formats an edited copy is written in (its own); any other file (RAW) goes out as it is.
WRITE_FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".heic": "HEIF", ".heif": "HEIF", ".tif": "TIFF",
                 ".tiff": "TIFF", ".png": "PNG", ".webp": "WEBP"}
COPY_QUALITY = 95
# Tags of a TIFF's first IFD that describe its pixel layout (or hold XMP, IPTC, Photoshop data or the
# colour profile), not the photo: never carried into a copy, which has its own layout.
_LAYOUT_TAGS = {254, 255, 256, 257, 258, 259, 262, 263, 266, 273, 277, 278, 279, 280, 281, 284, 317, 320, 322,
                323, 324, 325, 338, 339, 340, 341, 513, 514, 529, 530, 531, 532, 700, 33723, 34377, 34675}


def file_flag(path: Path) -> int:
    """The orientation flag the file itself is shown by (1 when it has none). Reads the header only."""
    with Image.open(path) as img:
        return _own_flag(img, path)


def write_full(path: Path, dest: Path, *, orientation: int | None, edits: list[tuple[str, dict[str, Any]]]) -> None:
    """Write the photo at full size as it is shown, every edit drawn, into dest in the file's own
    format: upright with orientation flag 1, keeping its EXIF (dates, GPS, camera) and colour profile.
    The file's embedded XMP is not carried over: it may hold the old orientation and the app's own
    edit instructions, which are now in the pixels. EXTERNAL_FAILED when unreadable or unwritable."""
    fmt = WRITE_FORMATS[path.suffix.lower()]
    try:
        with Image.open(path) as raw:
            exif = raw.getexif()
            sub = exif.get_ifd(0x8769)                              # read now: TIFF reads it lazily
            exif.get_ifd(0x8825)
        img, icc = _open_upright(path, orientation, None, [])
        img, icc_fits = _to_rgb(img)
        img = edit_maths.apply(img, edits)
        for tag in _LAYOUT_TAGS & set(exif):
            del exif[tag]
        exif[0x0112] = 1
        if sub:
            sub[0xA002], sub[0xA003] = img.width, img.height       # ExifImageWidth and Height
        extra: dict[str, Any] = {"exif": exif.tobytes()}
        if icc and icc_fits:
            extra["icc_profile"] = icc
        if fmt in ("JPEG", "WEBP", "HEIF"):
            extra["quality"] = COPY_QUALITY
        img.save(dest, fmt, **extra)
    except FileNotFoundError as exc:
        raise _failed(path, "the file is missing") from exc
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        dest.unlink(missing_ok=True)
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"{path.name}: the edited copy could not be written",
                           {"reason": str(exc)}) from exc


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
