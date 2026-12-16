from __future__ import annotations

import pytest
from PIL import Image

from core.contracts.errors import ServiceError
from core.shared import exiftool

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")


def test_write_then_read(tmp_path):
    path = tmp_path / "a photo ü.jpg"
    Image.new("RGB", (64, 48), "red").save(path)
    exiftool.write_tags(path, {"EXIF:DateTimeOriginal": "2019:06:14 10:00:00", "XMP-dc:Subject": ["Trips|Italy", "Family"],
                               "XMP-xmp:Rating": 4})
    [tags] = exiftool.read_tags([path])
    assert tags["ExifIFD:DateTimeOriginal"] == "2019:06:14 10:00:00"
    assert tags["XMP-dc:Subject"] == ["Trips|Italy", "Family"] and tags["XMP-xmp:Rating"] == 4
    exiftool.close()


def test_unreadable_and_failed_write(tmp_path):
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not an image")
    [tags] = exiftool.read_tags([bad])
    assert tags["File:MIMEType"] == "text/plain"   # read, and seen not to be a photo
    with pytest.raises(ServiceError):
        exiftool.write_tags(bad, {"XMP-xmp:Rating": 3})


def test_pyphoto_exiftool_override_comes_before_path(tmp_path, monkeypatch):
    fake = tmp_path / "my-exiftool"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setenv(exiftool.EXIFTOOL_ENV, str(fake))
    assert exiftool.executable() == str(fake)
    monkeypatch.setenv(exiftool.EXIFTOOL_ENV, str(tmp_path / "missing"))     # not there: PATH as before
    assert exiftool.executable() == exiftool.shutil.which("exiftool")
