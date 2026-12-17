"""CC-010: the Library line and the Date quality lines of the filter window, on the real engine, each
answered from its evidence table (ImportStaging, DateEvidence, PhotoIssues, FolderReliability,
UniquePhotos/UnreliableDates date sources, PhotoTags)."""
from __future__ import annotations

import pytest

from core.filters import service as filters
from tests.modules.filters import library as lib
from tests.modules.filters.test_engine import VISIBLE, build, group, rule

NOW = "2026-12-16T10:00:00Z"


def evidence(conn) -> None:
    build(conn)
    conn.execute("INSERT INTO StorageRoots (id, kind, name, created_timestamp) VALUES (21, 'source', 'Picasa', ?)", (NOW,))
    conn.execute("INSERT INTO StorageRoots (id, kind, name, created_timestamp) VALUES (22, 'source', 'Laptop', ?)", (NOW,))
    for pid, root in ((1, 21), (2, 21), (6, 22)):
        conn.execute("INSERT INTO ImportStaging (session_id, source_path, source_root_id, original_filename, media_kind, "
                     "file_size, file_hash, photo_id, is_kept, status, status_timestamp, step) "
                     "VALUES ('s1', 'x', ?, 'x.jpg', 'photo', 1, ?, ?, 1, 'Archived', ?, 'filed')",
                     (root, f"{pid:064x}", pid, NOW))
    # a conflict found by the scorer (photo 2); photo 4 is level 4 already
    conn.execute("INSERT INTO DateEvidence (photo_id, family, date_value, precision, is_conflict, rules_version) "
                 "VALUES (2, 'filename', '2020-03-01', 'day', 1, 1)")
    conn.execute("INSERT INTO DateEvidence (photo_id, family, date_value, precision, role, is_conflict, rules_version) "
                 "VALUES (6, 'os', '2021-01-01', 'day', 'ignored', 1, 1)")     # an ignored date is no conflict
    conn.execute("INSERT INTO PhotoIssues (photo_id, issue, created_timestamp) VALUES (6, 'midnight', ?)", (NOW,))
    for folder, rel in (("D:/Trips/Spain", 0.92), ("E:/Scans", 0.25)):
        conn.execute("INSERT INTO FolderReliability (folder_path, reliability, rules_version, computed_timestamp) "
                     "VALUES (?, ?, 1, ?)", (folder, rel, NOW))
    conn.execute("UPDATE UniquePhotos SET date_source = 'filename' WHERE photo_id = 2")
    conn.execute("UPDATE UniquePhotos SET date_source = 'camera' WHERE photo_id IN (1, 6, 9)")
    lib.add_photo(conn, 11, taken="2020-03-12T10:00:00", folder="D:/Trips/Spain", tags=("Wrong Dates",), session="s1")


@pytest.fixture
def db(engine_db):
    engine_db.write(evidence)
    return engine_db


def found(ctx, r):
    f = {"version": filters.FILTER_VERSION, "include_in_review": False, "root": group(r)}
    return sorted(p["photo_id"] for p in filters.list_photos(ctx, f, page_size=100)["items"])


def test_library_is_the_source_it_was_imported_from(db, ctx):
    assert found(ctx, rule("library", root_ids=[21])) == [1, 2]
    assert found(ctx, rule("library", root_ids=[21, 22])) == [1, 2, 6]
    words = filters.preview_filter(ctx, {"version": 1, "root": group(rule("library", root_ids=[21]))})["description"]
    assert words.lower() == "from library picasa"


def test_date_conflict_reads_the_level_the_issue_and_the_evidence(db, ctx):
    assert found(ctx, rule("date_conflict")) == [2, 4]
    assert found(ctx, rule("date_conflict", negate=True)) == sorted(VISIBLE - {2, 4} | {11})


def test_date_flags_are_their_issues(db, ctx):
    assert found(ctx, rule("date_flag", issues=["midnight", "unset_clock"])) == [6]


def test_folder_reliability_and_dated_photos_in_the_folder(db, ctx):
    assert found(ctx, rule("folder_reliability", number_ranges=[{"min": 90, "max": None}])) == [1, 11]
    assert found(ctx, rule("folder_reliability", number_ranges=[{"min": None, "max": 30}])) == [4]
    # D:/Trips/Spain holds 1, 8 (vault) and 11, all dated; E:/Scans 3 and 4; Phone/DCIM 6 and 7 (waiting)
    assert found(ctx, rule("folder_photos", number_ranges=[{"min": 3, "max": None}])) == [1, 11]
    assert found(ctx, rule("folder_photos", number_ranges=[{"min": 2, "max": 2}])) == [4, 6]


def test_accepted_by_and_status_keywords(db, ctx):
    assert found(ctx, rule("accepted_by", words=["Camera"])) == [1, 6, 9]
    assert found(ctx, rule("accepted_by", words=["filename"])) == [2]
    assert found(ctx, rule("status_keyword", words=["wrong dates"])) == [11]
