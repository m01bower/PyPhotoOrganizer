"""All file information (CC-072): every field of a real imported file, read live and read only; the stored
reading when its disk is away; sidecars as read at import. Synthetic files only."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.images import service as images
from core.shared import runtime
from tests import real_import
from tests.photo_factory import make_photo, make_sidecar, make_video

pytestmark = pytest.mark.skipif(not __import__("core.shared.exiftool", fromlist=["available"]).available(),
                                reason="needs ExifTool")


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def imported(tmp_path, ctx, monkeypatch):
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    card = tmp_path / "card"
    photo = make_photo(card / "IMG_0001.JPG", gps=(42.36, -71.06), title="Beach day",
                       extra={"IPTC:ObjectName": "Beach", "IPTC:Keywords": ["Sea", "Sand"]})
    make_sidecar(photo, "xmp", **{"XMP-dc:Description": "From the sidecar"})
    make_video(card / "MVI_0002.MOV")
    ids = real_import.run(ctx, card)
    yield ids
    runtime.stop_engine()


def _archive_file(pid: int) -> Path:
    from core.images._images import find_photo
    from core.shared import storage
    db = runtime.db()
    p = find_photo(db, pid)
    return storage.resolve(db, p.root_id, p.relative_path)


def _group(info, heading_start: str):  # type: ignore[no-untyped-def]
    found = [g for g in info["groups"] if g["heading"].startswith(heading_start)]
    assert found, [g["heading"] for g in info["groups"]]
    return {r["name"]: r["value"] for r in found[0]["rows"]}


def test_every_family_under_its_heading_read_only(imported, ctx):
    pid = imported["IMG_0001.JPG"]
    path = _archive_file(pid)
    before = (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_size, path.stat().st_mtime_ns)
    info = images.get_file_info(ctx, pid)
    assert info["from_file"] is True and info["note"] is None
    assert info["file_name"] == path.name
    headings = [g["heading"] for g in info["groups"]]
    assert headings.index("Camera (EXIF)") < headings.index("IPTC") < headings.index("XMP") < headings.index("GPS")
    assert _group(info, "Camera (EXIF)")["Make"] == "Canon"
    assert _group(info, "Camera (EXIF)")["DateTimeOriginal"] == "2019:06:14 10:00:00"
    assert _group(info, "IPTC")["ObjectName"] == "Beach"
    assert _group(info, "IPTC")["Keywords"] == "Sea, Sand"
    assert _group(info, "XMP")["Title"] == "Beach day"
    assert "42 deg" in _group(info, "GPS")["GPSLatitude"]                 # words, not bare numbers
    assert "GPSLatitude" not in _group(info, "Camera (EXIF)")
    assert "FileName" in _group(info, "File") and "Directory" not in _group(info, "File")
    # read only: the archive copy is unchanged, its modified time too
    assert (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_size, path.stat().st_mtime_ns) == before
    assert str(path.parent) not in json.dumps(info)


def test_sidecar_group_by_name_only(imported, ctx, tmp_path):
    info = images.get_file_info(ctx, imported["IMG_0001.JPG"])
    side = [g for g in info["groups"] if g["family"] == "Sidecar"]
    assert side and side[0]["heading"] == "Sidecar: IMG_0001.xmp (as read at import)"
    assert "From the sidecar" in {r["value"] for r in side[0]["rows"]}
    assert "/" not in side[0]["heading"] and "card" not in side[0]["heading"]     # its name, never its folder


def test_binary_data_is_never_dumped(imported, ctx, tmp_path):
    pid = imported["IMG_0001.JPG"]
    path = _archive_file(pid)
    from core.shared import exiftool
    thumb = make_photo(tmp_path / "thumb.jpg", size=(160, 120), taken=None, camera=None)
    out, _ = exiftool._process().run(["-overwrite_original", f"-ThumbnailImage<={thumb}", str(path)])
    assert "1 image files updated" in out
    info = images.get_file_info(ctx, pid)
    values = [r["value"] for g in info["groups"] for r in g["rows"] if r["name"].startswith("ThumbnailImage")]
    assert values and all(v.startswith("(binary data, ") and v.endswith(" bytes)") for v in values)


def test_a_video_has_its_quicktime_fields(imported, ctx):
    info = images.get_file_info(ctx, imported["MVI_0002.MOV"])
    assert info["from_file"] and "Video (QuickTime)" in [g["heading"] for g in info["groups"]]
    assert _group(info, "Video (QuickTime)")


def test_disk_not_connected_shows_what_was_read_at_import(imported, ctx):
    pid = imported["IMG_0001.JPG"]
    path = _archive_file(pid)
    os.rename(path, path.with_name("away.tmp"))
    try:
        info = images.get_file_info(ctx, pid)
    finally:
        os.rename(path.with_name("away.tmp"), path)
    assert info["from_file"] is False and "not connected" in (info["note"] or "")
    assert _group(info, "Camera (EXIF)")["Make"] == "Canon"
    assert _group(info, "XMP")["Title"] == "Beach day"
    assert [g for g in info["groups"] if g["family"] == "Sidecar"]


def test_unknown_photo(imported, ctx):
    with pytest.raises(ServiceError) as e:
        images.get_file_info(ctx, 999_999)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_raw_bytes_held_as_text_read_as_binary():
    from core.images._fileinfo import _value
    raw = "\x01\x02\x00\x00Horizontal SFR\x00\x03\x7f\x81\x05\x06\x07\x08\x09\x0b\x0c\x0e\x0f\x10\x11\x12"
    assert _value(raw).startswith("(binary data, ")
    assert _value("Kodak Digital Central Lab System") == "Kodak Digital Central Lab System"
    assert _value("Line one\nLine two\ttabbed") == "Line one\nLine two\ttabbed"
