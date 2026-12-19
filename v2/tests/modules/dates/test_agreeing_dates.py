"""The photo's own dates agree (CC-066, the operator's rule of 2026-12-18): "When you have many dates in the
EXIF that basically agree (YYYY, MM agree, DD is blank or 1), these are right ... three times, that is enough."

When two or more of the photo's own date fields from different places (EXIF, IPTC, XMP, a sidecar, the file
name) agree, the date is the suggestion and the photo waits at most at Quick review (Level 2), even before the
digital era, so the operator accepts them all at once. Exact agreement keeps the full date; agreement on the year
and month with the day blank or the 1st gives the month; a day is never made up. Fields that disagree, and the
1 January 1999 "unknown date" marker (CC-063), stay where they were.

Photos are generated and their tags written with ExifTool, then read back the way an import reads them.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from core.dates._evidence import Copy, FolderInfo, extract, folder_date
from core.dates._score import score
from core.dates._weights import defaults
from core.shared import exiftool
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is not installed")

TODAY = date(2026, 12, 18)
W = defaults()


def scored(tmp_path: Path, name: str = "scan_0001.jpg", *, taken: str | None = None, iptc: str | None = None,
           iptc_time: str | None = None, xmp: str | None = None, folder: str = "/src/Old Pictures",
           camera: tuple[str, str] | None = None, extra: dict | None = None):
    tags: dict = dict(extra or {})
    if iptc:
        tags["IPTC:DateCreated"] = iptc
    if iptc_time:
        tags["IPTC:TimeCreated"] = iptc_time
    if xmp:
        tags["XMP-photoshop:DateCreated"] = xmp.replace("-", ":").replace("T", " ")
    path = make_photo(tmp_path / name, taken=taken, camera=camera, extra=tags)
    raw = exiftool.read_tags([path])[0]
    read = {tuple(k.split(":", 1)): str(v) for k, v in raw.items() if ":" in k}
    cp = Copy(1, f"{folder}/{path.name}", path.name, "photo", None, None, read, [])  # type: ignore[arg-type]
    info = FolderInfo(folder, folder_date(folder, TODAY))
    return score(extract(cp, info, W["digital_era_year"], TODAY), W, (info.matching, info.dated))


def test_three_fields_agreeing_exactly_keep_the_full_date_even_before_1995(tmp_path):
    r = scored(tmp_path, "1977-07-20-104844.jpg", taken="1977-07-20 10:48:44", iptc="1977:07:20",
               iptc_time="10:48:44", xmp="1977-07-20T10:48:44", camera=("Nikon", "FE"))
    assert r.suggested is not None and r.suggested["value"] == "1977-07-20T10:48:44"
    assert r.precision == "time" and r.conflicts == 0
    assert r.level <= 2                                           # never Needs review
    assert r.base is not None and r.base.note.startswith("4 dates in the file and its name agree (EXIF, IPTC, XMP")
    # the "camera date before the digital era" doubt is answered by the agreement
    assert "impossible_date" not in r.issues and "dates_disagree" not in r.issues


def test_agreeing_on_the_month_with_the_day_blank_or_the_first_gives_the_month(tmp_path):
    r = scored(tmp_path, iptc="1957:07:01", xmp="1957-07", extra={"XMP-xmp:CreateDate": "1957:07:01 00:00:00"})
    assert r.suggested is not None and (r.suggested["value"], r.precision) == ("1957-07", "month")
    assert r.level == 2 and r.score >= W["level_2_min"]
    assert r.base.note.startswith("2 dates in the file agree")


def test_the_first_of_the_month_with_a_time_is_still_only_the_month(tmp_path):
    r = scored(tmp_path, "1957-01-01-1.jpg", iptc="1957:01:01", iptc_time="17:21:42", xmp="1957-01-01T17:21:42")
    # the file name gives only the day; the 1st is the operator's "day not known", so no day is made up
    assert r.suggested is not None and (r.suggested["value"], r.precision) == ("1957-01", "month")
    assert r.level == 2


def test_a_real_day_all_of_them_agree_on_is_kept(tmp_path):
    r = scored(tmp_path, "1963-05-18.jpg", iptc="1963:05:18", xmp="1963-05")
    assert r.suggested is not None and (r.suggested["value"], r.precision) == ("1963-05-18", "day")
    assert r.level == 2


def test_a_modern_date_beside_them_is_the_copy_date(tmp_path):
    r = scored(tmp_path, iptc="1960:03:12", xmp="1960-03-12", extra={"XMP-xmp:CreateDate": "2006:12:23 07:52:58"})
    assert r.suggested is not None and r.suggested["value"] == "1960-03-12" and r.level == 2
    modern = next(c for c in r.rows if c.value.startswith("2006"))
    assert modern.role == "limit" and modern.note == "a modern date on an older print: the copy date"


def test_fields_that_disagree_stay_in_needs_review(tmp_path):
    r = scored(tmp_path, iptc="1957:07:01", xmp="1962-03-10")
    assert r.level >= 3 and not (r.base and r.base.note and "agree (" in r.base.note)


def test_one_field_alone_is_not_an_agreement(tmp_path):
    r = scored(tmp_path, iptc="1957:07:14")
    assert r.level >= 3


def test_the_1_january_1999_marker_in_every_field_is_still_an_unknown_date(tmp_path):
    r = scored(tmp_path, taken="1999-01-01 00:00:00", iptc="1999:01:01", iptc_time="00:00:00",
               xmp="1999-01-01T00:00:00")
    assert r.level >= 3
    assert not (r.base and r.base.note and "agree (" in r.base.note)
    assert r.suggested is None or r.suggested["precision"] == "year"     # never a day or a month


def test_a_modern_camera_photo_scores_as_before(tmp_path):
    r = scored(tmp_path, "DSC_0001.jpg", taken="2019-06-14 10:00:00", camera=("Canon", "EOS 80D"),
               folder="/src/2019 Tuscany")
    assert r.level == 1 and r.suggested["value"] == "2019-06-14T10:00:00"


# -- the photos already waiting: scored again at engine start ------------------------------------


@pytest.fixture
def lib(tmp_path, sample_library_template, monkeypatch):
    """The sample library with every module real; date writes into files are captured, not run."""
    import core.filewriter.service as filewriter
    from core.shared import fakes, runtime
    from tests import sample_library
    fakes.reset()
    database = sample_library.install(sample_library_template, tmp_path)
    runtime.start_engine(database, standins=set())
    monkeypatch.setattr(filewriter, "run_queue_writes", lambda ctx, ids, fields: {"changed": len(ids), "failed": []})
    yield runtime
    runtime.stop_engine()


def test_waiting_photos_scored_under_older_rules_are_scored_again_and_a_hand_set_date_is_never_touched(lib):
    from core.contracts.context import RequestContext
    from core.dates import _run
    from core.dates._weights import RULES_VERSION
    from core.review import service as review
    runtime = lib
    ctx = RequestContext.new("test")
    assert _run.rescore_older_rules_at_start() is None           # everything is scored under these rules
    review.set_taken_date(ctx, [39], date={"value": "1960", "precision": "year"})   # set by hand
    db = runtime.db()
    db.write(lambda c: c.execute("UPDATE DateEvidence SET rules_version = ?", (RULES_VERSION - 1,)))
    waiting = {r[0] for r in db.query("SELECT photo_id FROM UnreliableDates WHERE review_status = 'Pending'")}

    job = _run.rescore_older_rules_at_start()

    assert job is not None
    runtime.jobs().wait(job)
    assert db.query_one("SELECT state FROM Jobs WHERE id = ?", (job,))[0] == "succeeded"
    asked = set(json.loads(db.query_one("SELECT params FROM Jobs WHERE id = ?", (job,))[0])["photo_ids"])
    assert asked and asked <= waiting and 39 not in asked      # only photos still waiting, never a decided one
    u = db.query_one("SELECT create_datetime, date_source, date_precision FROM UniquePhotos WHERE photo_id = 39 "
                     "ORDER BY rowid DESC LIMIT 1")
    assert tuple(u) == ("1960", "operator", "year")
