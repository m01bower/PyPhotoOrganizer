"""1 January 1999 to 2012 (user's rule, 2026-12-18): an unknown date unless the camera left other details.

Photos are generated and their EXIF written with ExifTool, then read back the way an import reads
them (-G1 -n), so the rule is tested on real tag groups, never on hand-made dictionaries.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from core.dates._evidence import Copy, FolderInfo, extract, folder_date, has_camera_details
from core.dates._score import score
from core.dates._weights import defaults
from core.shared import exiftool
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is not installed")

TODAY = date(2026, 12, 18)
W = defaults()
UNKNOWN_WORDS = "with nothing else from the camera: treated as an unknown date"


def scored(path: Path, folder: str = "/src/Photos"):
    raw = exiftool.read_tags([path])[0]
    tags = {tuple(k.split(":", 1)): str(v) for k, v in raw.items() if ":" in k}
    cp = Copy(1, f"{folder}/{path.name}", path.name, "photo", None, None, tags, [])  # type: ignore[arg-type]
    info = FolderInfo(folder, folder_date(folder, TODAY))
    return score(extract(cp, info, W["digital_era_year"], TODAY), W, (info.matching, info.dated)), tags


def photo(tmp_path: Path, name: str = "DSC_0001.jpg", **kw) -> Path:
    return make_photo(tmp_path / name, **{"camera": None, **kw})


def test_1999_with_nothing_else_is_an_unknown_date(tmp_path):
    r, tags = scored(photo(tmp_path, taken="1999-01-01 00:00:00"))
    assert not has_camera_details(tags)
    assert r.suggested is None and "no_date" in r.issues and "unset_clock" in r.issues
    kept = [c for c in r.rows if c.value.startswith("1999-01-01")]
    assert kept and all(c.role == "ignored" for c in kept)          # kept as evidence, never the taken date
    assert kept[0].note == f"1 January 1999 {UNKNOWN_WORDS}"
    assert r.issues["unset_clock"] == f"1 January 1999 {UNKNOWN_WORDS}"


def test_lone_1999_date_is_unknown_too(tmp_path):
    r, _ = scored(photo(tmp_path, taken=None, extra={"EXIF:DateTimeOriginal": "1999:01:01 00:00:00"}))
    assert r.suggested is None and "no_date" in r.issues


def test_1999_with_make_and_model_is_kept(tmp_path):
    r, tags = scored(photo(tmp_path, taken="1999-01-01 00:00:00", camera=("Canon", "PowerShot S10")))
    assert has_camera_details(tags)
    assert r.suggested is not None and r.suggested["value"].startswith("1999-01-01")
    assert "unset_clock" not in r.issues and "no_date" not in r.issues


@pytest.mark.parametrize("extra", [{"EXIF:Software": "Picasa 3"}, {"EXIF:ExposureTime": 0.01},
                                   {"EXIF:FNumber": 2.8}, {"EXIF:ISO": 200}, {"EXIF:FocalLength": 35},
                                   {"EXIF:LensModel": "EF 50mm f/1.8"},
                                   {"EXIF:GPSLatitude": 41.5, "EXIF:GPSLatitudeRef": "N"}])
def test_any_real_camera_detail_keeps_it(tmp_path, extra):
    r, _ = scored(photo(tmp_path, taken="2003-01-01 00:00:00", extra=extra))
    assert r.suggested is not None and r.suggested["value"].startswith("2003-01-01")


def test_2005_with_only_orientation_and_resolution_is_unknown(tmp_path):
    r, tags = scored(photo(tmp_path, taken="2005-01-01 00:00:00",
                           extra={"EXIF:Orientation": 6, "EXIF:XResolution": 300, "EXIF:YResolution": 300,
                                  "EXIF:ColorSpace": 1}))
    assert ("IFD0", "Orientation") in tags and not has_camera_details(tags)
    assert r.suggested is None and "no_date" in r.issues


def test_first_hour_is_suspect_and_later_is_not(tmp_path):
    r, _ = scored(photo(tmp_path, "a.jpg", taken="2008-01-01 00:42:10"))
    assert r.suggested is None
    r, _ = scored(photo(tmp_path, "b.jpg", taken="2008-01-01 13:42:10"))
    assert r.suggested is not None and r.suggested["value"].startswith("2008")


def test_2013_is_a_normal_date(tmp_path):
    r, _ = scored(photo(tmp_path, taken="2013-01-01 00:00:00"))
    assert r.suggested is not None and r.suggested["value"].startswith("2013-01-01")
    assert "unset_clock" not in r.issues and "no_date" not in r.issues


def test_a_file_name_date_wins(tmp_path):
    r, _ = scored(photo(tmp_path, "IMG_20040714_101500.jpg", taken="1999-01-01 00:00:00"))
    assert r.suggested is not None and r.suggested["value"] == "2004-07-14T10:15:00"
    assert r.suggested["source"] == "filename" and r.conflicts == 0


def test_a_folder_date_wins(tmp_path):
    r, _ = scored(photo(tmp_path, taken="1999-01-01 00:00:00"), folder="/src/2006 Lake")
    assert r.suggested is not None and r.suggested["value"] == "2006"


def test_2_january_1999_is_unaffected(tmp_path):
    r, _ = scored(photo(tmp_path, taken="1999-01-02 00:00:00"))
    assert r.suggested is not None and r.suggested["value"].startswith("1999-01-02")
    assert "unset_clock" not in r.issues


def test_a_year_alone_is_not_a_1_january_date(tmp_path):
    r, _ = scored(photo(tmp_path, taken=None, extra={"XMP-photoshop:DateCreated": "2005"}))
    assert r.suggested is not None and r.suggested["value"] == "2005"
