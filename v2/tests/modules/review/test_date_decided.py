"""A date a person decided survives a new import (CC-081), and Date unknown, decided (CC-082).

- A date a person sets, corrects or accepts is written into the file with a private marker; imported again into
  a fresh library, the photo is settled at once with the same value and precision, never taken for a stand-in
  (1 January) and never sent to review. A marker that no longer matches the file's dates is ignored.
- Date unknown: Before 1900 and Old photo keep 1900 (year); No idea at all keeps no date. Settled at once, never
  counted as a date to check, grouped on its own (eras first, No idea at all last), and brought back by the
  marker at a new import.
- A 1900 date a person gave before Date unknown existed becomes Old photo (before 1950) at engine start.

Synthetic files only, written and read with ExifTool.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.filewriter import service as fw
from core.filters import service as filters
from core.ratings import service as ratings
from core.review import _decide
from core.review._state import CURRENT_REVISION
from core.review import service as review
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

BIG = (2400, 1800)
"""Big enough for the photo filter without camera details (a scan)."""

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


def _now(pid: int) -> dict:
    u = runtime.db().query_one("SELECT create_datetime, date_precision, date_source, date_level FROM UniquePhotos "
                               f"WHERE file_hash = ({CURRENT_REVISION.format(pid='?')})", (pid,))
    waits = runtime.db().query_one("SELECT COUNT(*) FROM UnreliableDates WHERE photo_id = ? AND review_status = 'Pending'",
                                   (pid,))[0]
    return {"value": u[0], "precision": u[1], "source": u[2], "level": u[3], "waits": bool(waits)}


def _settle_writes(ctx) -> None:
    """Wait for the writes the import or a decision started on their own."""
    real_import.wait_for_background_jobs()         # one write may start the next (CC-084)


def _write_and_take_out(ctx, ids: list[int], out: Path) -> dict[int, Path]:
    """Write the pending details into the archive files, then copy each file out (as for a rebuilt library)."""
    _settle_writes(ctx)
    if fw.get_pending_writes_summary(ctx)["photos"]:
        job = fw.start_write_to_files(ctx, {"kind": "pending"})
        assert runtime.jobs().wait(job) == "succeeded"
    out.mkdir(parents=True, exist_ok=True)
    root = runtime.db().query_one("SELECT path FROM RootLocations LIMIT 1")[0]
    copies = {}
    for pid in ids:
        rel = runtime.db().query_one("SELECT relative_path FROM UniquePhotos WHERE file_hash = "
                                     f"({CURRENT_REVISION.format(pid='?')})", (pid,))[0]
        copies[pid] = Path(shutil.copy2(Path(root) / rel, out / f"p{pid}{Path(rel).suffix}"))
    return copies


def _reimport(ctx, tmp_path: Path, folder: Path) -> dict[str, int]:
    runtime.stop_engine()
    real_import.start(tmp_path / "lib2")
    return real_import.run(ctx, folder)


def test_a_date_a_person_set_comes_back_settled_after_a_new_import(lib, ctx):
    card = lib / "card"
    make_photo(card / "A.JPG", taken=None, camera=None, size=BIG)                     # nothing says when
    make_photo(card / "B.JPG", taken="2005-01-01 00:00:00", camera=None, size=BIG)    # a stand-in (CC-063)
    make_photo(card / "C.JPG", taken=None, camera=None, size=BIG)
    make_photo(card / "D.JPG", taken=None, camera=None, size=BIG)
    ids = real_import.run(ctx, card)
    given = {"A.JPG": ("1990-01-01", "day"), "B.JPG": ("2005-01-01", "day"), "C.JPG": ("1957", "year"),
             "D.JPG": ("1957-07", "month")}
    for name, (value, precision) in given.items():
        r = review.set_taken_date(ctx, [ids[name]], date={"value": value, "precision": precision})
        assert r["changed"] == 1, r
    copies = _write_and_take_out(ctx, [ids[n] for n in given], lib / "out")
    tags = exiftool.read_tags([copies[ids["B.JPG"]]])[0]
    assert tags.get("XMP-pyphoto:DateDecided") == "2005-01-01" and tags.get("XMP-pyphoto:DateDecidedPrecision") == "day"
    names = {ids[n]: n for n in given}
    again = _reimport(ctx, lib, lib / "out")
    for file, pid in again.items():
        value, precision = given[names[int(file[1:].split(".")[0])]]
        s = _now(pid)
        assert (s["value"], s["precision"], s["source"], s["waits"]) == (value, precision, "operator", False), file


def test_a_date_a_person_set_is_never_picked_for_the_spot_check(lib, ctx):
    """The spot check samples dates the app accepted on its own (1 in N at filing): a date a person set,
    brought back by the marker at a new import, is never picked, whatever the draw (the flaky failure of
    the test above: 1 in 200 per photo at the default rate)."""
    card = lib / "card"
    make_photo(card / "K.JPG", taken=None, camera=None, size=BIG)
    make_photo(card / "L.JPG", taken=None, camera=None, size=BIG)
    ids = real_import.run(ctx, card)
    given = {"K.JPG": ("1957", "year"), "L.JPG": ("2005-01-01", "day")}
    for name, (value, precision) in given.items():
        review.set_taken_date(ctx, [ids[name]], date={"value": value, "precision": precision})
    _write_and_take_out(ctx, [ids[n] for n in given], lib / "out")
    runtime.stop_engine()
    real_import.start(lib / "lib2")
    review.set_spot_check_rate(ctx, 1)                 # every photo accepted on its own is drawn
    again = real_import.run(ctx, lib / "out")
    for file, pid in again.items():
        s = _now(pid)
        assert s["source"] == "operator" and not s["waits"], file


def test_a_marker_the_file_no_longer_matches_is_ignored(lib, ctx):
    card = lib / "card"
    make_photo(card / "E.JPG", taken=None, camera=None, size=BIG)
    pid = real_import.run(ctx, card)["E.JPG"]
    review.set_taken_date(ctx, [pid], date={"value": "1990-01-01", "precision": "day"})
    path = _write_and_take_out(ctx, [pid], lib / "out")[pid]
    exiftool.write_tags(path, {"XMP-photoshop:DateCreated": "1994:05:06", "IPTC:DateCreated": "1994:05:06"})
    again = _reimport(ctx, lib, lib / "out")
    pid2 = next(iter(again.values()))
    s = _now(pid2)
    assert s["source"] != "operator" and s["value"] != "1990-01-01"
    note = runtime.db().query_one("SELECT note FROM DateEvidence WHERE photo_id = ? AND family = 'operator'", (pid2,))
    assert note and "changed since" in note[0]


def test_date_unknown_is_settled_grouped_on_its_own_and_comes_back(lib, ctx):
    card = lib / "card"
    for n in ("F.JPG", "G.JPG", "H.JPG"):
        make_photo(card / n, taken=None, camera=None, size=BIG)
    make_photo(card / "I.JPG", taken="1975-06-01 10:00:00", camera=None, size=BIG)
    ids = real_import.run(ctx, card)
    for name, about in (("F.JPG", "before_1900"), ("G.JPG", "before_1950"), ("H.JPG", "no_idea")):
        assert review.set_date_unknown(ctx, [ids[name]], about)["changed"] == 1
    assert _now(ids["F.JPG"])[ "value"] == "1900" and _now(ids["F.JPG"])["source"] == "unknown_before_1900"
    assert _now(ids["H.JPG"])["value"] is None and _now(ids["H.JPG"])["source"] == "unknown"
    assert not any(_now(ids[n])["waits"] for n in ("F.JPG", "G.JPG", "H.JPG"))
    summaries = {s["photo_id"]: s for s in filters.list_photos(ctx, None, page_size=50)["items"]}
    assert summaries[ids["G.JPG"]]["date_unknown"] == "before_1950"
    assert summaries[ids["H.JPG"]]["date_unknown"] == "no_idea" and summaries[ids["H.JPG"]]["taken"] is None
    groups = [g["label"] for g in filters.list_photo_groups(ctx, None, ["year"], False)["groups"]["items"]]
    assert groups[:2] == ["Before 1900 · date unknown", "Old photos · date unknown (before 1950)"]
    assert groups[-1] == "Date unknown" and "1975" in groups
    newest = [g["label"] for g in filters.list_photo_groups(ctx, None, ["year"], True)["groups"]["items"]]
    assert newest[0] == "Date unknown" and newest[-1] == "Before 1900 · date unknown"
    for desc in (False, True):          # sort by date: the eras with their groups, No idea at all with the undated
        got = [p["photo_id"] for p in filters.list_photos(ctx, None, None, None, [{"field": "date_taken",
               "descending": desc}], None, 50)["items"]]
        want = [ids["F.JPG"], ids["G.JPG"], ids["I.JPG"]]
        assert [p for p in got if p in want] == (want[::-1] if desc else want) and got[-1] == ids["H.JPG"]
    copies = _write_and_take_out(ctx, [ids["G.JPG"], ids["H.JPG"]], lib / "out")
    tags = exiftool.read_tags([copies[ids["G.JPG"]]])[0]
    assert tags.get("XMP-pyphoto:DateUnknown") == "before_1950" and str(tags.get("XMP-photoshop:DateCreated")) == "1900"
    names = {f"p{ids['G.JPG']}.jpg": "unknown_before_1950", f"p{ids['H.JPG']}.jpg": "unknown"}
    again = _reimport(ctx, lib, lib / "out")
    for file, pid in again.items():
        s = _now(pid)
        assert s["source"] == names[file.lower()] and not s["waits"], file


def test_undo_takes_date_unknown_back(lib, ctx):
    card = lib / "card"
    make_photo(card / "J.JPG", taken=None, camera=None, size=BIG)
    pid = real_import.run(ctx, card)["J.JPG"]
    before = _now(pid)
    review.set_date_unknown(ctx, [pid], "before_1950")
    review.undo_last_decision(ctx)
    assert _now(pid) == before


def test_a_1900_date_given_by_hand_becomes_old_photo_date_unknown(lib, ctx):
    card = lib / "card"
    make_photo(card / "K.JPG", taken=None, camera=None, size=BIG)
    make_photo(card / "L.JPG", taken=None, camera=None, size=BIG)
    ids = real_import.run(ctx, card)
    _settle_writes(ctx)                    # the import's own write (photo ID) makes a new revision first
    review.set_taken_date(ctx, [ids["K.JPG"]], date={"value": "1900", "precision": "year"})
    review.set_taken_date(ctx, [ids["L.JPG"]], date={"value": "1900-01-01", "precision": "day"})
    copies = _write_and_take_out(ctx, [ids["K.JPG"]], lib / "out1")     # the files already hold 1900
    assert "XMP-pyphoto:DateUnknown" not in exiftool.read_tags([copies[ids["K.JPG"]]])[0]
    changed = _decide.person_1900_to_unknown()
    assert fw.get_pending_writes_summary(ctx)["photos"] == 0              # the change queues no write itself
    assert sorted(changed) == sorted([ids["K.JPG"], ids["L.JPG"]])
    assert _now(ids["K.JPG"])["source"] == "unknown_before_1950" and _now(ids["K.JPG"])["value"] == "1900"
    assert _now(ids["L.JPG"])["value"] == "1900-01-01"                   # the file keeps its 1900
    assert _decide.person_1900_to_unknown() == []                          # once
    # said at the start, with a way to see them (CC-091); and Check my library does not call the date missing
    assert {p["photo_id"] for p in review.list_made_old(ctx)} == set(changed)
    from core.dates import _library
    assert _library.dates_not_sent(runtime.db()) == []
    review.set_taken_date(ctx, [ids["L.JPG"]], date={"value": "1931", "precision": "year"})
    assert [p["photo_id"] for p in review.list_made_old(ctx)] == [ids["K.JPG"]]
    ratings.set_rating(ctx, [ids["K.JPG"]], 3)                             # the next write, for any reason,
    tags = exiftool.read_tags([_write_and_take_out(ctx, [ids["K.JPG"]], lib / "out2")[ids["K.JPG"]]])[0]
    assert tags.get("XMP-pyphoto:DateUnknown") == "before_1950"            # carries the marker along
