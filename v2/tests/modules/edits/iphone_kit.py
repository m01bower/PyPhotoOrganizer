"""Made-up iPhone edits for tests (CC-058): Apple's edit record (.AAE, Adjustments.plist), Mylio's .myb
bundle and the iPhone's edited copy, built here with plistlib, zlib and PIL. Never a real photo."""
from __future__ import annotations

import io
import json
import plistlib
import zipfile
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter


def textured(size: tuple[int, int] = (1200, 900), seed: int = 1) -> Image.Image:
    """A picture with detail everywhere and no symmetry, so a part of it is found in one place only."""
    rng = np.random.default_rng(seed)
    w, h = size
    small = rng.integers(0, 256, (h // 24 + 1, w // 24 + 1, 3), dtype=np.uint8)
    img = Image.fromarray(small).resize((w, h), Image.Resampling.BICUBIC)
    noise = Image.fromarray(rng.integers(0, 256, (h, w, 3), dtype=np.uint8)).filter(ImageFilter.GaussianBlur(2))
    return Image.blend(img, noise, 0.35)


def save_jpeg(img: Image.Image, path: Path, taken: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[36867] = taken
    img.save(path, "JPEG", quality=95, exif=exif.tobytes())
    return path


def record(*, crop: tuple[int, int, int, int] | None = None, angle: float = 0.0, orientation: int = 1,
           master: tuple[int, int] = (1200, 900), looks: tuple[str, ...] = (), effect: str | None = None,
           packing: str = "deflate", stamp: str = "2023-05-01T10:00:00") -> bytes:
    """Apple's edit record. crop: (x, y, width, height) in the stored pixels, y from the bottom; angle:
    straighten in radians; orientation: the EXIF flag the edit is shown with; master: its size as shown."""
    adjustments: list[dict[str, Any]] = []
    if crop is not None or angle:
        x, y, w, h = crop or (0, 0, master[0], master[1])
        adjustments.append({"identifier": "Crop", "enabled": True, "formatVersion": 1,
                            "formatIdentifier": "com.apple.photo",
                            "settings": {"xOrigin": x, "yOrigin": y, "width": w, "height": h,
                                         "straightenAngle": angle, "pitch": 0, "yaw": 0, "auto": False,
                                         "constraintWidth": 0, "constraintHeight": 0}})
    for name in looks:
        adjustments.append({"identifier": name, "enabled": True, "settings": {"auto": False}})
    if effect:
        adjustments.append({"identifier": "Effect", "enabled": True,
                            "settings": {"effectName": effect, "effectIntensity": 1, "effectVersion": 1}})
    payload = json.dumps({"adjustments": adjustments, "formatVersion": 1, "versionInfo": {},
                          "metadata": {"masterWidth": master[0], "masterHeight": master[1],
                                       "orientation": orientation}}).encode()
    if packing == "deflate":
        z = zlib.compressobj(9, zlib.DEFLATED, -15)
        data = z.compress(payload) + z.flush()
    elif packing == "zlib":
        data = zlib.compress(payload)
    else:
        data = payload
    return plistlib.dumps({"adjustmentBaseVersion": 0, "adjustmentData": data,
                           "adjustmentEditorBundleID": "com.apple.mobileslideshow",
                           "adjustmentFormatIdentifier": "com.apple.photo", "adjustmentFormatVersion": "1.5",
                           "adjustmentTimestamp": datetime.fromisoformat(stamp)})


def jpeg_bytes(img: Image.Image, taken: str | None = None) -> bytes:
    buf = io.BytesIO()
    exif = Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[36867] = taken
    img.save(buf, "JPEG", quality=92, exif=exif.tobytes())
    return buf.getvalue()


def myb(path: Path, photo: Path, *, plist: bytes | None, render: Image.Image | None = None,
        render_taken: str | None = None, video: bytes = b"") -> Path:
    """Mylio's bundle beside a photo: the photo again, the iPhone's edited copy, a Live Photo's video and
    Apple's Adjustments.plist."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        z.writestr(photo.name, photo.read_bytes())
        if render is not None:
            z.writestr("FullSizeRender.jpeg", jpeg_bytes(render, render_taken))
        if video:
            z.writestr(photo.stem + ".mov", video)
        if plist is not None:
            z.writestr("Adjustments.plist", plist)
    return path
