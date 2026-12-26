"""CC-103: a damaged file is visible on the photo itself, not only on the import record; New import names last time's
problems and never counts a file that could not be imported as a new photo; an iPhone edited copy kept as its
photo's version is never called "not kept". Real imports of made-up files (the owner's damaged test folder, made
again here as the test-files script makes it)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import core.filters.service as filters
from core.contracts.context import RequestContext
from core.db import create_database, open_database
from core.db import issue_kinds
from core.filters._system import SYSTEM_FILTERS
from core.imports import _damaged
from core.imports import service as imports
from core.shared import damage, exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo, make_video

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="needs ExifTool")
BIG = (1600, 1200)


@pytest.fixture
def ctx():
    return RequestContext.new("test")


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    yield tmp_path
    runtime.stop_engine()


def _damaged_folder(d: Path) -> Path:
    """As make_test_files.py makes files/damaged (25 Dec 2026)."""
    good = make_photo(d / "01 good photo (control).jpg", taken="2014-06-01 12:00:00", size=BIG)
    half = len(good.read_bytes()) // 2
    cut = make_photo(d / "02 cut off halfway.jpg", taken="2014-06-01 12:01:00", size=BIG)
    cut.write_bytes(cut.read_bytes()[:half])
    end = make_photo(d / "03 last bit missing.jpg", taken="2014-06-01 12:02:00", size=BIG)
    end.write_bytes(end.read_bytes()[:-3000])
    (d / "04 not a photo at all.jpg").write_text("This is a text file with a .jpg name.\n" * 50)
    (d / "05 empty file.jpg").write_bytes(b"")
    bad = make_photo(d / "06 damaged details, good picture.jpg", taken="2014-06-01 12:03:00", size=BIG)
    b = bytearray(bad.read_bytes())
    i = b.find(b"Exif\x00\x00")
    b[i + 6:i + 14] = b"\xff" * 8                 # the details block's inner header; the picture is untouched
    bad.write_bytes(bytes(b))
    v = make_video(d / "08 video cut off.mp4", seconds=2.0)
    v.write_bytes(v.read_bytes()[:max(64, len(v.read_bytes()) // 2)])
    return d


DAMAGED = {"02 cut off halfway.jpg": damage.CUT_OFF_PHOTO, "03 last bit missing.jpg": damage.CUT_OFF_PHOTO,
           "06 damaged details, good picture.jpg": damage.DETAILS_UNREAD, "08 video cut off.mp4": damage.CUT_OFF_VIDEO}


def _damaged_list(ctx) -> list[int]:
    f = next(f for name, _, f in SYSTEM_FILTERS if name == "Damaged files")
    return sorted(p["photo_id"] for p in filters.list_photos(ctx, f, page_size=100)["items"])


def test_a_damaged_file_shows_on_the_photo_and_waits_in_needs_review(lib, ctx):
    ids = real_import.run(ctx, _damaged_folder(lib / "card"))
    s = imports.list_import_sessions(ctx)["items"][0]
    files = {f["file_name"]: f for f in imports.list_import_files(ctx, s["session_id"], page_size=100)["items"]}
    # C2: the broken details block is told, the picture is fine and copied
    assert files["06 damaged details, good picture.jpg"]["problem"] == damage.DETAILS_UNREAD
    assert files["06 damaged details, good picture.jpg"]["status"] == "Archived"
    for name, words in DAMAGED.items():
        d = filters.get_photo(ctx, ids[name])
        assert d["damage"] == words and d["summary"]["damaged"] is True and "damaged_file" in d["issues"]
    good = filters.get_photo(ctx, ids["01 good photo (control).jpg"])
    assert good["damage"] is None and good["summary"]["damaged"] is False and "damaged_file" not in good["issues"]
    assert _damaged_list(ctx) == sorted(ids[n] for n in DAMAGED)

    # Keep (stop asking): out of the list; the file is still damaged, so its line and mark stay
    video = ids["08 video cut off.mp4"]
    assert imports.set_damaged_files_kept(ctx, [video]) == {"changed": 1, "failed": []}
    assert imports.set_damaged_files_kept(ctx, [video]) == {"changed": 0, "failed": []}
    d = filters.get_photo(ctx, video)
    assert "damaged_file" not in d["issues"] and d["damage"] == damage.CUT_OFF_VIDEO and d["summary"]["damaged"]
    assert video not in _damaged_list(ctx)
    _damaged.sync_at_start()                          # the next start never asks again about an answered photo
    assert video not in _damaged_list(ctx)
    assert imports.set_damaged_files_kept(ctx, [video], kept=False)["changed"] == 1     # Undo
    assert video in _damaged_list(ctx)
    r = imports.set_damaged_files_kept(ctx, [ids["01 good photo (control).jpg"]])
    assert r["changed"] == 0 and r["failed"][0]["code"] == "NOT_FOUND"
    with pytest.raises(Exception):
        imports.set_damaged_files_kept(ctx, [video], kept="yes")


def test_photos_imported_before_get_their_damage_at_engine_start(lib, ctx):
    ids = real_import.run(ctx, _damaged_folder(lib / "card"))
    runtime.db().write(lambda c: c.execute("DELETE FROM PhotoIssues WHERE issue = 'damaged_file'"))   # before CC-103
    assert _damaged_list(ctx) == []
    assert filters.get_photo(ctx, ids["02 cut off halfway.jpg"])["damage"] == damage.CUT_OFF_PHOTO   # read as it is
    _damaged.sync_at_start()
    assert _damaged_list(ctx) == sorted(ids[n] for n in DAMAGED)
    _damaged.sync_at_start()                          # idempotent
    assert runtime.db().query_one("SELECT COUNT(*) FROM PhotoIssues WHERE issue = 'damaged_file'")[0] == len(DAMAGED)


def test_new_import_names_last_times_problems_and_never_counts_them_as_new(lib, ctx):
    real_import.run(ctx, _damaged_folder(lib / "card"))
    src = imports.list_import_sources(ctx)["items"][0]
    s = imports.list_import_sessions(ctx)["items"][0]
    # before CC-103: "1 new photo · 7 already in the archive"; the new one was the empty file
    assert src["new_photo_count"] == 0 and src["not_imported_count"] == 2         # empty file, not a photo
    assert src["last_problems"] == {"session_id": s["session_id"], "count": s["totals"]["failed"]}
    assert s["totals"]["failed"] == 6
    p = imports.preview_import(ctx, {"sources": [{"root_id": src["root_id"]}]})
    assert (p["to_import"], p["already_imported"], p["not_imported_before"]) == (0, 5, 2)
    make_photo(lib / "card" / "new.jpg", taken="2015-01-01 10:00:00")
    assert imports.preview_import(ctx, {"sources": [{"root_id": src["root_id"]}]})["to_import"] == 1


def test_a_source_whose_last_import_was_clean_shows_no_problems(lib, ctx):
    make_photo(lib / "card" / "a.jpg", taken="2015-01-01 10:00:00")
    real_import.run(ctx, lib / "card")
    src = imports.list_import_sources(ctx)["items"][0]
    assert src["last_problems"] is None and src["not_imported_count"] == 0


def test_an_edited_copy_kept_as_a_version_is_never_called_not_kept(lib, ctx):     # C5
    card = lib / "card"
    make_photo(card / "IMG_1234.jpg", taken="2018-03-12 10:00:00")
    make_photo(card / "IMG_E1234.jpg", taken="2018-03-12 10:00:00", colour=(9, 99, 9))
    ids = real_import.run(ctx, card)
    s = imports.list_import_sessions(ctx)["items"][0]
    assert s["totals"]["iphone_edited_copies"] == 1 and s["totals"]["iphone_edited_kept"] == 1
    assert s["left_out"] == {"count": 0, "names": []}
    [side] = imports.list_sidecars(ctx, ids["IMG_1234.jpg"])
    assert side["kind"] == "iphone_render" and side["kept_as_version"] is True and side["not_kept"] is None
    files = imports.list_import_files(ctx, s["session_id"], page_size=100)["items"]
    assert all("not kept" not in (f["problem"] or "") for f in files)


def test_an_edited_copy_not_kept_still_says_so(lib, ctx):
    """The original waits for approval: the edited copy is not a version yet, and the words say what is true."""
    card = lib / "card"
    make_photo(card / "IMG_1234.jpg", taken="2018-03-12 10:00:00")
    make_photo(card / "IMG_E1234.jpg", taken="2018-03-12 10:00:00", colour=(9, 99, 9))
    import core.settings.service as settings
    settings.set_feature(ctx, "review_before_archive", True)
    rid = imports.add_import_source(ctx, str(card), name="Card", kind="card")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "review_first": True}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    real_import.wait_for_background_jobs(job)
    s = imports.list_import_sessions(ctx)["items"][0]
    assert s["totals"]["iphone_edited_copies"] == 1 and s["totals"]["iphone_edited_kept"] == 0
    pid = runtime.db().query_one("SELECT photo_id FROM ImportStaging WHERE original_filename = 'IMG_1234.jpg'")[0]
    [side] = imports.list_sidecars(ctx, pid)
    assert side["kept_as_version"] is False and "not kept" in side["not_kept"]


def test_the_details_check_ignores_minor_warnings():
    assert damage.details_damage({"ExifTool:Warning": "Malformed APP1 EXIF segment"})
    assert damage.details_damage({"ExifTool:Error": "Bad IFD0 directory"})
    assert not damage.details_damage({"ExifTool:Warning": "[minor] Possibly incorrect maker notes offsets"})
    assert not damage.details_damage({"EXIF:Make": "Canon"})


def test_an_older_library_lets_the_new_kind_in_without_a_new_version(tmp_path):
    db = create_database(tmp_path / "old.db")
    conn = db.connection()
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'PhotoIssues'").fetchone()[0]
    old = "\n".join(line for line in sql.splitlines() if "'damaged_file'" not in line)
    old = old.replace(" 'small_picture',", "", 1)                         # schema 12's kind (CC-101) out too
    old = old.replace("'iphone_edits',", "'iphone_edits')),", 1)          # the table as schema 11 made it
    assert "damaged_file" not in issue_kinds.kinds(old) and "iphone_edits" in issue_kinds.kinds(old)
    conn.execute("INSERT INTO PhotoIds (photo_id, first_hash, created_timestamp) VALUES (1, 'h', '2020-01-01T00:00:00Z')")
    conn.execute("DROP TABLE PhotoIssues")
    conn.execute(old)
    conn.execute("CREATE INDEX idx_issues_issue ON PhotoIssues(issue)")
    conn.execute("INSERT INTO PhotoIssues VALUES (1, 'no_date', NULL, '2020-01-01T00:00:00Z')")
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO PhotoIssues VALUES (1, 'damaged_file', NULL, '2020-01-01T00:00:00Z')")
    conn.rollback()
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    db.close()
    again = open_database(tmp_path / "old.db")
    c = again.connection()
    stored = c.execute("SELECT sql FROM sqlite_master WHERE name = 'PhotoIssues'").fetchone()[0]
    assert "damaged_file" in issue_kinds.kinds(stored)
    assert c.execute("PRAGMA user_version").fetchone()[0] == version             # no new schema version
    assert [tuple(r) for r in c.execute("SELECT photo_id, issue FROM PhotoIssues")] == [(1, "no_date")]
    again.write(lambda w: w.execute("INSERT INTO PhotoIssues VALUES (1, 'damaged_file', 'x', '2020-01-01T00:00:00Z')"))
    assert c.execute("SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = 'idx_issues_issue'").fetchone()
    schema = Path(issue_kinds.__file__).with_name("schema.sql").read_text(encoding="utf-8")
    assert issue_kinds.widen(c, schema) is False                                  # done once
    again.close()


def test_the_next_import_passes_failed_ones_by_and_checks_skipped_ones_again(lib, ctx):
    """Failed last time (empty, not a picture) and unchanged: passed by. Left out by the photo filter: checked again
    with the current settings, so a changed size rule brings it in (the owner's 49 pictures, 26 Dec 2026)."""
    import core.copies.service as copies
    card = _damaged_folder(lib / "card")
    make_photo(card / "small.jpg", taken="2014-06-01 12:10:00", camera=None, size=(700, 500))   # left out by the size rules of the time
    real_import.run(ctx, card)
    first = imports.list_import_sessions(ctx)["items"][0]
    statuses = {f["file_name"]: f["status"] for f in
                imports.list_import_files(ctx, first["session_id"], page_size=100)["items"]}
    assert statuses["small.jpg"] == "Filtered"
    src = imports.list_import_sources(ctx)["items"][0]
    assert (src["new_photo_count"], src["not_imported_count"], src["skipped_last_time_count"]) == (0, 2, 1)
    p = imports.preview_import(ctx, {"sources": [{"root_id": src["root_id"]}]})
    assert (p["to_import"], p["not_imported_before"], p["skipped_before"]) == (0, 2, 1)

    make_photo(card / "05 empty file.jpg", taken="2014-06-01 12:09:00", size=BIG)     # the card was copied again
    copies.update_photo_filter_settings(ctx, {"min_long_side": 300, "min_file_size": 1024})    # the size rules changed
    assert imports.preview_import(ctx, {"sources": [{"root_id": src["root_id"]}]})["to_import"] == 1
    job = imports.start_import(ctx, {"sources": [{"root_id": src["root_id"]}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    s = imports.list_import_sessions(ctx)["items"][0]
    names = {f["file_name"]: f["status"] for f in imports.list_import_files(ctx, s["session_id"], page_size=100)["items"]}
    assert "04 not a photo at all.jpg" not in names                  # failed and unchanged: passed by
    assert names["05 empty file.jpg"] == "Archived"                   # changed since: imported
    assert names["small.jpg"] == "Archived"                           # checked again with the new rules
    assert s["totals"]["added"] == 2
