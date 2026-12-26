"""L7 rules beyond the contract tests: audit rows, locations and volumes, space and years, paging,
and Move into standard layout on real files through the real archive module."""
from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.db.connection import utc_now
from core.jobs import service as jobs
from core.shared import fakes, runtime, storage as shared_storage
from core.storage import _layout, _roots
from core.storage import service as storage
from tests import photo_factory

ALL = {"albumexport", "albums", "audit", "checkout", "copies", "dates", "edits", "filewriter", "filters", "images",
       "imports", "merge", "migration", "places", "ratings", "review", "similar", "underwater", "utilities", "vault"}


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def db(tmp_path):
    fakes.reset()
    database = create_database(tmp_path / "storage.db")
    runtime.start_engine(database, standins=ALL)
    yield database
    runtime.stop_engine()


def _changes(db: Any, field: str | None = None) -> list[Any]:
    sql, args = "SELECT * FROM ChangeLog", []
    if field:
        sql, args = sql + " WHERE field = ?", [field]
    return db.query(sql + " ORDER BY id", args)


def _code(fn, *args):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args)
    return e.value.code


def test_create_and_update_are_audited_once(db, ctx):
    a = storage.create_storage_root(ctx, {"kind": "archive", "name": " Disk A "})
    assert a["name"] == "Disk A" and a["position"] == 1 and a["fill_limit_pct"] == 90
    created = _changes(db, "created")
    assert len(created) == 1 and created[0]["target_type"] == "storage_root"
    assert json.loads(created[0]["new_value"])["kind"] == "archive"
    storage.update_storage_root(ctx, a["root_id"], {"name": "Disk A", "fill_limit_pct": 90})   # nothing new
    assert len(_changes(db)) == 1
    storage.update_storage_root(ctx, a["root_id"], {"fill_limit_pct": 75, "status": "full"})
    assert {r["field"] for r in _changes(db)} == {"created", "fill_limit_pct", "status"}


def test_create_rules_for_kinds(db, ctx):
    assert _code(storage.create_storage_root, ctx, {"kind": "favourites", "name": "Fav"}) is ErrorCode.INVALID_INPUT
    vault = storage.create_storage_root(ctx, {"kind": "delete_vault", "name": "Vault"})
    assert vault["position"] is None and vault["fill_limit_pct"] is None
    assert _code(storage.update_storage_root, ctx, vault["root_id"], {"position": 2}) is ErrorCode.INVALID_INPUT
    assert _code(storage.update_storage_root, ctx, vault["root_id"], {"kind": "archive"}) is ErrorCode.INVALID_INPUT
    v1 = storage.create_storage_root(ctx, {"kind": "video", "name": "V1"})
    v3 = storage.create_storage_root(ctx, {"kind": "video", "name": "V3", "position": 3, "fill_limit_pct": 50})
    assert (v1["position"], v3["position"], v3["fill_limit_pct"]) == (1, 3, 50)
    assert storage.create_storage_root(ctx, {"kind": "video", "name": "V4"})["position"] == 4


def test_list_order_paging_space_and_years(db, ctx, tmp_path):
    backup = storage.create_storage_root(ctx, {"kind": "backup", "name": "Backup"})
    b = storage.create_storage_root(ctx, {"kind": "archive", "name": "B", "position": 2})
    a = storage.create_storage_root(ctx, {"kind": "archive", "name": "A", "position": 1})
    storage.set_root_location(ctx, a["root_id"], str(tmp_path))    # also makes the delete vault and prior revisions
    first = storage.list_storage_roots(ctx, page_size=2)
    assert [r["name"] for r in first["items"]] == ["A", "B"] and first["total"] == 5
    rest = storage.list_storage_roots(ctx, cursor=first["next_cursor"], page_size=3)
    assert [r["kind"] for r in rest["items"]] == ["prior_revision", "delete_vault", "backup"]
    assert rest["items"][2]["root_id"] == backup["root_id"] and rest["next_cursor"] == ""
    assert _code(storage.list_storage_roots, ctx, None, "rubbish!") is ErrorCode.INVALID_INPUT
    here = storage.get_storage_root(ctx, a["root_id"])
    assert here["used_bytes"] > 0 and here["free_bytes"] > 0
    assert storage.get_storage_root(ctx, b["root_id"])["free_bytes"] is None

    def photo(c: Any, year: str, n: int) -> None:
        pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?,?)",
                        (f"h{n}", utc_now())).lastrowid
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, create_year, relative_path, photo_id, "
                  "root_id) VALUES (?,1,'x.jpg',?,?,?,?)", (f"h{n}", year, f"{year}/x{n}.jpg", pid, a["root_id"]))
    db.write(lambda c: [photo(c, y, i) for i, y in enumerate(["1990", "2015", "0000"])])
    here = storage.get_storage_root(ctx, a["root_id"])
    assert (here["first_year"], here["last_year"]) == (1990, 2015)


def test_location_checks(db, ctx, tmp_path):
    rid = storage.create_storage_root(ctx, {"kind": "archive", "name": "A"})["root_id"]
    a_file = tmp_path / "file.txt"
    a_file.write_text("x")
    assert _code(storage.set_root_location, ctx, rid, str(a_file)) is ErrorCode.INVALID_INPUT
    assert _code(storage.set_root_location, ctx, rid, "\\\\nas\\photos") is ErrorCode.INVALID_INPUT
    assert _code(storage.set_root_location, ctx, rid, "//nas/photos") is ErrorCode.INVALID_INPUT
    assert _code(storage.set_root_location, ctx, rid, "") is ErrorCode.INVALID_INPUT
    r = storage.set_root_location(ctx, rid, str(tmp_path) + "/./")
    assert r["located_here"] and shared_storage.root_location(db, rid) == tmp_path
    storage.set_root_location(ctx, rid, str(tmp_path))                 # the same folder again: no change
    mine = lambda: [c for c in _changes(db, "location") if c["target_id"] == str(rid)]  # noqa: E731
    assert len(mine()) == 1
    other = tmp_path / "other"
    other.mkdir()
    storage.set_root_location(ctx, rid, str(other))
    assert len(mine()) == 2 and shared_storage.root_location(db, rid) == other


def test_location_on_another_volume_is_refused(db, ctx, tmp_path, monkeypatch):
    rid = storage.create_storage_root(ctx, {"kind": "archive", "name": "A"})["root_id"]
    monkeypatch.setattr(_roots, "volume_of", lambda path: ("PHOTOS", "1234-ABCD"))
    storage.set_root_location(ctx, rid, str(tmp_path))
    row = db.query_one("SELECT volume_label, volume_serial FROM StorageRoots WHERE id = ?", (rid,))
    assert tuple(row) == ("PHOTOS", "1234-ABCD")                         # first seen: recorded
    assert storage.get_storage_root(ctx, rid)["volume_label"] == "PHOTOS"
    monkeypatch.setattr(_roots, "volume_of", lambda path: ("PHOTOS", "9999-0000"))
    assert _code(storage.set_root_location, ctx, rid, str(tmp_path)) is ErrorCode.INVALID_INPUT
    monkeypatch.setattr(_roots, "volume_of", lambda path: ("RENAMED", "1234-ABCD"))
    storage.set_root_location(ctx, rid, str(tmp_path))                 # same serial, new label: same disk
    monkeypatch.setattr(_roots, "volume_of", lambda path: (None, None))
    storage.set_root_location(ctx, rid, str(tmp_path))                 # nothing known here: accepted


def test_missing_locations_skip_retired_roots(db, ctx, tmp_path):
    a = storage.create_storage_root(ctx, {"kind": "archive", "name": "A"})
    b = storage.create_storage_root(ctx, {"kind": "archive", "name": "B"})
    storage.update_storage_root(ctx, b["root_id"], {"status": "retired"})
    assert [r["root_id"] for r in storage.list_missing_root_locations(ctx)["items"]] == [a["root_id"]]
    storage.set_root_location(ctx, a["root_id"], str(tmp_path))
    assert storage.list_missing_root_locations(ctx)["items"] == []


def test_videos_setting_is_audited(db, ctx):
    assert _code(storage.set_videos_on_own_disks, ctx, True) is ErrorCode.PRECONDITION_FAILED
    storage.create_storage_root(ctx, {"kind": "video", "name": "V"})
    assert storage.set_videos_on_own_disks(ctx, True) is True
    storage.set_videos_on_own_disks(ctx, True)
    rows = _changes(db, "videos_on_own_disks")
    assert len(rows) == 1 and rows[0]["target_type"] == "setting"
    assert _code(storage.set_videos_on_own_disks, ctx, 1) is ErrorCode.INVALID_INPUT


# -- Move into standard layout -------------------------------------------------------------


def _archived(db: Any, rid: int, rel: str, taken: str | None, precision: str | None, root_dir: Any) -> int:
    path = photo_factory.make_photo(root_dir / rel, taken=None, size=(80, 60), seed=rel)
    h = hashlib.sha256(path.read_bytes()).hexdigest()

    def add(c: Any) -> int:
        pid = int(c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?,?)",
                            (h, utc_now())).lastrowid)
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, create_datetime, relative_path, "
                  "photo_id, root_id, date_precision) VALUES (?,?,?,?,?,?,?,?)",
                  (h, path.stat().st_size, rel.rpartition("/")[2], taken, rel, pid, rid, precision))
        return pid
    return db.write(add)


@pytest.fixture
def old_archive(db, ctx, tmp_path):
    db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = '[]' WHERE id = 1"))  # keep names
    disk = tmp_path / "disk"
    disk.mkdir()
    rid = storage.create_storage_root(ctx, {"kind": "archive", "name": "A"})["root_id"]
    storage.set_root_location(ctx, rid, str(disk))
    ids = {
        "moved": _archived(db, rid, "2019/06-June/14/IMG_1.jpg", "2019-06-14T10:00:00", "time", disk),
        "month": _archived(db, rid, "1987/08-August/scan.jpg", "1987-08", "month", disk),
        "in_place": _archived(db, rid, "2020/01/02/IMG_2.jpg", "2020-01-02T08:00:00", "time", disk),
        "clash": _archived(db, rid, "2019/06-June/14b/IMG_1.jpg", "2019-06-14T11:00:00", "time", disk),
    }
    return rid, disk, ids


def test_preview_lists_files_outside_their_number_folder(old_archive, ctx):
    rid, _, ids = old_archive
    p = storage.preview_move_into_standard_layout(ctx)
    assert (p["files_to_move"], p["files_in_place"], p["roots"]) == (3, 1, [rid])
    by_id = {s["photo_id"]: s for s in p["sample"]}
    assert by_id[ids["moved"]]["old_folder"] == "2019/06-June/14" and by_id[ids["moved"]]["new_folder"] == "2019/06/14"
    assert by_id[ids["month"]]["new_folder"] == "1987/08/00"


def test_month_layout_uses_year_month_folders():
    assert _layout.number_folder("2019:06:14 10:00:00", None, "{YYYY}/{MM}") == "2019/06"
    assert _layout.number_folder("2019-06-14", "year", None) == "2019/00/00"
    assert _layout.number_folder(None, None, "{YYYY}/{MM}/{DD}") == "0000/00/00"
    # CC-101: every layout Settings › General offers, and own patterns, as filing gives them
    assert _layout.number_folder("2015-03-14 09:26:53", "time", "{YYYY}/{MM}-{month_sname}/{DD}") == "2015/03-Mar/14"
    assert _layout.number_folder("2015-03-14 09:26:53", "time", "{YYYY}") == "2015"
    assert _layout.number_folder("2015-03-14 09:26:53", "time", "{YYYY}/{month_name}") == "2015/March"
    assert _layout.number_folder("2015-03-14", "month", "{YYYY}/{month_name}") == "2015/March"
    assert _layout.number_folder("2015-03-14", "year", "{YYYY}/{month_name}") == "2015/00"


def test_move_moves_within_the_disk_never_overwriting(old_archive, ctx, db):
    rid, disk, ids = old_archive
    job_id = storage.start_move_into_standard_layout(ctx)
    assert runtime.jobs().wait(job_id) == "succeeded"
    result = jobs.get_job(ctx, job_id)["result"]
    assert result["changed"] == 3 and result["failed"] == []
    rels = {r["photo_id"]: r["relative_path"] for r in db.query("SELECT photo_id, relative_path FROM UniquePhotos")}
    assert rels[ids["moved"]] == "2019/06/14/IMG_1.jpg" and rels[ids["clash"]] == "2019/06/14/IMG_1-1.jpg"
    assert rels[ids["month"]] == "1987/08/00/scan.jpg" and rels[ids["in_place"]] == "2020/01/02/IMG_2.jpg"
    assert all((disk / r).is_file() for r in rels.values())
    assert not (disk / "2019/06-June/14/IMG_1.jpg").exists()
    moves = db.query("SELECT * FROM ChangeLog WHERE field = 'relative_path' AND job_id = ?", (job_id,))
    assert len(moves) == 3                                   # each move recorded against the run
    assert storage.preview_move_into_standard_layout(ctx)["files_to_move"] == 0


def test_move_needs_every_disk_located_and_one_run_at_a_time(old_archive, ctx, db):
    rid, _, _ = old_archive
    db.write(lambda c: c.execute("DELETE FROM RootLocations WHERE root_id = ?", (rid,)))
    assert _code(storage.start_move_into_standard_layout, ctx) is ErrorCode.PRECONDITION_FAILED
    storage.set_root_location(ctx, rid, str(old_archive[1]))
    _layout.register(runtime.jobs())
    db.write(lambda c: c.execute("INSERT INTO Jobs (type, state, params, priority, user_id, source, request_id, "
                                 "created_timestamp) VALUES (?, 'paused', '{}', 'low', ?, 'test', 'r', ?)",
                                 (_layout.JOB_TYPE, ctx.user_id, utc_now())))
    assert _code(storage.start_move_into_standard_layout, ctx) is ErrorCode.CONFLICT


def test_undo_checks_the_job(db, ctx):
    assert _code(storage.undo_move_into_standard_layout, ctx, 999_999) is ErrorCode.NOT_FOUND
    other = db.write(lambda c: c.execute(
        "INSERT INTO Jobs (type, state, params, priority, user_id, source, request_id, created_timestamp) "
        "VALUES ('test', 'succeeded', '{}', 'low', ?, 'test', 'r', ?)", (ctx.user_id, utc_now())).lastrowid)
    assert _code(storage.undo_move_into_standard_layout, ctx, other) is ErrorCode.CONFLICT


def test_undo_puts_each_file_back_in_its_folder(old_archive, ctx, db):
    rid, disk, ids = old_archive
    before = {r["photo_id"]: r["relative_path"] for r in db.query("SELECT photo_id, relative_path FROM UniquePhotos")}
    job_id = storage.start_move_into_standard_layout(ctx)
    assert runtime.jobs().wait(job_id) == "succeeded"
    undo = storage.undo_move_into_standard_layout(ctx, job_id)
    assert runtime.jobs().wait(undo) == "succeeded"
    assert jobs.get_job(ctx, undo)["result"] == {"changed": 3, "failed": []}
    after = {r["photo_id"]: r["relative_path"] for r in db.query("SELECT photo_id, relative_path FROM UniquePhotos")}
    assert {p: r for p, r in after.items() if p != ids["clash"]} == {p: r for p, r in before.items() if p != ids["clash"]}
    assert after[ids["clash"]] == "2019/06-June/14b/IMG_1-1.jpg"          # a pure folder move keeps the new name
    assert all((disk / r).is_file() for r in after.values())
    assert len(db.query("SELECT 1 FROM ChangeLog WHERE field = 'relative_path' AND job_id = ?", (undo,))) == 3
    assert _code(storage.undo_move_into_standard_layout, ctx, job_id) is ErrorCode.CONFLICT
