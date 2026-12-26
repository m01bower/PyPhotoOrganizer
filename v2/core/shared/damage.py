"""Whether a photo or video is whole, and why a file could not be read, in plain words (CC-089).

What: why(error) turns a system's read error into one sentence; picture_damage() and video_damage() say what is
wrong with a file that opens but is cut off or damaged, or None.
Why: an import that cannot read a file, or that copies half a photo, must name it: "Safe to delete the originals"
is only true of files that were read to the end.
Outcome: plain checks of the file itself. A kind of file the app cannot judge (a RAW file's picture data, an MKV) is
never called damaged: RAW and TIFF files are checked for data their own index says is past the end of the file.
"""
from __future__ import annotations

import errno
import re
import struct
from pathlib import Path
from typing import BinaryIO

from PIL import Image

EMPTY = "The file is empty (0 bytes), so there was nothing to import."
NOT_A_PICTURE = "This file could not be opened as a picture, so it was not imported. It may be damaged."
CANNOT_SHOW = "This photo is damaged: it cannot be shown. It was copied as it is."
CUT_OFF_PHOTO = "This photo is damaged or cut off: only part of the picture can be shown. It was copied as it is."
CUT_OFF_VIDEO = "This video is damaged or cut off: part of it is missing. It was copied as it is."
DETAILS_UNREAD = ("This photo's details (date, camera) could not be read; the picture itself is fine. It was copied as "
                  "it is.")
GONE = "The file is no longer there. Was the card or disk taken out?"
NO_PERMISSION = "This computer has no permission to read the file."

FILE_DAMAGE = (CANNOT_SHOW, CUT_OFF_PHOTO, CUT_OFF_VIDEO, DETAILS_UNREAD)
"""The words of a photo or video copied as it is although part of the file is damaged (CC-103): shown on the photo
itself (Details, the thumbnail's warning mark) and asked about in Needs review › Damaged files."""
ISSUE = "damaged_file"
"""The PhotoIssues kind of a damaged file (CC-103); core.imports adds and clears it."""
WEAKER = DETAILS_UNREAD
"""The words a picture found damaged replaces (copies._hash): a cut-off picture is the worse news."""


def file_damage_sql(pid: str) -> str:
    """SQL: the damage words of the photo's kept file (pid an SQL expression), or NULL when the file is whole.
    Read from the import that brought the kept file in, so photos imported before CC-103 show it too."""
    marks = ", ".join("'" + w.replace("'", "''") + "'" for w in FILE_DAMAGE)
    return (f"(SELECT s.read_error FROM ImportStaging s WHERE s.photo_id = {pid} AND s.is_kept = 1 "
            f"AND s.read_error IN ({marks}) ORDER BY s.id DESC LIMIT 1)")


def details_damage(tags: dict[str, object]) -> bool:
    """ExifTool said the file's details block is broken (a warning or error of its own, not a [minor] one)."""
    for key, value in tags.items():
        name = key.rsplit(":", 1)[-1]
        if name not in ("Warning", "Error") or not isinstance(value, str):
            continue
        if value.startswith("[minor]") or value == "not read":
            continue
        if _BROKEN_WORDS.search(value):
            return True
    return False


_BROKEN_WORDS = re.compile(r"malformed|corrupt|truncated|bad |invalid|error|missing|unexpected|can't read|"
                           r"not valid|damaged|unreadable", re.IGNORECASE)


_PICTURES = frozenset({".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".gif", ".bmp", ".webp", ".heic", ".heif"})
"""Pictures the app always can open when they are whole."""
_BOXED = frozenset({".mov", ".mp4", ".m4v", ".3gp", ".3g2"})


def why(error: OSError) -> str:
    """One sentence for a file that could not be read."""
    if error.errno in (errno.EACCES, errno.EPERM):
        return NO_PERMISSION
    if error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ENODEV, errno.ENXIO, errno.ESTALE):
        return GONE
    if error.errno == errno.EIO:
        return "The disk or card could not read the file. It may be failing."
    return f"The file could not be read ({error.strerror or error})."


def picture_damage(name: str, data: bytes, error: Exception | None) -> str | None:
    """What is wrong with a picture. error: what opening and decoding it raised, or None when all of it decoded."""
    suffix = Path(name).suffix.lower()
    if data[:4] in (b"II*\0", b"MM\0*"):              # TIFF, and the RAW files built like one
        return CUT_OFF_PHOTO if _points_past_the_end(data) else None
    if error is None or suffix not in _PICTURES or isinstance(error, Image.DecompressionBombError):
        return None
    return CANNOT_SHOW if isinstance(error, Image.UnidentifiedImageError) else CUT_OFF_PHOTO


def _points_past_the_end(data: bytes) -> bool:
    """A TIFF's own lists of picture data name bytes the file no longer has."""
    order, size = "<" if data[:2] == b"II" else ">", len(data)
    sizes = {3: ("H", 2), 4: ("I", 4), 13: ("I", 4)}

    def values(entry: int) -> list[int]:
        _, kind, count = struct.unpack_from(order + "HHI", data, entry)
        code, width = sizes.get(kind, ("", 0))
        if not width or count > 1_000_000:
            return []
        at = entry + 8 if width * count <= 4 else struct.unpack_from(order + "I", data, entry + 8)[0]
        return list(struct.unpack_from(f"{order}{count}{code}", data, at))
    todo, seen = [struct.unpack_from(order + "I", data, 4)[0]], set()
    try:
        while todo:
            at = todo.pop()
            if not at or at in seen or len(seen) > 50:
                continue
            seen.add(at)
            count = struct.unpack_from(order + "H", data, at)[0]
            tags = {struct.unpack_from(order + "H", data, at + 2 + 12 * i)[0]: at + 2 + 12 * i for i in range(count)}
            for start, length in ((273, 279), (324, 325), (513, 514)):
                if start in tags and length in tags:
                    if any(o + n > size for o, n in zip(values(tags[start]), values(tags[length])) if o != 0xFFFFFFFF):
                        return True
            todo += values(tags[330]) if 330 in tags else []
            todo.append(struct.unpack_from(order + "I", data, at + 2 + 12 * count)[0])
    except struct.error:
        return True                                    # the index itself is past the end
    return False


def video_damage(path: Path) -> str | None:
    """A MOV or MP4 whose parts do not end where they say, or that has no index; an AVI shorter than it says."""
    suffix, size = path.suffix.lower(), path.stat().st_size
    with path.open("rb") as f:
        if suffix in _BOXED:
            return CUT_OFF_VIDEO if not _boxes_whole(f, size) else None
        if suffix == ".avi":
            head = f.read(12)
            whole = len(head) == 12 and head[:4] == b"RIFF" and struct.unpack("<I", head[4:8])[0] + 8 <= size + 1
            return None if whole else CUT_OFF_VIDEO
    return None


def _boxes_whole(f: BinaryIO, size: int) -> bool:
    at, index = 0, False
    while at + 8 <= size:
        f.seek(at)
        head = f.read(16)
        length, kind = struct.unpack(">I4s", head[:8])
        if length == 1:
            length = struct.unpack(">Q", head[8:16])[0] if len(head) == 16 else 0
        elif length == 0:                              # "to the end of the file"
            length = size - at
        index = index or kind in (b"moov", b"moof")
        if length < 8:
            return index                               # padding after the last part
        if at + length > size:
            return False
        at += length
    return index
