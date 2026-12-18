"""The Trash's "Marked to delete" count (list_red_x_photos) leaves out every photo in the delete vault, also one
whose vault record has no restored flag at all (NULL, as a carried-over 2.x record may have): the vault, the
filters and the grid all read NULL as "not restored", so the count must too."""
from __future__ import annotations

from core.db.connection import utc_now
from core.ratings import service as ratings


def test_a_vault_record_with_no_restored_flag_is_still_in_the_vault(lib, ctx):
    kept, gone = lib.photo("kept.jpg"), lib.photo("gone.jpg")
    ratings.toggle_red_x(ctx, [kept, gone])
    lib.db.write(lambda c: c.execute(
        "INSERT INTO DeletedFiles (file_hash, deletion_timestamp, photo_id, is_restored) "
        "SELECT file_hash, ?, photo_id, NULL FROM UniquePhotos WHERE photo_id = ?", (utc_now(), gone)))
    listed = ratings.list_red_x_photos(ctx)
    assert [p["photo_id"] for p in listed["photos"]["items"]] == [kept]
    assert listed["count"] == listed["photos"]["total"] == 1


def test_a_marked_photo_the_library_no_longer_shows_is_not_counted(lib, ctx):
    shown, rejected = lib.photo("shown.jpg"), lib.waiting_photo()
    assert ratings.toggle_red_x(ctx, [shown, rejected])["changed"] == 2   # marked while it waited, then rejected
    listed = ratings.list_red_x_photos(ctx)
    assert [p["photo_id"] for p in listed["photos"]["items"]] == [shown] and listed["count"] == 1
