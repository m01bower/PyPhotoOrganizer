"""Make small real photo files for tests, with the metadata a test needs.

make_photo(path, taken="2019-06-14 10:00:00", camera=("Canon", "EOS 80D"), ...)
writes a JPEG (or PNG/HEIC by extension) with real pixels and real EXIF/XMP, so
ExifTool, Pillow and hashing see exactly what they would see on a camera card.
Never use the operator's own photos in tests.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from core.shared import exiftool


def _pixels(size: tuple[int, int], seed: str, colour: tuple[int, int, int] | None) -> Image.Image:
    h = hashlib.sha256(seed.encode()).digest()
    base = colour or (h[0], h[1], h[2])
    img = Image.new("RGB", size, base)
    d = ImageDraw.Draw(img)
    w, ht = size
    for i in range(6):        # a few shapes so content and perceptual hashes differ between seeds
        x, y = h[3 + i] * w // 256, h[9 + i] * ht // 256
        d.ellipse((x, y, x + w // 4, y + ht // 4), fill=(h[15 + i], h[21 + i], h[(27 + i) % 32]))
    return img


def make_photo(path: Path, *, taken: str | None = "2019-06-14 10:00:00", camera: tuple[str, str] | None = ("Canon", "EOS 80D"),
               size: tuple[int, int] = (1200, 900), gps: tuple[float, float] | None = None, seed: str | None = None,
               colour: tuple[int, int, int] | None = None, tags: list[str] | None = None, rating: int | None = None,
               title: str | None = None, offset: str | None = None, extra: dict[str, Any] | None = None,
               file_time: str | None = None) -> Path:
    """Write a photo. taken: 'YYYY-MM-DD HH:MM:SS' into EXIF DateTimeOriginal (None: no date).
    seed: same seed and size give identical pixels (a copy); default is the file name.
    file_time: set the file's modified date ('YYYY-MM-DD HH:MM:SS')."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = _pixels(size, seed or path.name, colour)
    fmt = {".png": "PNG", ".heic": "HEIF", ".heif": "HEIF", ".tif": "TIFF", ".tiff": "TIFF"}.get(path.suffix.lower(), "JPEG")
    if fmt == "HEIF":
        import pillow_heif
        pillow_heif.register_heif_opener()
    img.save(path, fmt, **({"quality": 90} if fmt == "JPEG" else {}))
    tags_out: dict[str, Any] = {}
    if taken:
        exif = taken.replace("-", ":", 2)
        tags_out.update({"EXIF:DateTimeOriginal": exif, "EXIF:CreateDate": exif})
        if offset:
            tags_out["EXIF:OffsetTimeOriginal"] = offset
    if camera:
        tags_out.update({"EXIF:Make": camera[0], "EXIF:Model": camera[1]})
    if gps:
        lat, lon = gps
        tags_out.update({"EXIF:GPSLatitude": abs(lat), "EXIF:GPSLatitudeRef": "N" if lat >= 0 else "S",
                         "EXIF:GPSLongitude": abs(lon), "EXIF:GPSLongitudeRef": "E" if lon >= 0 else "W"})
    if tags:
        tags_out["XMP-dc:Subject"] = [t.split("|")[-1] for t in tags]
        tags_out["XMP-lr:HierarchicalSubject"] = tags
    if rating is not None:
        tags_out["XMP-xmp:Rating"] = rating
    if title:
        tags_out["XMP-dc:Title"] = title
    tags_out.update(extra or {})
    if tags_out and fmt in ("JPEG", "TIFF", "HEIF", "PNG"):
        exiftool.write_tags(path, tags_out, keep_modified_time=False)
    if file_time:
        import os
        import time
        t = time.mktime(time.strptime(file_time, "%Y-%m-%d %H:%M:%S"))
        os.utime(path, (t, t))
    return path


def make_sidecar(photo: Path, kind: str = "xmp", **fields: Any) -> Path:
    """A sidecar next to a photo: kind 'xmp' (photo.xmp with fields as XMP tags),
    'takeout' (photo.jpg.json, Google Takeout shape) or 'picasa' (.picasa.ini in the folder)."""
    if kind == "xmp":
        side = photo.with_suffix(".xmp")
        exiftool_tags = {f"XMP-{k}" if ":" not in k else k: v for k, v in fields.items()}
        side.write_text('<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
                        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                        '</rdf:RDF></x:xmpmeta>\n<?xpacket end="w"?>\n', encoding="utf-8")
        if exiftool_tags:
            exiftool.write_tags(side, exiftool_tags, keep_modified_time=False)
        return side
    if kind == "takeout":
        import json
        side = photo.with_name(photo.name + ".json")
        body = {"title": photo.name, "photoTakenTime": {"timestamp": str(fields.get("timestamp", 1560506400))}}
        if "description" in fields:
            body["description"] = fields["description"]
        if "lat" in fields:
            body["geoData"] = {"latitude": fields["lat"], "longitude": fields["lon"], "altitude": 0.0}
        if fields.get("favorited"):
            body["favorited"] = True
        side.write_text(json.dumps(body), encoding="utf-8")
        return side
    if kind == "picasa":
        side = photo.parent / ".picasa.ini"
        lines = [f"[{photo.name}]"]
        if fields.get("star"):
            lines.append("star=yes")
        if "keywords" in fields:
            lines.append("keywords=" + ",".join(fields["keywords"]))
        with side.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return side
    raise ValueError(kind)


def make_video(path: Path, *, seconds: float = 1.0) -> Path:
    """A tiny but valid MP4/MOV container (ftyp, moov with a movie header, mdat) with no frames:
    enough for scanning, hashing and ExifTool reads and writes; not playable. Real decoding
    tests make their own with ffmpeg if present."""
    import struct

    def box(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", 8 + len(payload)) + kind + payload

    duration = int(seconds * 1000)
    mvhd = box(b"mvhd", bytes(4) + struct.pack(">IIII", 0, 0, 1000, duration) + struct.pack(">IH", 0x00010000, 0x0100)
               + bytes(10) + struct.pack(">9I", 0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000) + bytes(24)
               + struct.pack(">I", 2))
    brand = b"qt  " if path.suffix.lower() == ".mov" else b"isom"
    seed = hashlib.sha256(path.name.encode()).digest()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(box(b"ftyp", brand + struct.pack(">I", 512) + brand + b"mp42") + box(b"moov", mvhd)
                     + box(b"mdat", seed * 2))
    return path
