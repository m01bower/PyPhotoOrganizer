"""CC-053: filters.list_edited_photos names the same photos PhotoSummary.is_edited marks (CC-040), whatever their
stage, so screens whose photos come from another module (albums, similar, Trash) show the same Edited badge."""
from __future__ import annotations

from core.db.connection import utc_now
import core.edits.service as edits
from core.filters import service as filters
from core.shared import runtime
from tests.modules.filters.test_edited_badge import add  # noqa: F401  (the fixture)


def test_names_turned_and_instructed_photos_in_order_given(add, ctx):  # noqa: F811
    turned, plain, instructed = add(1), add(2, flag=3), add(3, flag=8)   # different files
    edits.update_orientation(ctx, [turned], 1)
    runtime.db().write(lambda c: c.execute(
        "INSERT INTO PhotoEdits (photo_id, position, kind, params, request_id, created_timestamp) "
        "VALUES (?, 1, 'brightness', '{\"amount\": 10}', 'r', ?)", (instructed, utc_now())))
    got = filters.list_edited_photos(ctx, [instructed, plain, turned, instructed, 404])
    assert got == [instructed, turned]
    for pid in (turned, plain, instructed):
        assert (pid in got) is filters.get_photo(ctx, pid)["summary"]["is_edited"]


def test_a_photo_in_the_delete_vault_is_still_named(add, ctx):  # noqa: F811
    pid = add(4)
    edits.update_orientation(ctx, [pid], 1)
    runtime.db().write(lambda c: c.execute(
        "INSERT INTO DeletedFiles (file_hash, deletion_timestamp, photo_id, is_restored) "
        "SELECT file_hash, ?, photo_id, 0 FROM UniquePhotos WHERE photo_id = ?", (utc_now(), pid)))
    assert filters.list_photos(ctx, None)["total"] == 0            # gone from every grid
    assert filters.list_edited_photos(ctx, [pid]) == [pid]          # yet Trash shows its badge
