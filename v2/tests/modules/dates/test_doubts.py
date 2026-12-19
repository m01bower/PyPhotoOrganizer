"""Doubts about the date lower its score (CC-081, the operator's rules of 2026-12-19).

- The dates inside the file disagreeing: the more and stronger, the lower; ten years or more apart is
  Problems (a conflict). A modern scan or software date never wins over older typed dates in the file.
- The notes file (sidecar) disagreeing with the photo about the date: never Quick review; a year or more
  apart is Problems. Its title, caption or tags never touch the date.
- A file name's written-out date and time is local time, never UTC.
- 1 January 1900 just after midnight that no person gave is a stand-in ("Date/time never set").

Photos are generated and their tags written with ExifTool, then read back the way an import reads them.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from core.dates._evidence import Copy, FolderInfo, extract, filename_dates, folder_date
from core.dates._score import score
from core.dates._weights import defaults
from core.shared import exiftool
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is not installed")

TODAY = date(2026, 12, 19)
W = defaults()


def scored(tmp_path: Path, name: str = "scan_0001.jpg", *, taken: str | None = None, extra: dict | None = None,
           notes: list[tuple[str, str, str]] | None = None, camera: tuple[str, str] | None = None,
           folder: str = "/src/Box of prints"):
    path = make_photo(tmp_path / name, taken=taken, camera=camera, extra=dict(extra or {}))
    raw = exiftool.read_tags([path])[0]
    read = {tuple(k.split(":", 1)): str(v) for k, v in raw.items() if ":" in k}
    cp = Copy(1, f"{folder}/{path.name}", path.name, "photo", None, None, read, notes or [])  # type: ignore[arg-type]
    info = FolderInfo(folder, folder_date(folder, TODAY))
    return score(extract(cp, info, W["digital_era_year"], TODAY), W, (info.matching, info.dated))


# -- dates inside the file --------------------------------------------------------


def test_a_modern_scan_date_never_wins_over_older_typed_dates(tmp_path):
    """Photo 1155's shape: IPTC and XMP say 1973 (typed), XMP CreateDate and EXIF Digitized are the 2006 scan."""
    r = scored(tmp_path, extra={"IPTC:DateCreated": "1973:01:10", "XMP-photoshop:DateCreated": "1973:01:10",
                                "XMP-xmp:CreateDate": "2006:08:04 17:37:24",
                                "EXIF:CreateDate": "2006:08:04 17:37:24"})
    assert r.suggested is not None and r.suggested["value"].startswith("1973")
    modern = [c for c in r.rows if c.value.startswith("2006")]
    assert modern and all(c.role == "limit" for c in modern)       # the copy date: "taken before"


def test_typed_dates_in_the_file_months_apart_are_never_quick_review(tmp_path):
    r = scored(tmp_path, extra={"IPTC:DateCreated": "1973:01:10", "XMP-photoshop:DateCreated": "1973:07:15"})
    assert r.level >= 3
    assert "dates_disagree" in r.issues and "apart" in r.issues["dates_disagree"]


def test_the_same_dates_agreeing_wait_at_quick_review(tmp_path):
    r = scored(tmp_path, extra={"IPTC:DateCreated": "1973:01:10", "XMP-photoshop:DateCreated": "1973:01:10"})
    assert r.level <= 2 and "dates_disagree" not in r.issues


def test_dates_in_the_file_decades_apart_are_problems(tmp_path):
    """A camera date before the digital era (set aside, but still what the file says) and a modern XMP date."""
    r = scored(tmp_path, taken="1975-05-01 10:00:00", camera=("Canon", "AE-1"),
               extra={"XMP-xmp:CreateDate": "2010:03:02 09:00:00"})
    assert r.level == 4 and r.conflicts >= 1
    assert "years apart" in r.issues["dates_disagree"]


def test_more_and_stronger_disagreement_scores_lower(tmp_path):
    one = scored(tmp_path, "a.jpg", extra={"IPTC:DateCreated": "1973:01:10", "XMP-photoshop:DateCreated": "1973:01:10",
                                           "XMP-exif:DateTimeOriginal": "1973:05:20 00:00:00"})
    two = scored(tmp_path, "b.jpg", extra={"IPTC:DateCreated": "1973:01:10", "XMP-photoshop:DateCreated": "1973:09:10",
                                           "XMP-exif:DateTimeOriginal": "1973:05:20 00:00:00"})
    assert two.score <= one.score
    assert one.level >= 3 and two.level >= 3


def test_a_modern_camera_photo_is_unchanged(tmp_path):
    r = scored(tmp_path, "IMG_0001.jpg", taken="2019-06-14 10:00:00", camera=("Canon", "EOS 80D"))
    assert r.level == 1 and not r.issues


def test_a_later_file_date_is_never_a_disagreement(tmp_path):
    path = make_photo(tmp_path / "IMG_0002.jpg", taken="2019-06-14 10:00:00")
    raw = exiftool.read_tags([path])[0]
    read = {tuple(k.split(":", 1)): str(v) for k, v in raw.items() if ":" in k}
    cp = Copy(1, f"/src/x/{path.name}", path.name, "photo", "2024-01-01T10:00:00Z", "2024-01-01T10:00:00Z", read, [])
    r = score(extract(cp, FolderInfo("/src/x", None), W["digital_era_year"], TODAY), W, (0, 0))
    assert r.level == 1 and "dates_disagree" not in r.issues


# -- the notes file ---------------------------------------------------------------


def _xmp(**dates: str) -> list[tuple[str, str, str]]:
    return [("XMP-exif" if n == "DateTimeOriginal" else "XMP-xmp", n, v) for n, v in dates.items()]


def test_a_notes_file_a_day_off_is_not_quick_review(tmp_path):
    r = scored(tmp_path, "IMG_0003.jpg", taken="2007-09-20 08:08:17", camera=("Canon", "EOS 80D"),
               notes=_xmp(DateTimeOriginal="2007:09:21 14:14:30"))
    assert r.level >= 3
    assert "notes file says 2007-09-21" in r.issues["dates_disagree"]


def test_a_notes_file_years_off_is_problems(tmp_path):
    r = scored(tmp_path, extra={"IPTC:DateCreated": "1961:09:25", "XMP-photoshop:DateCreated": "1961:09:25"},
               notes=_xmp(DateTimeOriginal="1968:09:24 07:14:08"))
    assert r.level == 4 and r.conflicts >= 1


def test_a_notes_file_that_agrees_or_only_differs_in_the_time_is_no_doubt(tmp_path):
    same = scored(tmp_path, "c.jpg", taken="2007-09-19 09:41:44", camera=("Canon", "EOS 80D"),
                  notes=_xmp(DateTimeOriginal="2007:09:19 09:40:09"))
    assert "dates_disagree" not in same.issues and same.level <= 2


def test_a_notes_file_copy_date_beside_its_own_older_date_is_no_doubt(tmp_path):
    """The notes file says 1963 (typed) and 2003 (the scan): the 2003 is a copy date, not a disagreement."""
    r = scored(tmp_path, extra={"IPTC:DateCreated": "1963:07:21", "XMP-photoshop:DateCreated": "1963:07:21"},
               notes=[("XMP-photoshop", "DateCreated", "1963:07:21"), ("XMP-exif", "DateTimeOriginal",
                                                                         "2003:10:10 11:42:47")])
    assert r.level <= 2 and "dates_disagree" not in r.issues


def test_a_notes_files_title_or_caption_never_touches_the_date(tmp_path):
    r = scored(tmp_path, "IMG_0004.jpg", taken="2019-06-14 10:00:00", camera=("Canon", "EOS 80D"),
               notes=[("XMP-dc", "Title", "Another title"), ("XMP-dc", "Description", "Another caption")])
    assert r.level == 1 and not r.issues


# -- file names are local time ----------------------------------------------------


@pytest.mark.parametrize("name, value", [
    ("2020-11-14-094717.jpg", "2020-11-14T09:47:17"),
    ("IMG_20201114_094717.jpg", "2020-11-14T09:47:17"),
    ("20201114_094717.jpg", "2020-11-14T09:47:17"),
    ("20201114094717.jpg", "2020-11-14T09:47:17"),
    ("2020-11-14 09.47.17.jpg", "2020-11-14T09:47:17"),
])
def test_a_date_and_time_in_the_file_name_is_local_time(name, value):
    [c] = filename_dates(name, TODAY)
    assert c.value == value and c.precision == "time"
    assert c.utc_offset is None and "UTC" not in c.label
    assert c.start.date() == date(2020, 11, 14)                    # the local day, never shifted


def test_a_file_name_with_an_impossible_time_keeps_the_day():
    [c] = filename_dates("2020-11-14-256199.jpg", TODAY)
    assert (c.value, c.precision) == ("2020-11-14", "day")


# -- 1 January 1900 ----------------------------------------------------------------


def test_1_january_1900_just_after_midnight_in_a_name_is_a_stand_in():
    [c] = filename_dates("1900-01-01-000000.jpg", TODAY)
    assert c.role == "ignored" and "unset_clock" in c.flags


def test_1_january_1900_in_the_file_with_nothing_else_is_a_stand_in(tmp_path):
    r = scored(tmp_path, extra={"XMP-photoshop:DateCreated": "1900:01:01 00:00:30"})
    assert r.suggested is None and "unset_clock" in r.issues and r.level == 5


def test_other_1900_dates_are_ordinary():
    [c] = filename_dates("1900-03-05.jpg", TODAY)
    assert c.role == "candidate"
