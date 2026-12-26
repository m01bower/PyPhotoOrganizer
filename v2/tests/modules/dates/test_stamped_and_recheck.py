"""CC-094: the same clock time on 12 or more files; photos accepted under older rules checked again; the
1 January 1900 stand-in is Date unknown, No idea at all; more than 200 waiting changes wait for Run now.

Real imports of made-up files (ExifTool), every module real. Nothing outside tmp_path is read or written.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.dates import _recheck
from core.dates._weights import RULES_VERSION
from core.filewriter import service as fw
from core.review import _decide
from core.review import service as review
from core.review._state import CURRENT_REVISION
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="needs ExifTool")


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    yield tmp_path
    runtime.stop_engine()


def _card(folder: Path, n: int, day: str = "2015-08-02", time: str = "12:00:00", days: int = 1) -> None:
    for i in range(n):
        d = day if days == 1 else f"2015-08-{2 + i % days:02d}"
        make_photo(folder / f"IMG_{i:04d}.JPG", taken=f"{d} {time}", seed=f"s{i}")


def _evidence(pid: int) -> list:
    return runtime.db().query("SELECT date_value, precision, role, note FROM DateEvidence WHERE photo_id = ? "
                              "AND family = 'camera'", (pid,))


def _stamped(pid: int) -> bool:
    return any(r["note"] and "same time is stamped" in r["note"] for r in _evidence(pid))


def _current(pid: int):
    return runtime.db().query_one(f"SELECT * FROM UniquePhotos WHERE file_hash = ({CURRENT_REVISION.format(pid='?')})",
                                  (pid,))


def _archive_file(pid: int) -> Path:
    root = runtime.db().query_one("SELECT path FROM RootLocations LIMIT 1")[0]
    return Path(root) / _current(pid)["relative_path"]


# -- the rule ----------------------------------------------------------------------------------------------------


def test_twelve_files_with_one_clock_time_on_one_day_lose_the_time(lib, ctx):
    _card(lib / "card", 12)
    ids = real_import.run(ctx, lib / "card")
    assert len(ids) == 12
    for pid in ids.values():
        assert _stamped(pid)                                        # caught on a single day too (Spec 3)
        assert "batch_stamped_time" in {r[0] for r in runtime.db().query(
            "SELECT issue FROM PhotoIssues WHERE photo_id = ?", (pid,))}
        cam = [r for r in _evidence(pid) if r["note"] and "same time" in r["note"]][0]
        assert cam["precision"] == "day" and cam["date_value"] == "2015-08-02"


def test_eleven_files_keep_their_time(lib, ctx):
    _card(lib / "card", 11)
    ids = real_import.run(ctx, lib / "card")
    assert not any(_stamped(pid) for pid in ids.values())


def test_twelve_files_over_several_days_lose_the_time(lib, ctx):
    _card(lib / "card", 12, days=3)
    ids = real_import.run(ctx, lib / "card")
    assert all(_stamped(pid) for pid in ids.values())


def test_different_times_are_never_stamped(lib, ctx):
    for i in range(14):
        make_photo(lib / "card" / f"IMG_{i:04d}.JPG", taken=f"2015-08-02 12:{i:02d}:07", seed=f"s{i}")
    ids = real_import.run(ctx, lib / "card")
    assert not any(_stamped(pid) for pid in ids.values())


def test_a_burst_from_one_camera_in_one_second_keeps_its_time(lib, ctx):
    """CC-098 (owner, 24 Dec 2026): 12+ shots from one camera in the same second, each with its own sub-second."""
    for i in range(14):
        make_photo(lib / "card" / f"IMG_{i:04d}.JPG", taken="2015-08-02 12:00:07", seed=f"s{i}",
                   extra={"EXIF:SubSecTimeOriginal": f"{i * 7:02d}"})
    ids = real_import.run(ctx, lib / "card")
    assert len(ids) == 14 and not any(_stamped(pid) for pid in ids.values())


def test_a_burst_needs_one_camera_and_its_own_sub_seconds(lib, ctx):
    for i in range(12):                                               # one sub-second on all: a tool stamped them
        make_photo(lib / "card" / f"IMG_{i:04d}.JPG", taken="2015-08-02 12:00:07", seed=f"s{i}",
                   extra={"EXIF:SubSecTimeOriginal": "00"})
    ids = real_import.run(ctx, lib / "card")
    assert all(_stamped(pid) for pid in ids.values())


def test_a_stamped_time_is_not_used_for_filing_and_the_files_are_never_changed(lib, ctx):
    """Audit decision 1 (24 Dec 2026): the stamped time stays in the file; it is only ignored for sorting."""
    _card(lib / "card", 12)
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (lib / "card").iterdir()}
    ids = real_import.run(ctx, lib / "card")
    real_import.wait_for_background_jobs()
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (lib / "card").iterdir()} == before
    assert fw.get_pending_writes_summary(ctx)["photos"] == 0           # nothing waits to be written into the copies
    for pid in ids.values():
        assert _stamped(pid)
        assert [v for k, v in exiftool.read_tags([_archive_file(pid)])[0].items() if k.endswith(":DateTimeOriginal")] == ["2015:08:02 12:00:00"]


# -- photos accepted under older rules ---------------------------------------------------------------------------


def _as_if_accepted_under_rules_3(pids: list[int]) -> None:
    """What an import before CC-094 left: the stamped time accepted on its score alone, never in Needs review."""
    def write(c):  # type: ignore[no-untyped-def]
        for pid in pids:
            c.execute("DELETE FROM UnreliableDates WHERE photo_id = ?", (pid,))
            c.execute("UPDATE UniquePhotos SET date_score = 92, date_level = 1, date_source = 'camera', "
                      "create_datetime = '2015-08-02T12:00:00', date_precision = 'time' WHERE photo_id = ?", (pid,))
        c.execute("UPDATE DateEvidence SET rules_version = ?", (RULES_VERSION - 1,))
    runtime.db().write(write)


def test_accepted_photos_are_checked_again_once_without_touching_files_or_decisions(lib, ctx):
    _card(lib / "card", 13)
    ids = real_import.run(ctx, lib / "card")
    real_import.wait_for_background_jobs()
    pids = sorted(ids.values())
    decided = pids[0]
    review.set_taken_date(ctx, [decided], date={"value": "2015-08-02", "precision": "day"})
    real_import.wait_for_background_jobs()
    if fw.get_pending_writes_summary(ctx)["photos"]:
        assert runtime.jobs().wait(fw.start_write_to_files(ctx, {"kind": "pending"})) == "succeeded"
    _as_if_accepted_under_rules_3(pids[1:])
    runtime.db().write(lambda c: c.execute("UPDATE DateEvidence SET rules_version = ?", (RULES_VERSION - 1,)))
    others = pids[1:]
    before = {pid: (_current(pid)["create_datetime"], hashlib.sha256(_archive_file(pid).read_bytes()).hexdigest())
              for pid in pids}
    decided_row = tuple(_current(decided))

    assert set(_recheck.accepted_older(runtime.db())) == set(others)     # the person's date is never asked
    job = _recheck.recheck_at_start()
    assert job is not None and runtime.jobs().wait(job) == "succeeded"
    done = runtime.jobs().get_job(ctx, job)
    assert done["result"]["failed"] == [] and done["errors"] == []       # a list like every job (26 Dec 2026)

    for pid in others:
        ud = runtime.db().query_one("SELECT review_status, suggested_date, suggested_precision FROM UnreliableDates "
                                    "WHERE photo_id = ?", (pid,))
        assert ud is not None and ud["review_status"] == "Pending"       # back in Needs review for a person
        assert ud["suggested_date"].startswith("2015-08-02") and ud["suggested_precision"] == "day"
    for pid in pids:                                                     # filed date and files untouched
        assert (_current(pid)["create_datetime"],
                hashlib.sha256(_archive_file(pid).read_bytes()).hexdigest()) == before[pid]
    assert tuple(_current(decided)) == decided_row
    assert fw.get_pending_writes_summary(ctx)["photos"] == 0             # nothing queued for writing
    assert _recheck.recheck_at_start() is None                           # once


# -- the 1 January 1900 stand-in -----------------------------------------------------------------------------------


def test_the_new_year_standin_alone_is_no_idea_at_all_and_a_real_date_is_kept(lib, ctx):
    make_photo(lib / "card" / "OLD.JPG", taken="1900-01-01 00:00:00", camera=None, size=(2400, 1800), seed="o")
    make_photo(lib / "card" / "REAL.JPG", taken="1900-01-01 00:00:00", camera=None, size=(2400, 1800), seed="r",
               extra={"IPTC:DateCreated": "1955:06:01"})
    ids = real_import.run(ctx, lib / "card")
    real_import.wait_for_background_jobs()
    pending = fw.get_pending_writes_summary(ctx)["photos"]
    changed = _decide.standin_1900_to_no_idea()
    assert changed == [ids["OLD.JPG"]]
    u = _current(ids["OLD.JPG"])
    assert u["date_source"] == "unknown" and u["create_datetime"] is None and u["date_level"] == 1
    assert runtime.db().query_one("SELECT COUNT(*) FROM UnreliableDates WHERE photo_id = ? AND review_status = "
                                  "'Pending'", (ids["OLD.JPG"],))[0] == 0
    assert fw.get_pending_writes_summary(ctx)["photos"] == pending       # queues no write by itself
    assert _decide.standin_1900_to_no_idea() == []                       # once
    review.undo_last_decision(ctx)                                       # Undo works
    assert _current(ids["OLD.JPG"])["date_source"] != "unknown"
    assert _decide.standin_1900_to_no_idea() == []                       # an undone decision is not made again
