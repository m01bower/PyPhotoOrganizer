from __future__ import annotations

import pytest

from core.shared import exiftool
from tests.photo_factory import make_photo, make_sidecar

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")


def test_photo_has_its_metadata(tmp_path):
    p = make_photo(tmp_path / "IMG_0001.jpg", taken="2019-06-14 10:00:00", gps=(43.3, -11.5), tags=["Trips|Italy"],
                   rating=4)
    [t] = exiftool.read_tags([p])
    assert t["ExifIFD:DateTimeOriginal"] == "2019:06:14 10:00:00" and t["IFD0:Model"] == "EOS 80D"
    assert t["GPS:GPSLongitudeRef"] == "W" and t["XMP-lr:HierarchicalSubject"] == "Trips|Italy"


def test_same_seed_is_a_copy(tmp_path):
    a = make_photo(tmp_path / "a.jpg", seed="x", taken=None, camera=None)
    b = make_photo(tmp_path / "b.jpg", seed="x", taken=None, camera=None)
    assert a.read_bytes() == b.read_bytes()


def test_sidecars(tmp_path):
    p = make_photo(tmp_path / "IMG_2.jpg")
    assert make_sidecar(p, "takeout", favorited=True).name == "IMG_2.jpg.json"
    assert make_sidecar(p, "picasa", star=True).read_text().startswith("[IMG_2.jpg]")
    side = make_sidecar(p, "xmp", **{"XMP-dc:Title": "Siena"})
    assert exiftool.read_tags([side])[0]["XMP-dc:Title"] == "Siena"
