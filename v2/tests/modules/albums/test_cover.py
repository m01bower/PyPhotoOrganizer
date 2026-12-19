"""CC-062: an album's chosen cover, on the real albums module: kept, audited, and the first photo again when
the cover is deleted; and the schema 6 to 7 upgrade that adds Albums.cover_photo_id."""
from __future__ import annotations

import sqlite3

from core.albums import service as albums
from core.db.connection import SCHEMA_VERSION, create_database, open_database, utc_now
from core.shared import runtime


def _delete(photo_id: int) -> None:
    """The photo goes to the delete vault (the vault's own rows; the vault module is a stand-in here)."""
    runtime.db().write(lambda c: c.execute(
        "INSERT INTO DeletedFiles (file_hash, photo_id, deletion_timestamp, is_restored) VALUES ("
        "(SELECT file_hash FROM UniquePhotos WHERE photo_id = ? ORDER BY rowid DESC LIMIT 1), ?, ?, 0)",
        (photo_id, photo_id, utc_now())))


def test_a_deleted_cover_gives_way_to_the_first_photo(impl, ctx):
    first = albums.list_album_photos(ctx, 2, page_size=1)["items"][0]["photo_id"]
    assert albums.set_album_cover(ctx, 2, 5)["photo_id"] == 5
    assert runtime.db().query_one("SELECT cover_photo_id FROM Albums WHERE id = 2")[0] == 5
    _delete(5)
    assert albums.get_album_cover(ctx, 2)["photo_id"] == first


def test_the_choice_is_audited_and_setting_it_again_records_nothing(impl, ctx):
    count = lambda: runtime.db().query_one(  # noqa: E731
        "SELECT COUNT(*) FROM ChangeLog WHERE target_type = 'album' AND target_id = '2' AND field = 'cover_photo_id'")[0]
    albums.set_album_cover(ctx, 2, 3)
    assert count() == 1
    albums.set_album_cover(ctx, 2, 3)
    assert count() == 1
    albums.set_album_cover(ctx, 2, None)
    assert count() == 2


def test_a_protected_album_still_takes_a_cover(impl, ctx):
    albums.set_album_protected(ctx, 2, True)
    assert albums.set_album_cover(ctx, 2, 6)["photo_id"] == 6


def test_schema_6_gains_the_cover_column(tmp_path):
    path = tmp_path / "v6.db"
    create_database(path).close()
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE Albums DROP COLUMN cover_photo_id")
    con.execute("PRAGMA user_version = 6")
    con.execute("UPDATE DatabaseMetadata SET schema_version = 6")
    con.commit()
    con.close()
    db = open_database(path)
    try:
        assert db.query_one("PRAGMA user_version")[0] == SCHEMA_VERSION >= 7
        assert db.query_one("SELECT schema_version FROM DatabaseMetadata")[0] == SCHEMA_VERSION
        assert "cover_photo_id" in {r[1] for r in db.query("PRAGMA table_info(Albums)")}
    finally:
        db.close()
