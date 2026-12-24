"""Sidecars are absorbed, not copied (Spec 3; CC-058, reversing CC-006's archive copies).

What: absorb() reads a sidecar file once and returns what the database keeps of it. A sidecar up to
INLINE_LIMIT bytes is kept whole, byte for byte. A larger one keeps only its metadata parts, byte for
byte: for a zip (Mylio's .myb holds the photo again, the iPhone's edited copies, a Live Photo's video
and Apple's Adjustments.plist) a zip of just the metadata parts; for a text sidecar (an .xmp, an .AAE)
the file with its embedded pictures (base64 thumbnails) taken out. Pictures and videos are never kept;
`dropped` says what was not kept ("3 pictures and 1 video, 8.8 MB, not kept"). sha256 and size always
describe the sidecar as found.
Why: an editing app's companion files are tens of megabytes of pictures; the metadata in them is a few
kilobytes. The archive holds images only, and the database stays small.
Outcome: every module that writes Sidecars uses the same rule; a large file is never read whole into
memory (a zip is streamed part by part, and only metadata parts are read).
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

INLINE_LIMIT = 64 * 1024
"""Largest sidecar, in bytes, kept whole in Sidecars.content."""
PART_LIMIT = 1024 * 1024
"""Largest metadata part (or stripped text sidecar) kept from a larger sidecar."""
TEXT_LIMIT = 8 * 1024 * 1024
"""Largest text sidecar read to take its embedded pictures out; a larger one keeps only its read fields."""
TEXT_KINDS = frozenset({"xmp", "aae", "dop", "cos", "on1", "pp3", "takeout_json", "picasa_ini", "other"})
"""Sidecar kinds that are text (or small settings files): kept whole when small, stripped of pictures when large."""

PICTURE_ENDINGS = frozenset({".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff", ".dng", ".gif", ".webp",
                             ".avif", ".bmp"})
VIDEO_ENDINGS = frozenset({".mov", ".mp4", ".m4v", ".avi"})
METADATA_ENDINGS = frozenset({".plist", ".aae", ".xmp", ".json", ".xml", ".txt", ".ini"})
EDITED_NAMES = ("fullsizerender", "penultimatefullsizerender")
"""Apple's edited copies inside a Photos bundle (FullSizeRender.jpeg, PenultimateFullSizeRender.jpg)."""
EDITED_NOTE = "edited on the iPhone"
"""The words a dropped note uses for Apple's edited copies (imports counts them by it)."""

_CHUNK = 1024 * 1024
_BASE64_BLOB = re.compile(rb">\s*[A-Za-z0-9+/=\s]{2048,}<")
"""An element whose text is a long base64 run: an embedded picture (xmpGImg:image, a thumbnail)."""


@dataclass(frozen=True)
class Absorbed:
    """What the database keeps of one sidecar."""
    content: bytes | None        # the whole sidecar (dropped None), or its kept metadata parts
    sha256: str                  # of the sidecar as found
    size: int
    dropped: str | None          # what was not kept; None when content is the whole sidecar


def file_sha256(path: Path) -> tuple[str, int]:
    """SHA-256 and size of a file, read in chunks."""
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def bytes_sha256(data: bytes) -> str:
    """SHA-256 of bytes in hand (an edited picture read out of a .myb, CC-093)."""
    return hashlib.sha256(data).hexdigest()


def amount(size: int) -> str:
    """A size in plain words: "8.8 MB", "120 KB"."""
    if size >= 1_000_000:
        return f"{size / 1_000_000:.1f} MB"
    return f"{max(1, round(size / 1000))} KB"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _note(pictures: int, edited: int, videos: int, others: int, size: int) -> str:
    """'3 pictures (2 edited on the iPhone) and 1 video, 8.8 MB, not kept'."""
    parts = []
    if pictures:
        parts.append(_plural(pictures, "picture") + (f" ({edited} {EDITED_NOTE})" if edited else ""))
    if videos:
        parts.append(_plural(videos, "video"))
    if others:
        parts.append(_plural(others, "other file"))
    what = " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts) or "the file"
    return f"{what}, {amount(size)}, not kept"


def is_metadata_part(name: str, size: int) -> bool:
    """A part of a bundle kept byte for byte: a small metadata file (a plist, an .AAE, an .xmp)."""
    low = name.lower().rsplit("/", 1)[-1]
    return Path(low).suffix in METADATA_ENDINGS and size <= PART_LIMIT and not name.endswith("/")


def _absorb_zip(path: Path, sha: str, size: int) -> Absorbed:
    """Keep a zip's metadata parts (streamed one by one); count what is dropped."""
    out = io.BytesIO()
    kept = 0
    pictures = edited = videos = others = 0
    dropped_bytes = 0
    with zipfile.ZipFile(path) as z, zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as keep:
        for info in z.infolist():
            if info.is_dir():
                continue
            if is_metadata_part(info.filename, info.file_size):
                with z.open(info) as f:
                    data = f.read(PART_LIMIT + 1)
                keep.writestr(zipfile.ZipInfo(info.filename, info.date_time), data)
                kept += 1
                continue
            dropped_bytes += info.file_size
            ending = Path(info.filename.lower()).suffix
            if ending in PICTURE_ENDINGS:
                pictures += 1
                edited += Path(info.filename).name.lower().startswith(EDITED_NAMES)
            elif ending in VIDEO_ENDINGS:
                videos += 1
            else:
                others += 1
    note = _note(pictures, edited, videos, others, dropped_bytes) if dropped_bytes or pictures or videos else None
    return Absorbed(out.getvalue() if kept else None, sha, size, note or "nothing, not kept")


def _strip_text(data: bytes) -> tuple[bytes, int]:
    """A text sidecar without its embedded pictures (each long base64 element emptied); how many."""
    count = 0

    def empty(_: re.Match[bytes]) -> bytes:
        nonlocal count
        count += 1
        return b"><"
    return _BASE64_BLOB.sub(empty, data), count


def absorb(path: Path, kind: str) -> Absorbed:
    """What the database keeps of the sidecar at path (OSError when it cannot be read)."""
    if kind != "iphone_render" and path.stat().st_size <= INLINE_LIMIT:     # an edited copy is a picture
        data = path.read_bytes()
        if len(data) <= INLINE_LIMIT:
            return Absorbed(data, hashlib.sha256(data).hexdigest(), len(data), None)
    sha, size = file_sha256(path)
    if kind != "iphone_render" and zipfile.is_zipfile(path):
        try:
            return _absorb_zip(path, sha, size)
        except (zipfile.BadZipFile, OSError, ValueError, EOFError):
            pass                                   # a broken bundle: only its read fields are kept
    if kind in TEXT_KINDS and size <= TEXT_LIMIT:
        stripped, pictures = _strip_text(path.read_bytes())
        if len(stripped) <= PART_LIMIT:
            return Absorbed(stripped, sha, size,
                            _note(pictures, 0, 0, 0, size - len(stripped)) if pictures else None)
    if kind == "iphone_render":
        return Absorbed(None, sha, size, f"1 picture ({EDITED_NOTE}), {amount(size)}, not kept")
    return Absorbed(None, sha, size, f"the file, {amount(size)}, not kept (its fields were read)")


def kept_parts(content: bytes | None) -> dict[str, bytes]:
    """The parts of a large sidecar's kept zip by name; empty for anything else."""
    if not content or not content.startswith(b"PK"):
        return {}
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            return {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    except (zipfile.BadZipFile, ValueError):
        return {}


def read_part(path: Path, wanted: str, limit: int) -> bytes | None:
    """One part of a zip on disk whose name (without folders, any case) starts with wanted, read only
    when it is at most limit bytes; None when there is none (or the file is no zip). OSError when the
    file cannot be read."""
    try:
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                name = info.filename.rsplit("/", 1)[-1].lower()
                if name.startswith(wanted.lower()) and Path(name).suffix in PICTURE_ENDINGS | METADATA_ENDINGS:
                    if info.file_size > limit:
                        return None
                    with z.open(info) as f:
                        return f.read(limit + 1)
    except (zipfile.BadZipFile, ValueError, EOFError):
        return None
    return None
