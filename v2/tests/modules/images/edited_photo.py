"""A four-colour synthetic photo with EXIF, and checks of what an edited copy of it shows (CC-029).

The picture as shown: red top left, green top right, blue bottom left, yellow bottom right.
EDITS are what the app stores for "turned right once, straightened 3 degrees, cropped to the
top half": turned right, the shown photo has blue top left and red top right, so the copy is a
wide picture with blue on the left and red on the right, and no green or yellow anywhere.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from core.db.connection import Database, utc_now
from core.shared import exiftool

RED, GREEN, BLUE, YELLOW = (220, 30, 30), (30, 200, 40), (30, 50, 220), (230, 220, 30)
TAKEN = "2019:07:14 15:30:12"
TURNED_RIGHT = 6                                  # the orientation flag after one turn right from 1
EDITS = [("straighten", {"angle": 3.0}),
         ("crop", {"shape": "free", "orientation": "wide", "left": 0.0, "top": 0.0, "right": 1.0, "bottom": 0.5})]


def quadrants(w: int = 400, h: int = 300) -> Image.Image:
    img = Image.new("RGB", (w, h))
    for colour, box in ((RED, (0, 0, w // 2, h // 2)), (GREEN, (w // 2, 0, w, h // 2)),
                        (BLUE, (0, h // 2, w // 2, h)), (YELLOW, (w // 2, h // 2, w, h))):
        img.paste(colour, box)
    return img


def write_photo(path: Path, *, flag: int = 1, size: tuple[int, int] = (400, 300), fmt: str = "JPEG") -> Path:
    """The quadrants shown upright, stored with orientation flag 1 or 6 (pixels turned left, flag
    says turn right), with a date, camera and GPS in EXIF."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = quadrants(*size)
    if flag == 6:
        img = img.transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[0x0112] = flag
    exif[0x010F], exif[0x0110] = "Canon", "EOS 80D"
    exif.get_ifd(0x8769)[0x9003] = TAKEN
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "N", (43.0, 46.0, 0.0), "E", (11.0, 15.0, 0.0)
    if fmt == "HEIF":
        import pillow_heif
        pillow_heif.register_heif_opener()
    img.save(path, fmt, exif=exif.tobytes(), **({"quality": 95} if fmt in ("JPEG", "HEIF") else {}))
    return path


def store_edits(db: Database, photo_id: int, orientation: int = TURNED_RIGHT,
                edits: list[tuple[str, dict[str, Any]]] = EDITS) -> None:
    """Store the app's edits as C12 does: active PhotoEdits rows in order and the orientation flag."""
    def write(c: Any) -> None:
        for i, (kind, params) in enumerate(edits, 1):
            c.execute("INSERT INTO PhotoEdits (photo_id, position, kind, params, request_id, created_timestamp) "
                      "VALUES (?, ?, ?, ?, 'test', ?)", (photo_id, i, kind, json.dumps(params), utc_now()))
        c.execute("UPDATE PhotoFields SET orientation = ? WHERE photo_id = ?", (orientation, photo_id))
    db.write(write)


def _at(px: np.ndarray, fx: float, fy: float) -> tuple[int, ...]:
    h, w = px.shape[:2]
    return tuple(int(v) for v in px[int(fy * (h - 1)), int(fx * (w - 1))])


def _near(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    return max(abs(x - y) for x, y in zip(a, b)) < 40


def check_edited(path: Path) -> None:
    """The copy shows the edited photo upright with flag 1: wide, blue left, red right, no green or yellow."""
    with Image.open(path) as img:
        assert int(img.getexif().get(0x0112) or 1) == 1
        px = np.asarray(img.convert("RGB"), dtype=np.float32)
    h, w = px.shape[:2]
    assert w > h, (w, h)
    assert _near(_at(px, 0.25, 0.5), BLUE), _at(px, 0.25, 0.5)
    assert _near(_at(px, 0.75, 0.5), RED), _at(px, 0.75, 0.5)
    for fx in (0.05, 0.5, 0.95):
        for fy in (0.05, 0.5, 0.95):
            c = _at(px, fx, fy)
            assert not _near(c, GREEN) and not _near(c, YELLOW), (fx, fy, c)


def check_exif(path: Path) -> None:
    """Date, camera and GPS are still in the copy (read by ExifTool, as any other app would)."""
    tags = exiftool.read_tags([path])[0]
    assert tags.get("ExifIFD:DateTimeOriginal") == TAKEN, tags
    assert tags.get("IFD0:Make") == "Canon" and tags.get("IFD0:Model") == "EOS 80D"
    assert tags.get("GPS:GPSLatitudeRef") == "N" and abs(float(tags["GPS:GPSLatitude"]) - 43.7667) < 0.01
    assert int(tags.get("IFD0:Orientation", 1)) == 1
