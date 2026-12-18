"""A HEIC's own turn: the irot box of its container, read from the file's boxes (shared by C5, C6, C7, C12).

What: container_flag(path) is the EXIF-style orientation flag the decoder applies on its own: libheif
(through pillow_heif) always turns a HEIC, HEIF or AVIF by its primary picture's irot box, and the
HEIF standard makes the EXIF flag inside the file informative only (other apps ignore it).
rotation_flag(degrees) is the same flag from ExifTool's QuickTime:Rotation (the irot box as read at
import). is_heif(name) says whether a file is one of these formats.
Why: the EXIF flag of such a file says nothing about how it is shown: an irot-only file says 1, and a
turn written into the file changes the EXIF flag but not the irot box. Taking the EXIF flag drew photos
sideways, or with a turn undone.
Outcome: the flag of the irot box (1 when it has none), or None when the file cannot be read this
way or is mirrored (imir), where the caller keeps the EXIF flag.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import BinaryIO

HEIF_SUFFIXES = (".heic", ".heif", ".hif", ".avif")
MAX_META = 4 * 1024 * 1024            # a meta box larger than this is not read
# irot's angle (quarter turns anticlockwise) -> the EXIF flag of that display turn
_IROT_FLAG = {0: 1, 1: 8, 2: 3, 3: 6}


def _boxes(data: bytes, start: int = 0, end: int | None = None) -> dict[bytes, list[bytes]]:
    """The boxes in data[start:end], by type, each as its body."""
    out: dict[bytes, list[bytes]] = {}
    pos, end = start, len(data) if end is None else end
    while pos + 8 <= end:
        size, kind = struct.unpack(">I4s", data[pos:pos + 8])
        head = 8
        if size == 1:
            size, head = struct.unpack(">Q", data[pos + 8:pos + 16])[0], 16
        elif size == 0:
            size = end - pos
        if size < head or pos + size > end:
            break
        out.setdefault(kind, []).append(data[pos + head:pos + size])
        pos += size
    return out


def _meta(f: BinaryIO) -> bytes | None:
    """The body of the file's top-level meta box."""
    f.seek(0)
    while True:
        head = f.read(8)
        if len(head) < 8:
            return None
        size, kind = struct.unpack(">I4s", head)
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0] - 8
        elif size == 0:
            return None
        if kind == b"meta":
            body = size - 8
            return f.read(body) if 0 < body <= MAX_META else None
        if size < 8:
            return None
        f.seek(size - 8, 1)


def _properties_of(meta: bytes, item: int) -> list[tuple[bytes, bytes]]:
    """The primary item's properties in order (type, body), from ipco and ipma."""
    boxes = _boxes(meta, 4)                                       # meta is a full box
    iprp = _boxes(boxes.get(b"iprp", [b""])[0])
    ipco = iprp.get(b"ipco", [b""])[0]
    props: list[tuple[bytes, bytes]] = []
    pos = 0
    while pos + 8 <= len(ipco):
        size, kind = struct.unpack(">I4s", ipco[pos:pos + 8])
        if size < 8:
            break
        props.append((kind, ipco[pos + 8:pos + size]))
        pos += size
    out: list[tuple[bytes, bytes]] = []
    for ipma in iprp.get(b"ipma", []):
        version, flags = ipma[0], int.from_bytes(ipma[1:4], "big")
        count = struct.unpack(">I", ipma[4:8])[0]
        pos = 8
        for _ in range(count):
            if version < 1:
                item_id, pos = struct.unpack(">H", ipma[pos:pos + 2])[0], pos + 2
            else:
                item_id, pos = struct.unpack(">I", ipma[pos:pos + 4])[0], pos + 4
            n, pos = ipma[pos], pos + 1
            for _ in range(n):
                if flags & 1:
                    index, pos = struct.unpack(">H", ipma[pos:pos + 2])[0] & 0x7FFF, pos + 2
                else:
                    index, pos = ipma[pos] & 0x7F, pos + 1
                if item_id == item and 0 < index <= len(props):
                    out.append(props[index - 1])
    return out


def container_flag(path: Path) -> int | None:
    """The EXIF-style flag of the HEIC's irot box (1 without one); None when unreadable or mirrored."""
    try:
        with open(path, "rb") as f:
            meta = _meta(f)
        if meta is None:
            return None
        pitm = _boxes(meta, 4).get(b"pitm")
        if not pitm:
            return None
        body = pitm[0]
        item = struct.unpack(">H", body[4:6])[0] if body[0] == 0 else struct.unpack(">I", body[4:8])[0]
        flag = 1
        for kind, prop in _properties_of(meta, item):
            if kind == b"imir":
                return None
            if kind == b"irot" and prop:
                flag = _IROT_FLAG[prop[0] & 3]
        return flag
    except (OSError, struct.error, IndexError):
        return None


def is_heif(name: str | Path) -> bool:
    """A HEIC, HEIF or AVIF file, by its name."""
    return str(name).lower().endswith(HEIF_SUFFIXES)


def rotation_flag(degrees: object) -> int:
    """The flag of ExifTool's QuickTime:Rotation of a HEIC (degrees anticlockwise; none or unreadable: 1)."""
    try:
        quarter = round(float(str(degrees)) / 90) % 4
    except ValueError:
        return 1
    return _IROT_FLAG[quarter]
