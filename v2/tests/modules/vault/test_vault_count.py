"""The Trash's "In the vault" count and list: one line a photo. A photo with two open vault records (two copies
deleted in 2.x that became one photo) was listed and counted twice, while Restore and Erase act on it once."""
from __future__ import annotations

from core.db.connection import utc_now
from core.vault import service as vault
from tests.modules.vault.test_vault import ctx, db  # noqa: F401  (the fixtures)


def test_a_photo_with_two_open_records_is_one_line(db, ctx):  # noqa: F811
    before = vault.list_deleted_photos(ctx)
    old = db.query_one("SELECT * FROM DeletedFiles WHERE photo_id = 9001 ORDER BY id LIMIT 1")
    db.write(lambda c: c.execute(
        "INSERT INTO DeletedFiles (file_hash, deletion_timestamp, deletion_reason, photo_id, is_restored, "
        "relative_vault_path, vault_root_id) VALUES (?, ?, 'other', 9001, 0, 'older-copy.jpg', ?)",
        (old["file_hash"], "2001-01-01T00:00:00", old["vault_root_id"])))
    after = vault.list_deleted_photos(ctx)
    ids = [r["photo"]["photo_id"] for r in after["items"]]
    assert sorted(ids) == sorted(r["photo"]["photo_id"] for r in before["items"]) and len(ids) == len(set(ids))
    assert after["total"] == before["total"] == len(ids)
    newest = db.query_one("SELECT MAX(id) FROM DeletedFiles WHERE photo_id = 9001")[0]
    assert next(r for r in after["items"] if r["photo"]["photo_id"] == 9001)["deleted_id"] == newest


def test_paging_counts_photos_too(db, ctx):  # noqa: F811
    total = vault.list_deleted_photos(ctx)["total"]
    seen, cursor = [], None
    while True:
        page = vault.list_deleted_photos(ctx, cursor=cursor, page_size=1)
        seen += [r["photo"]["photo_id"] for r in page["items"]]
        assert page["total"] == total
        if not page["next_cursor"]:
            break
        cursor = page["next_cursor"]
    assert len(seen) == total
