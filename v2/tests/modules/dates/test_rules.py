"""C3 scoring rules on synthetic evidence (Spec 3, Step 5 test cases), no database."""
from __future__ import annotations

from datetime import date

from core.dates._evidence import Copy, FolderInfo, extract, filename_dates, folder_date
from core.dates._score import score
from core.dates._weights import defaults

TODAY = date(2026, 12, 16)
W = defaults()


def run(tags: dict[str, str] | None = None, filename: str = "DSC_0001.jpg", folder: str = "/src/Photos",
        os_time: str | None = None, sidecar: list[tuple[str, str, str]] | None = None, media: str = "photo",
        info: FolderInfo | None = None):
    cp = Copy(1, f"{folder}/{filename}", filename, media, os_time, os_time,
              {tuple(k.split(":", 1)): v for k, v in (tags or {}).items()}, sidecar or [])  # type: ignore[misc]
    info = info or FolderInfo(folder, folder_date(folder, TODAY))
    return score(extract(cp, info, W["digital_era_year"], TODAY), W, (info.matching, info.dated))


CAMERA = {"IFD0:Make": "Canon", "IFD0:Model": "EOS 80D"}


def exif(taken: str, digitized: str | None = "same", **extra: str) -> dict[str, str]:
    t = {**CAMERA, "ExifIFD:DateTimeOriginal": taken, **extra}
    if digitized:
        t["ExifIFD:CreateDate"] = taken if digitized == "same" else digitized
    return t


def test_complete_camera_exif_is_level_1():          # A3
    r = run(exif("2016:04:02 14:10:00"), os_time="2020-01-01T10:00:00Z")
    assert (r.score, r.level, r.precision) == (90, 1, "time")
    assert r.suggested == {"value": "2016-04-02T14:10:00", "precision": "time", "source": "camera"}


def test_gps_and_iptc_agreeing_reach_100():          # A1
    r = run(exif("2019:07:14 10:00:00", **{"IPTC:DateCreated": "2019:07:14", "GPS:GPSDateStamp": "2019:07:14",
                                          "GPS:GPSTimeStamp": "08:00:00"}))
    assert (r.score, r.level) == (100, 1)


def test_gps_next_day_in_utc_still_agrees():         # A8
    r = run(exif("2018:12:31 22:30:00", **{"GPS:GPSDateStamp": "2019:01:01", "GPS:GPSTimeStamp": "03:30:00"}))
    assert r.level == 1 and r.conflicts == 0


def test_gps_a_year_off_is_a_conflict():              # B2
    r = run(exif("2011:08:03 10:00:00", **{"GPS:GPSDateStamp": "2012:08:03", "GPS:GPSTimeStamp": "08:00:00"}))
    assert (r.score, r.level, r.conflicts) == (75, 4, 1)
    assert "dates_disagree" in r.issues


def test_date_after_the_file_existed():               # B3
    r = run(exif("2016:05:01 12:00:00"), os_time="2015-01-10T09:00:00Z")
    assert (r.score, r.level) == (70, 4)


def test_only_one_date_field_changed():               # E6
    r = run(exif("2013:03:04 10:00:00", digitized="2013:03:02 10:00:00"))
    assert (r.score, r.level) == (35, 4)


def test_midnight_exif():                              # E8
    r = run({"ExifIFD:DateTimeOriginal": "2010:06:12 00:00:00", "ExifIFD:CreateDate": "2010:06:12 00:00:00"})
    assert (r.score, r.level, r.precision) == (30, 3, "day") and "midnight" in r.issues


def test_lone_exif_date():                             # H2
    r = run({**CAMERA, "ExifIFD:DateTimeOriginal": "2012:07:04 14:22:00"})
    assert (r.score, r.level) == (50, 3) and "lone_date" in r.issues


def test_unset_clock_ignored_folder_year_wins():       # B1, with nothing else from the camera (CC-063)
    r = run({"ExifIFD:DateTimeOriginal": "2000:01:01 00:03:00", "ExifIFD:CreateDate": "2000:01:01 00:03:00"},
            folder="/src/2006")
    assert (r.score, r.level, r.precision, r.suggested["value"]) == (35, 3, "year", "2006")
    assert "unset_clock" in r.issues


def test_1_january_with_camera_details_is_kept():      # CC-063: the user's rule, 2026-12-18
    r = run(exif("2000:01:01 00:03:00"), folder="/src/2006")
    assert r.suggested["value"] == "2000-01-01T00:03:00" and "unset_clock" not in r.issues


def test_future_date_leaves_only_a_limit():            # G5
    r = run(exif("2031:03:01 10:00:00"), os_time="2016-03-02T08:00:00Z")
    assert r.suggested == {"value": "2016-03-02", "precision": "day", "source": "os", "is_limit": True}
    assert (r.score, r.level) == (10, 5) and "impossible_date" in r.issues


def test_whatsapp_name():                              # C9
    r = run(filename="IMG-20210305-WA0012.jpg")
    assert (r.score, r.level, r.suggested["value"]) == (50, 3, "2021-03-05")


def test_camera_style_name():                          # C10
    r = run(filename="Screenshot_20230415-123456.png")
    assert (r.score, r.suggested["value"]) == (50, "2023-04-15T12:34:56")


def test_year_month_folder_is_month_precision():       # C12
    r = run(folder="/src/2005/2005-07 Cape Cod")
    assert (r.score, r.level, r.precision, r.suggested["value"]) == (45, 3, "month", "2005-07")
    assert "partial_date" in r.issues


def test_folder_before_1900_needs_a_person():          # D2
    r = run(folder="/src/Family/1888 Wedding")
    assert r.suggested["value"] == "1888" and "before_1900" in r.issues and r.level != 1


def test_scanner_date_is_only_a_limit():               # D1, G8
    r = run({"IFD0:Make": "EPSON", "IFD0:Model": "Perfection V600", "ExifIFD:DateTimeOriginal": "2008:11:02 10:00:00",
             "ExifIFD:CreateDate": "2008:11:02 10:00:00"}, folder="/src/Scans/1975 Summer")
    assert r.suggested["value"] == "1975" and r.conflicts == 0
    assert any(c.role == "limit" and c.label.startswith("Scanner") for c in r.rows)


def test_typed_iptc_on_a_scan():                       # G7
    r = run({"IFD0:Make": "EPSON", "IFD0:Model": "Perfection V600", "ExifIFD:CreateDate": "2006:04:04 10:00:00",
             "IPTC:DateCreated": "1968:08:10"}, folder="/src/1968 Lake Winnipesaukee")
    assert r.suggested["value"] == "1968-08-10" and r.conflicts == 0 and r.level == 3


def test_app_renamed_file_is_ignored_when_exif_exists():   # H4
    r = run(exif("2016:08:08 12:00:00"), filename="2019-02-11_0001.jpg")
    assert (r.score, r.level) == (90, 1)


def test_camera_date_far_from_a_verified_folder_is_an_outlier():   # B7, G2
    info = FolderInfo("/src/2014-07 Cape Cod", folder_date("/src/2014-07 Cape Cod", TODAY), matching=24, dated=25)
    r = run(exif("2013:07:20 12:00:00"), folder="/src/2014-07 Cape Cod", info=info)
    assert r.level == 4 and "outlier" in r.issues


def test_no_date_at_all():                              # D4
    r = run()
    assert (r.score, r.level, r.suggested) == (0, 5, None) and "no_date" in r.issues


def test_holiday_folder_gives_a_day():
    fd = folder_date("/src/2008/Midsummer Stockholm", TODAY, {"midsummer": {2008: date(2008, 6, 20)}})
    assert (fd.value, fd.precision, fd.key) == ("2008-06-20", "day", "folder_day")


def test_name_patterns():
    assert filename_dates("PXL_20220318_101500123.jpg", TODAY)[0].value == "2022-03-18T10:15:00"
    assert filename_dates("DSC_0045.jpg", TODAY) == []
    assert folder_date("/a/2005/07/14", TODAY).value == "2005-07-14"
    assert folder_date("/a/1985-1989 Old house", TODAY).key == "folder_year_range"
    assert folder_date("/a/July 1987", TODAY).value == "1987-07"
