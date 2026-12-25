"""A file date that only says "taken before" is never the photo's date (Spec 3, No date at all, and dates before
1900): undated scans, and a scan whose only date is the 1 January 1900 stand-in, go to 0000/00/00 and the group
"No date", never under the day they were copied. Real imports of made-up photos."""
from __future__ import annotations

import pytest

from core.archive import service as archive
from core.contracts.context import RequestContext
from core.filters import service as filters
from core.imports import service as imports
from core.review import service as review
from core.settings import service as settings
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed for a real import")
BIG = (2400, 1800)
ALL = {"version": 1, "root": {"type": "group", "negate": False, "items": []}, "include_in_review": True}


@pytest.fixture
def ctx():
    return RequestContext.new("test")


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    yield tmp_path / "lib"
    runtime.stop_engine()


def _years(ctx) -> dict[str, int]:
    return {g["label"]: g["count"] for g in filters.list_photo_groups(ctx, ALL, ["year"])["groups"]["items"]}


@pytest.mark.parametrize("review_first", [False, True])
def test_undated_scans_are_filed_undated_not_under_the_day_they_were_copied(lib, ctx, review_first):
    card = lib / "scans"
    copied = "2026-03-02 09:00:00"
    make_photo(card / "scan_a.jpg", taken=None, camera=None, size=BIG, file_time=copied)
    make_photo(card / "scan_b.jpg", taken="1900-01-01 00:00:00", camera=None, size=BIG, file_time=copied)
    make_photo(card / "scan_c.jpg", taken=None, camera=None, size=BIG, file_time=copied)
    settings.set_feature(ctx, "review_before_archive", True)
    rid = imports.add_import_source(ctx, str(card), name="Scans", kind="card")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "review_first": review_first}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    real_import.wait_for_background_jobs()
    ids = [r[0] for r in runtime.db().query("SELECT photo_id FROM ImportStaging ORDER BY id")]
    if review_first:
        session = runtime.db().query_one("SELECT session_id FROM ImportStaging")[0]
        waiting = archive.list_waiting_photos(ctx, session)["items"]
        assert {w["date_folder"] for w in waiting} == {"0000/00/00"} and {w["reason"] for w in waiting} == {"no date"}
        assert runtime.jobs().wait(archive.approve_waiting_photos(ctx, ids), timeout=120) == "succeeded"
        real_import.wait_for_background_jobs()
    for pid in ids:
        u = runtime.db().query_one("SELECT relative_path, create_datetime, create_year, date_level, date_source FROM "
                                   "UniquePhotos WHERE photo_id = ? AND relative_path IS NOT NULL", (pid,))
        assert u["relative_path"].startswith("0000/00/00/")
        assert (u["create_datetime"], u["create_year"], u["date_level"], u["date_source"]) == (None, "0000", 5, None)
        detail = filters.get_photo(ctx, pid)["summary"]
        assert detail["taken"] is None and detail["review_status"] == "Pending"
        s = review.get_date_review(ctx, pid)["evidence"]["suggested"]
        assert s["is_limit"] is True and s["value"].startswith("2026-03-02")       # kept: "taken before"
    assert _years(ctx) == {"No date": 3}
    assert review.get_review_counts(ctx)["no_idea"] == 3
    review.set_date_unknown(ctx, [ids[0]], "before_1950")
    review.set_date_unknown(ctx, [ids[1]], "before_1900")
    review.set_date_unknown(ctx, [ids[2]], "no_idea")
    assert _years(ctx) == {"Before 1900 · date unknown": 1, "Old photos · date unknown (before 1950)": 1,
                           "Date unknown": 1}


def test_a_file_date_of_its_own_is_still_the_suggested_date(lib, ctx):
    """The rule's other half, as Spec 3 writes it: a file date few in its folder share stands on its own."""
    card = lib / "mixed"
    for i in range(1, 7):
        make_photo(card / f"m{i}.jpg", taken=f"2018-05-0{i} 10:00:00", file_time=f"2018-05-0{i} 10:00:00")
    make_photo(card / "old.jpg", taken=None, camera=None, size=BIG, file_time="1998-03-02 09:00:00")
    pid = real_import.run(ctx, card)["old.jpg"]
    u = runtime.db().query_one("SELECT relative_path, date_level FROM UniquePhotos WHERE photo_id = ? AND "
                               "relative_path IS NOT NULL", (pid,))
    assert u["relative_path"].startswith("1998/03/02/") and u["date_level"] == 3


def test_a_file_date_near_the_import_day_is_no_date(lib, ctx):
    """CC-098 (owner, 24 Dec 2026): a file date within two days of the import day is the copy, so No date."""
    from datetime import datetime, timedelta
    card = lib / "fresh"
    for i in range(1, 7):
        make_photo(card / f"m{i}.jpg", taken=f"2018-05-0{i} 10:00:00", file_time=f"2018-05-0{i} 10:00:00")
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d 09:00:00")
    make_photo(card / "copied.jpg", taken=None, camera=None, size=BIG, file_time=yesterday)
    pid = real_import.run(ctx, card)["copied.jpg"]
    u = runtime.db().query_one("SELECT relative_path FROM UniquePhotos WHERE photo_id = ? AND "
                               "relative_path IS NOT NULL", (pid,))
    assert u["relative_path"].startswith("0000/00/00/")              # No date, not filed under yesterday
    assert "no_date" in {r[0] for r in runtime.db().query("SELECT issue FROM PhotoIssues WHERE photo_id = ?", (pid,))}


def test_a_file_date_of_the_import_day_is_still_no_date_when_checked_again_300_days_later(lib, ctx):
    """CC-098: the import day is the photo's own first import, never the day of a later re-check."""
    from datetime import date, datetime, timedelta
    from core.dates import _weights
    from core.dates._data import Loader
    card = lib / "fresh"
    for i in range(1, 7):
        make_photo(card / f"m{i}.jpg", taken=f"2018-05-0{i} 10:00:00", file_time=f"2018-05-0{i} 10:00:00")
    make_photo(card / "copied.jpg", taken=None, camera=None, size=BIG, file_time=datetime.now().strftime("%Y-%m-%d 09:00:00"))
    pid = real_import.run(ctx, card)["copied.jpg"]
    first = runtime.db().query_one("SELECT MIN(i.start_timestamp) FROM ImportStaging s JOIN ImportSession i "
                                   "ON i.session_id = s.session_id WHERE s.photo_id = ?", (pid,))[0][:10]
    for when in (None, date.fromisoformat(first) + timedelta(days=300)):  # at import, and the re-check later
        loader = Loader(runtime.db(), _weights.current(), today=when)
        result = loader.score(pid, loader.photo_rows([pid])[pid]).result
        assert "no_date" in result.issues, (when, result.suggested)                  # No date
        assert result.suggested is None or result.suggested.get("is_limit"), when   # the day only as "taken before"
        assert [c.role for c in result.rows if c.family == "os"] == ["limit"], when   # kept only as "taken before"
