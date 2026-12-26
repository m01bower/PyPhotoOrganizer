"""CC-101: month names in folder names, the time in screenshot names, and decades.

- 2009/May is May 2009; 2009/05-May/14 (the app's own "month with its name" layout) is 14 May 2009; Jun,
  June, JUNE, Sept, 05-May in any case; a number and a name that disagree (05-June) give no month;
- a two-digit year (05/06/07, 09/Jun/12) stays unsure: no date from the folder;
- Screenshot_2018-01-20-10-15-30 and the Mac's "Screenshot 2018-01-20 at 10.15.30" (with AM/PM too) keep the time;
- a decade (1890s, 1970's) is a ten-year range like "1990-1995 scans", so it is as unsure as a range."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from core.dates._evidence import filename_dates, folder_date

TODAY = date(2026, 12, 26)


@pytest.mark.parametrize("folder, value, precision", [
    ("C folder names/2009/May", "2009-05", "month"),
    ("C folder names/2009/05-May/14", "2009-05-14", "day"),
    ("x/2009/Jun", "2009-06", "month"),
    ("x/2009/june", "2009-06", "month"),
    ("x/2009/JUNE/3", "2009-06-03", "day"),
    ("x/2009/Sept.", "2009-09", "month"),
    ("x/2009/05-may", "2009-05", "month"),
    ("x/2015/03/14 Saturday", "2015-03-14", "day"),
    ("x/2015/March", "2015-03", "month"),
    ("x/1998/07", "1998-07", "month"),
    ("x/1987/08/00", "1987-08", "month"),
    ("x/1975/00", "1975", "year"),
    ("x/2009/05-June", "2009", "year"),              # the number and the name disagree: the year only
    ("x/2015/Mayflower", "2015", "year"),            # not a month's name
])
def test_month_names_in_folders(folder, value, precision):
    found = folder_date(folder, TODAY)
    assert found is not None and (found.value, found.precision) == (value, precision)


@pytest.mark.parametrize("folder", ["C folder names/05/06/07", "C folder names/09/Jun/12", "x/Jun", "x/0000/00-00/00"])
def test_two_digit_years_and_lone_months_stay_unsure(folder):
    assert folder_date(folder, TODAY) is None


@pytest.mark.parametrize("name, value", [
    ("Screenshot_2018-01-20-10-15-30.png", "2018-01-20T10:15:30"),
    ("Screenshot 2018-01-20 at 10.15.30.png", "2018-01-20T10:15:30"),
    ("Screen Shot 2018-01-20 at 10.15.30 PM.png", "2018-01-20T22:15:30"),
    ("Screen Shot 2018-01-20 at 12.05.30 AM.png", "2018-01-20T00:05:30"),
    ("Screenshot_20180120-101530.png", "2018-01-20T10:15:30"),
    ("2012-08-19 14.22.05.jpg", "2012-08-19T14:22:05"),
])
def test_screenshot_names_keep_the_time(name, value):
    [c] = filename_dates(name, TODAY)
    assert (c.value, c.precision) == (value, "time")


def test_a_date_only_name_stays_a_day():
    [c] = filename_dates("2018-01-20.jpg", TODAY)
    assert (c.value, c.precision) == ("2018-01-20", "day")


@pytest.mark.parametrize("folder, start, end", [
    ("C folder names/1890s family", 1890, 1900), ("x/1970's", 1970, 1980), ("x/The 1970S", 1970, 1980),
    ("x/2020s", 2020, 2027),                         # not past next year
])
def test_a_decade_is_a_range(folder, start, end):
    found = folder_date(folder, TODAY)
    assert found is not None and found.key == "folder_year_range" and found.value == str(start)
    assert (found.start, found.end) == (datetime(start, 1, 1), datetime(end, 1, 1))
    rng = folder_date("x/1990-1995 scans", TODAY)
    assert rng is not None and rng.key == found.key                          # the same mechanism as a range


def test_a_plain_year_is_still_a_year():
    found = folder_date("x/1985", TODAY)
    assert found is not None and (found.value, found.key) == ("1985", "folder_year")


def test_a_real_import_reads_them(tmp_path):
    from core.contracts.context import RequestContext
    from core.shared import exiftool, runtime
    from tests import real_import
    from tests.photo_factory import make_photo
    if not exiftool.available():
        pytest.skip("ExifTool is needed for a real import")
    ctx = RequestContext.new("test")
    real_import.start(tmp_path / "lib")
    try:
        card = tmp_path / "card"
        make_photo(card / "2009" / "May" / "C7.jpg", taken=None, camera=None, seed="c7")
        make_photo(card / "2009" / "05-May" / "14" / "C8.jpg", taken=None, camera=None, seed="c8")
        make_photo(card / "1890s family" / "C6.jpg", taken=None, camera=None, seed="c6")
        make_photo(card / "1990-1995 scans" / "C5.jpg", taken=None, camera=None, seed="c5")
        make_photo(card / "Screenshot_2018-01-20-10-15-30.png", taken=None, camera=None, seed="s1")
        from core.copies import service as copies
        copies.update_photo_filter_settings(ctx, {"min_file_size": 0})   # the made-up picture is plain, so small
        real_import.run(ctx, card)
        got = {r[0]: (r[1], r[2], r[3]) for r in runtime.db().query(
            "SELECT original_filename, suggested_date, date_precision, date_level FROM ImportStaging")}
        assert got["C7.jpg"][:2] == ("2009-05", "month")
        assert got["C8.jpg"][:2] == ("2009-05-14", "day")
        assert got["Screenshot_2018-01-20-10-15-30.png"][:2] == ("2018-01-20T10:15:30", "time")
        assert got["C6.jpg"][:2] == ("1890", "year") and got["C6.jpg"][2] == got["C5.jpg"][2] == 5   # unsure, as a range
    finally:
        runtime.stop_engine()
