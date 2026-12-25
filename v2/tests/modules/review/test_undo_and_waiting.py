"""Undo, file days and the waiting photos (CC-088), every module real, real imports of made-up files.

- F1: Undo of Reject puts the photo back in Waiting for approval exactly as before, never into the archive; it can
  then be approved like any other.
- F2: a file date is the day on this computer, with the daylight saving of that date, on both sides of UTC.
- F4: Date unknown and a corrected date given while the photo waits last through approval and into the file.
- F5: after Undo of any date decision the file's own date fields are what they were before it.
- F7: the dates an import counts are the photos Needs review lists; safe to delete is never said too early.
- F8: a title from a notes file is not blamed on another program.  F10: a tag with levels is written once.
- A batch ExifTool gives no answer for is read again, never filed as undated.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.archive import service as archive
from core.contracts.context import RequestContext
from core.dates import service as dates
from core.filters import service as filters
from core.imports import service as imports
from core.ratings import service as ratings
from core.review import service as review
from core.settings import service as settings
from core.shared import exiftool, runtime, storage
from core.vault import service as vault
from tests import real_import
from tests.photo_factory import make_photo, make_sidecar

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="needs ExifTool")
BIG = (2400, 1800)
DATE_FIELDS = ("EXIF:DateTimeOriginal", "EXIF:CreateDate", "EXIF:OffsetTimeOriginal", "ExifIFD:DateTimeOriginal",
               "ExifIFD:CreateDate", "ExifIFD:OffsetTimeOriginal", "IPTC:DateCreated", "IPTC:TimeCreated",
               "XMP-exif:DateTimeOriginal", "XMP-photoshop:DateCreated", "XMP-xmp:CreateDate", "XMP-pyphoto:DateDecided",
               "XMP-pyphoto:DateUnknown", "XMP-pyphoto:DateDecidedPrecision")


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    yield tmp_path
    runtime.stop_engine()


def _import(ctx, folder: Path, review_first: bool) -> tuple[str, dict[str, int]]:  # type: ignore[no-untyped-def]
    if review_first:
        settings.set_feature(ctx, "review_before_archive", True)
    rid = imports.add_import_source(ctx, str(folder), name=folder.name, kind="card")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "review_first": review_first}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    real_import.wait_for_background_jobs(job)
    sid = runtime.db().query_one("SELECT session_id FROM ImportSession ORDER BY rowid DESC LIMIT 1")[0]
    return sid, {r[0]: r[1] for r in runtime.db().query(
        "SELECT original_filename, photo_id FROM ImportStaging WHERE session_id = ? AND photo_id IS NOT NULL AND "
        "is_kept = 1", (sid,))}


def _waiting(ctx, sid: str) -> list:  # type: ignore[no-untyped-def]
    return archive.list_waiting_photos(ctx, sid, page_size=100)["items"]


def _file(pid: int) -> Path:
    r = runtime.db().query_one("SELECT root_id, relative_path FROM UniquePhotos WHERE photo_id = ? AND "
                               "root_id IS NOT NULL", (pid,))
    return storage.resolve(runtime.db(), r[0], r[1])


def _dates(pid: int) -> dict:
    tags = exiftool.read_tags([_file(pid)])[0]
    return {k: tags[k] for k in DATE_FIELDS if k in tags}


def _run(job) -> None:  # type: ignore[no-untyped-def]
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    real_import.wait_for_background_jobs()


def test_undo_of_reject_puts_the_photo_back_where_it_waited(lib, ctx):
    card = lib / "card"
    make_photo(card / "A.JPG", tags=["Sea"])
    make_photo(card / "B.JPG", taken="2020-02-02 12:00:00")
    sid, ids = _import(ctx, card, True)
    before, totals = _waiting(ctx, sid), imports.list_import_sessions(ctx)["items"][0]["totals"]
    place = runtime.db().query_one("SELECT staged_path FROM ImportStaging WHERE photo_id = ?", (ids["A.JPG"],)) \
        if "staged_path" in [r[1] for r in runtime.db().query("PRAGMA table_info(ImportStaging)")] else None
    _run(archive.reject_waiting_photos(ctx, [ids["A.JPG"]]))
    assert len(_waiting(ctx, sid)) == 1
    back = vault.restore_deleted_photos(ctx, [ids["A.JPG"]])
    assert (back["changed"], back["waiting"], back["failed"]) == (1, 1, [])
    assert _waiting(ctx, sid) == before
    assert imports.list_import_sessions(ctx)["items"][0]["totals"] == totals
    if place:
        assert runtime.db().query_one("SELECT staged_path FROM ImportStaging WHERE photo_id = ?", (ids["A.JPG"],)) == place
    # never in the archive without approval: no archive record, and no grid shows it
    assert runtime.db().query_one("SELECT COUNT(*) FROM UniquePhotos WHERE photo_id = ?", (ids["A.JPG"],))[0] == 0
    assert filters.list_photos(ctx, None)["items"] == []
    # approved afterwards it is filed like any other, once, and nothing stays behind
    _run(archive.approve_waiting_photos(ctx, [ids["A.JPG"]]))
    assert _file(ids["A.JPG"]).is_file() and "2019/06/14" in _file(ids["A.JPG"]).as_posix()
    assert "_Import" not in _file(ids["A.JPG"]).as_posix()


def test_a_photo_deleted_from_the_archive_still_comes_back_to_the_archive(lib, ctx):
    make_photo(lib / "card" / "A.JPG")
    _, ids = _import(ctx, lib / "card", False)
    where = _file(ids["A.JPG"])
    ratings.toggle_red_x(ctx, [ids["A.JPG"]])
    ratings.delete_red_x_photos(ctx, [ids["A.JPG"]])
    assert vault.restore_deleted_photos(ctx, [ids["A.JPG"]])["waiting"] == 0
    assert _file(ids["A.JPG"]) == where and where.is_file()


@pytest.fixture
def zone(monkeypatch):
    def use(name: str) -> None:
        monkeypatch.setenv("TZ", name)
        time.tzset()
    yield use
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize("name", ["America/New_York", "Europe/Berlin", "Asia/Tokyo", "UTC"])
def test_a_file_date_is_the_day_on_this_computer(lib, ctx, zone, name):
    zone(name)
    card = lib / "card"
    times = {"SUMMER_EVENING.JPG": "2018-07-04 22:30:00", "SUMMER_NIGHT.JPG": "2018-07-21 00:30:00",
             "WINTER_EVENING.JPG": "2018-01-10 22:30:00", "WINTER_NIGHT.JPG": "2018-01-25 00:30:00"}
    for n, t in times.items():
        make_photo(card / n, taken=None, camera=None, size=BIG)
        os.utime(card / n, (datetime.fromisoformat(t).timestamp(),) * 2)
    _, ids = _import(ctx, card, False)
    filed = {n: runtime.db().query_one("SELECT taken_local FROM PhotoFields WHERE photo_id = ?", (p,))[0]
             for n, p in ids.items()}
    assert filed == {n: t[:10] for n, t in times.items()}
    # the time kept for telling a changed file stays UTC, so nothing looks changed afterwards
    kept = runtime.db().query_one("SELECT os_modified FROM ImportStaging WHERE original_filename = 'SUMMER_EVENING.JPG'")[0]
    assert datetime.fromisoformat(kept.replace("Z", "+00:00")).replace(tzinfo=timezone.utc).timestamp() == \
        datetime.fromisoformat(times["SUMMER_EVENING.JPG"]).timestamp()


DECISIONS = {
    "accept": lambda ctx, p: review.set_taken_date(ctx, [p], use_suggestion=True),
    "correct": lambda ctx, p: review.set_taken_date(ctx, [p], date={"value": "1985-03-02", "precision": "day"}),
    "month": lambda ctx, p: review.set_taken_date(ctx, [p], date={"value": "1985-03", "precision": "month"}),
    "year": lambda ctx, p: review.set_taken_date(ctx, [p], date={"value": "1985", "precision": "year"}),
    "before_1950": lambda ctx, p: review.set_date_unknown(ctx, [p], "before_1950"),
    "no_idea": lambda ctx, p: review.set_date_unknown(ctx, [p], "no_idea"),
    "no_date": lambda ctx, p: review.set_no_date(ctx, [p]),
}


@pytest.mark.parametrize("what", sorted(DECISIONS))
def test_undo_of_a_date_decision_leaves_no_guess_in_the_file(lib, ctx, what):
    card = lib / "card"
    make_photo(card / "SCAN.JPG", taken=None, camera=None, size=BIG)
    os.utime(card / "SCAN.JPG", (datetime(2016, 4, 4, 12).timestamp(),) * 2)
    make_photo(card / "CAMERA.JPG", offset="+02:00")
    for i in range(3):
        make_photo(card / f"O{i}.JPG", taken=f"2019-06-1{i} 10:00:00")
    _, ids = _import(ctx, card, False)
    for n in ("SCAN.JPG", "CAMERA.JPG"):
        row = lambda: tuple(runtime.db().query_one(  # noqa: E731
            "SELECT taken_local, taken_utc_offset FROM PhotoFields WHERE photo_id = ?", (ids[n],)))
        before, library = _dates(ids[n]), row()
        assert DECISIONS[what](ctx, ids[n])["changed"] == 1
        real_import.wait_for_background_jobs()
        if what != "no_date":                                        # "There is no date" leaves the file's dates alone
            assert _dates(ids[n]) != before                          # the decision did reach the file
        assert review.undo_last_decision(ctx)["changed"] == 1
        real_import.wait_for_background_jobs()
        assert (_dates(ids[n]), row()) == (before, library), n


def test_a_decision_made_while_waiting_lasts_into_the_archive_and_the_file(lib, ctx):
    card = lib / "card"
    for n in "ABCD":
        make_photo(card / f"{n}.JPG", taken=None, camera=None, size=BIG)
    sid, ids = _import(ctx, card, True)
    before = _waiting(ctx, sid)
    assert review.set_date_unknown(ctx, [ids["A.JPG"]], "before_1900")["changed"] == 1
    assert review.undo_last_decision(ctx)["changed"] == 1
    assert _waiting(ctx, sid) == before
    review.set_date_unknown(ctx, [ids["A.JPG"]], "before_1900")
    review.set_date_unknown(ctx, [ids["B.JPG"]], "no_idea")
    review.set_taken_date(ctx, [ids["C.JPG"]], date={"value": "1968-07", "precision": "month"})
    assert {w["photo"]["photo_id"]: w["photo"]["date_unknown"] for w in _waiting(ctx, sid)} == {
        ids["A.JPG"]: "before_1900", ids["B.JPG"]: "no_idea", ids["C.JPG"]: None, ids["D.JPG"]: None}
    _run(archive.approve_waiting_photos(ctx, list(ids.values())))
    a, b, c = (exiftool.read_tags([_file(ids[n])])[0] for n in ("A.JPG", "B.JPG", "C.JPG"))
    assert a["XMP-pyphoto:DateUnknown"] == "before_1900" and str(a["XMP-photoshop:DateCreated"]) == "1900"
    assert b["XMP-pyphoto:DateUnknown"] == "no_idea" and "XMP-photoshop:DateCreated" not in b
    assert c["XMP-photoshop:DateCreated"] == "1968:07" and c["XMP-pyphoto:DateDecidedPrecision"] == "month"
    assert "/1968/07/00/" in _file(ids["C.JPG"]).as_posix()
    assert review.get_review_counts(ctx)["total"] == 1               # only D, which nobody settled


def test_dates_to_check_and_safe_to_delete(lib, ctx):
    card = lib / "card"
    make_photo(card / "GOOD.JPG")
    for n in "ABC":
        make_photo(card / f"{n}.JPG", taken=None, camera=None, size=BIG)
    _import(ctx, card, True)
    s = imports.list_import_sessions(ctx)["items"][0]
    waits = s["totals"]["dates_to_check_waiting"]
    assert s["totals"]["dates_to_check"] == 0 == review.get_review_counts(ctx)["total"] and waits == 3
    assert s["safe_to_delete_originals"] is False                    # nothing is in the archive yet
    ids = [w["photo"]["photo_id"] for w in _waiting(ctx, s["session_id"])]
    _run(archive.approve_waiting_photos(ctx, ids[:-1]))
    assert imports.list_import_sessions(ctx)["items"][0]["safe_to_delete_originals"] is False
    _run(archive.approve_waiting_photos(ctx, ids[-1:]))
    s = imports.list_import_sessions(ctx)["items"][0]
    assert s["totals"]["dates_to_check"] == review.get_review_counts(ctx)["total"] == 3
    assert s["totals"]["dates_to_check_waiting"] == 0 and s["safe_to_delete_originals"] is True


def test_a_title_from_a_notes_file_is_not_blamed_on_another_program(lib, ctx):
    card = lib / "card"
    make_sidecar(make_photo(card / "NOTES.JPG"), **{"XMP-dc:Title": "From the notes"})
    make_photo(card / "WINDOWS.JPG", taken="2019-07-01 10:00:00", extra={"EXIF:XPTitle": "Windows title"})
    make_photo(card / "TYPED.JPG", taken="2019-08-01 10:00:00")
    _, ids = _import(ctx, card, False)
    ratings.set_photo_text(ctx, [ids["TYPED.JPG"]], title="Mine")
    real_import.wait_for_background_jobs()
    exiftool.write_tags(_file(ids["TYPED.JPG"]), {"XMP-dc:Title": "Changed elsewhere", "IPTC:ObjectName": None})
    job = dates.start_check_archive(ctx, ["in_files"])
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    found = {f["kind"]: f for f in runtime.jobs().get_job(ctx, job)["result"]["findings"]}
    # CC-098 (audit decision 3): the title from the notes file is now written into the library copy, so nothing
    # is found for it at all - neither "only in the notes file" nor blamed on another program
    assert exiftool.read_tags([_file(ids["NOTES.JPG"])])[0].get("XMP-dc:Title") == "From the notes"
    assert "titles_from_notes" not in found
    assert all(ids["NOTES.JPG"] not in f["photo_ids"] for f in found.values())
    assert found["file_title_differs"]["photo_ids"] == [ids["TYPED.JPG"]]      # the old words stay for a real change


def test_a_tag_with_levels_is_written_once(lib, ctx):
    make_photo(lib / "card" / "T.JPG", tags=["Places|Beach"])
    _, ids = _import(ctx, lib / "card", False)
    ratings.add_tags(ctx, [ids["T.JPG"]], ["Places|Beach", "Summer"])
    real_import.wait_for_background_jobs()
    tags = exiftool.read_tags([_file(ids["T.JPG"])])[0]["XMP-lr:HierarchicalSubject"]
    tags = tags if isinstance(tags, list) else [tags]
    assert sorted(tags) == sorted(set(tags)) and "Places|Beach" in tags


def test_a_batch_exiftool_says_nothing_about_is_read_again(lib, ctx, monkeypatch):
    make_photo(lib / "card" / "I.JPG", taken="1975-06-01 10:00:00", camera=None, size=BIG)
    real, silent = exiftool._Process.run, []

    def run(self, args):  # type: ignore[no-untyped-def]
        if "-json" in args and not silent:
            silent.append(args)
            return "", []
        return real(self, args)
    monkeypatch.setattr(exiftool._Process, "run", run)
    _, ids = _import(ctx, lib / "card", False)
    assert silent and runtime.db().query_one("SELECT taken_local FROM PhotoFields WHERE photo_id = ?",
                                             (ids["I.JPG"],))[0].startswith("1975-06-01")


def test_undo_never_takes_back_a_decision_about_another_photo(lib, ctx):
    """F4 (CC-089): a date given while a photo waited is settled by its approval; Undo of it changed an older
    decision about another photo instead."""
    card = lib / "card"
    for n in "AB":
        make_photo(card / f"{n}.JPG", taken=None, camera=None, size=BIG)
    sid, ids = _import(ctx, card, True)
    a, b = ids["A.JPG"], ids["B.JPG"]
    review.set_date_unknown(ctx, [a], "no_idea")
    review.set_date_unknown(ctx, [b], "before_1950")
    _run(archive.approve_waiting_photos(ctx, [b]))
    with pytest.raises(Exception, match="nothing was changed"):
        review.undo_last_decision(ctx, [b])
    assert {w["photo"]["photo_id"]: w["photo"]["date_unknown"] for w in _waiting(ctx, sid)} == {a: "no_idea"}
    assert review.undo_last_decision(ctx, [a])["changed"] == 1


def test_marks_on_a_waiting_photo_make_no_write_job_until_it_is_approved(lib, ctx):
    """F5 (CC-089): a star on a waiting photo made a write job with an error, again at every start."""
    from core.filewriter import jobs as fw_jobs
    from core.filewriter import service as filewriter
    make_photo(lib / "card" / "W.JPG")
    _, ids = _import(ctx, lib / "card", True)
    pid = ids["W.JPG"]
    ratings.set_rating(ctx, [pid], 5)
    ratings.add_tags(ctx, [pid], ["Wait|Nested"])
    real_import.wait_for_background_jobs()
    fw_jobs.hold_writes(), fw_jobs.catch_up_small_writes()                   # as at the next start
    real_import.wait_for_background_jobs()
    writes = lambda: runtime.db().query("SELECT result FROM Jobs WHERE type = 'write_to_files'")  # noqa: E731
    assert [w[0] for w in writes()] == [] and filewriter.get_pending_writes_summary(ctx)["photos"] == 0
    _run(archive.approve_waiting_photos(ctx, [pid]))
    real_import.wait_for_background_jobs()
    tags = exiftool.read_tags([_file(pid)])[0]
    assert (tags["XMP-xmp:Rating"], tags["XMP-lr:HierarchicalSubject"]) == (5, "Wait|Nested")
    assert all('"failed": []' in w[0] for w in writes())


def test_a_rejected_photo_in_trash_says_so_under_its_own_name(lib, ctx):
    """N5 (CC-089): it said "Marked with X in Photo Review" and showed the name it would have got."""
    make_photo(lib / "card" / "DSC_77.JPG")
    _, ids = _import(ctx, lib / "card", True)
    _run(archive.reject_waiting_photos(ctx, [ids["DSC_77.JPG"]]))
    [row] = vault.list_deleted_photos(ctx)["items"]
    assert (row["reason"], row["photo"]["file_name"]) == ("rejected", "DSC_77.JPG")
