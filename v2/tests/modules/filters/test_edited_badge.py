"""CC-040: the grid's "has edits" (PhotoSummary.is_edited) agrees with images.run_get_edit_state (CC-029).
A photo only turned in the app is edited; the camera's own orientation flag is not; a turn undone is not.
Real filters, edits and images over real files on an archive disk in the test's folder."""
from __future__ import annotations

import hashlib

import pytest

import core.edits.service as edits
import core.images.service as images
from core.db import create_database
from core.db.connection import utc_now
from core.filters import service as filters
from core.shared import fakes, runtime, storage
from tests.modules.filters import library as lib
from tests.modules.filters.test_engine import flt, rule
from tests.modules.images.edited_photo import write_photo


@pytest.fixture
def add(tmp_path):
    """Files a real JPEG stored with the given orientation flag; PhotoFields carries the same flag, as imported."""
    fakes.reset()
    db = create_database(tmp_path / "edited.db")
    runtime.start_engine(db, standins={"albums"})
    root = tmp_path / "archive"
    root_id = db.write(lambda c: c.execute("INSERT INTO StorageRoots (kind, name, created_timestamp) "
                                           "VALUES ('archive', 'Archive', ?)", (utc_now(),)).lastrowid)
    db.write(lambda c: c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                                 (root_id, storage.machine_id(), str(root))))

    def photo(pid: int, flag: int = 1) -> int:
        name = f"IMG_{pid:05d}.jpg"
        path = write_photo(root / "2019" / name, flag=flag)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()

        def write(c):  # type: ignore[no-untyped-def]
            lib.add_photo(c, pid, taken="2019-06-14T10:00:00", file_name=name)
            c.execute("UPDATE UniquePhotos SET file_hash = ?, relative_path = ?, root_id = ? WHERE photo_id = ?",
                      (digest, f"2019/{name}", root_id, pid))
            c.execute("UPDATE PhotoFields SET orientation = ? WHERE photo_id = ?", (flag, pid))
        db.write(write)
        return pid
    yield photo
    runtime.stop_engine()


def _edited(ctx, pid: int) -> bool:  # type: ignore[no-untyped-def]
    one = filters.get_photo(ctx, pid)["summary"]["is_edited"]
    listed = filters.list_photos(ctx, flt(rule("photo_ids", photo_ids=[pid])))["items"]
    assert [p["is_edited"] for p in listed] == [one]
    assert one == (images.run_get_edit_state(ctx, pid) != "")
    return one


def test_a_turn_alone_is_an_edit(add, ctx):
    pid = add(1)
    assert _edited(ctx, pid) is False
    assert edits.update_orientation(ctx, [pid], 1)["failed"] == []
    assert _edited(ctx, pid) is True


def test_the_cameras_own_flag_is_not_an_edit(add, ctx):
    assert _edited(ctx, add(2, flag=6)) is False


def test_a_turn_undone_is_not_an_edit(add, ctx):
    pid = add(3, flag=6)
    edits.update_orientation(ctx, [pid], 1)
    assert _edited(ctx, pid) is True
    edits.update_orientation(ctx, [pid], 3)                # turned back to the camera's flag
    assert _edited(ctx, pid) is False


def test_an_instruction_is_still_an_edit(add, ctx):
    pid = add(4)
    edits.update_orientation(ctx, [pid], 2)
    edits.update_orientation(ctx, [pid], 2)                # turned all the way round: no turn left
    assert _edited(ctx, pid) is False
    runtime.db().write(lambda c: c.execute(
        "INSERT INTO PhotoEdits (photo_id, position, kind, params, request_id, created_timestamp) "
        "VALUES (?, 1, 'brightness', '{\"amount\": 10}', 'r', ?)", (pid, utc_now())))
    assert _edited(ctx, pid) is True


def test_a_turned_photo_whose_file_is_gone_is_still_listed(add, ctx):
    pid = add(5)
    edits.update_orientation(ctx, [pid], 1)
    runtime.db().write(lambda c: c.execute("DELETE FROM RootLocations"))
    assert filters.get_photo(ctx, pid)["summary"]["is_edited"] is False
