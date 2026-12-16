"""The sample library loader: a real database holding what the stand-ins serve."""
from __future__ import annotations

import pytest

from core.db import create_database
from core.shared import exiftool, fakes, storage
from core.shared.storage import resolve
from tests import sample_library

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")


@pytest.fixture
def lib(sample_library_template, tmp_path):
    db = sample_library.install(sample_library_template, tmp_path, "lib.db")
    fakes.reset()
    yield db
    db.close()


def _n(db, sql, *args) -> int:  # type: ignore[no-untyped-def]
    return db.query_one(sql, args)[0]


def test_foreign_keys_hold(lib):
    assert lib.query("PRAGMA foreign_key_check") == []
    assert lib.query_one("PRAGMA integrity_check")[0] == "ok"


def test_counts_match_the_shared_sample_library(lib):
    f = fakes.library()
    photos = f.photos.values()
    archived = "SELECT COUNT(*) FROM UniquePhotos WHERE file_hash NOT IN (SELECT file_hash FROM DeletedFiles)"
    assert _n(lib, archived) == len(f.photos) == 48
    assert {r[0] for r in lib.query("SELECT photo_id FROM UniquePhotos WHERE file_hash NOT IN "
                                    "(SELECT file_hash FROM DeletedFiles)")} == set(f.photos)
    assert _n(lib, "SELECT COUNT(*) FROM PhotoFields WHERE media_kind = 'video'") == \
        sum(p.media_kind == "video" for p in photos)
    assert {r[0]: r[1] for r in lib.query("SELECT id, album_name FROM Albums")} == \
        {a: x["name"] for a, x in f.albums.items()}
    assert [r[0] for r in lib.query("SELECT photo_id FROM AlbumPhotos WHERE album_id = 2 ORDER BY display_order")] \
        == f.album_members[2]
    assert {r[0]: r[1] for r in lib.query("SELECT id, name FROM SavedQueries")} == \
        {i: s["name"] for i, s in f.saved_filters.items()}
    assert _n(lib, "SELECT COUNT(*) FROM PhotoTags WHERE removed_timestamp IS NULL") == sum(len(p.tags) for p in photos)
    assert {r[0] for r in lib.query("SELECT photo_id FROM TriageActions WHERE action_type = 'favorite'")} == \
        {p.photo_id for p in photos if p.favourite}
    assert {r[0] for r in lib.query("SELECT photo_id FROM TriageActions WHERE action_type = 'delete'")} == \
        {p.photo_id for p in photos if p.red_x}
    assert {r[0] for r in lib.query("SELECT photo_id FROM PhotoMarks WHERE color_label IS NOT NULL")} == \
        {p.photo_id for p in photos if p.colour_label}
    pending = {p.photo_id for p in photos if p.review_status == "Pending"}
    assert pending <= {r[0] for r in lib.query("SELECT photo_id FROM UnreliableDates WHERE review_status = 'Pending'")}
    assert {r[0] for r in lib.query("SELECT photo_id FROM DeletedFiles")} == {9001, 9002, 9003}
    assert _n(lib, "SELECT COUNT(*) FROM ImportStaging WHERE status = 'Queued'") == 8
    for pid, p in f.photos.items():
        row = lib.query_one("SELECT date_level, date_score, date_precision, create_datetime FROM UniquePhotos "
                            "WHERE photo_id = ?", (pid,))
        assert tuple(row) == (p.date_level, p.date_score, p.precision, p.taken)


def test_files_are_where_the_database_says(lib):
    for root_id, rel, file_hash in lib.query("SELECT root_id, relative_path, file_hash FROM UniquePhotos WHERE "
                                             "file_hash NOT IN (SELECT file_hash FROM DeletedFiles)"):
        path = resolve(lib, root_id, rel)
        assert sample_library._sha(path) == file_hash
    assert lib.query_one("SELECT machine_id FROM RootLocations LIMIT 1")[0] == storage.machine_id()


def test_the_loader_is_deterministic(sample_library_template, tmp_path):
    db = create_database(tmp_path / "again.db")
    sample_library.load_sample_library(db, tmp_path / "files")
    built = sample_library.install(sample_library_template, tmp_path, "copy.db")
    assert sample_library.table_rows(db) == sample_library.table_rows(built)
    assert sample_library.files_under(tmp_path / "files") == \
        sample_library.files_under(sample_library_template / sample_library.FILES_NAME)
    db.close()
    built.close()
