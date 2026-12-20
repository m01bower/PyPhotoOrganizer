"""C5 with Review before archive on (staging, approve, reject), the name template, Rename archive
files and refiling after a date fix."""
from __future__ import annotations

import pytest

import core.ratings.service as ratings
from core.archive import service as archive
from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError
from core.jobs import service as jobs
from core.shared import runtime

from .conftest import sha


@pytest.fixture
def ctx():
    return RequestContext.new("test")


def _finish(ctx, job_id):
    assert runtime.jobs().wait(job_id) == "succeeded"
    return jobs.get_job(ctx, job_id)["result"]


def _staged_session(lib, ctx):
    sid = lib.session("2024-07-01_090000", review=True)
    day = lib.photo("IMG_1.JPG", seed="d")
    month = lib.photo("scan.jpg", seed="m", taken=None)
    s1, p1 = lib.stage(sid, day)
    s2, p2 = lib.stage(sid, month, date="1987-08", precision="month", level=3)
    while archive.run_file_step(ctx, sid)["remaining"]:
        pass
    return sid, (s1, p1, day), (s2, p2, month)


def test_review_on_stages_then_approve_files(lib, ctx):
    sid, (s1, p1, day), (s2, p2, month) = _staged_session(lib, ctx)
    for s in (s1, s2):
        assert lib.staging(s)["status"] == "Queued"
    staged = lib.staging(s1)["staging_relative_path"]
    assert staged == f"_Import/{sid}/2019/06/14/2019-06-14-100000.jpg" and sha(lib.path("disk_a", staged)) == sha(day)
    assert lib.db.query_one("SELECT COUNT(*) FROM UniquePhotos")[0] == 0          # not in the archive yet
    assert lib.db.query_one("SELECT COUNT(*) FROM PhotoFolders")[0] == 2

    imports = archive.list_waiting_imports(ctx)["items"]
    assert [(i["session_id"], i["waiting"], i["source_name"]) for i in imports] == [(sid, 2, "Card")]
    rows = archive.list_waiting_photos(ctx, sid)["items"]
    assert [r["date_folder"] for r in rows] == ["1987/08/00", "2019/06/14"]
    assert rows[0]["reason"] == "partial date" and rows[0]["photo"]["review_status"] == "Pending"
    assert rows[1]["new_file_name"] == "2019-06-14-100000.jpg" and rows[1]["photo"]["stage"] == "queued"
    page = archive.list_waiting_photos(ctx, sid, page_size=1)
    assert archive.list_waiting_photos(ctx, sid, cursor=page["next_cursor"])["items"][0]["photo"]["photo_id"] == p1

    result = _finish(ctx, archive.approve_waiting_photos(ctx, [p1, p2, 999_999]))
    assert result["changed"] == 2 and [(f["id"], f["code"]) for f in result["failed"]] == [(999_999, "NOT_FOUND")]
    assert lib.path("disk_a", "2019/06/14/2019-06-14-100000.jpg").is_file()
    assert lib.path("disk_a", "1987/08/00/1987-08-00-000000.jpg").is_file()
    assert not lib.path("disk_a", staged).exists()
    assert lib.staging(s1)["status"] == "Archived"
    assert lib.db.query_one("SELECT review_status FROM UnreliableDates WHERE photo_id = ?", (p2,))[0] == "Pending"
    assert archive.list_waiting_imports(ctx)["items"] == []
    again = _finish(ctx, archive.approve_waiting_photos(ctx, [p1]))
    assert again["changed"] == 0 and [f["code"] for f in again["failed"]] == ["CONFLICT"]
    changes = lib.db.query("SELECT field, new_value FROM ChangeLog WHERE target_type = 'photo' AND target_id = ?",
                           (str(p1),))
    assert ("stage", '"archived"') in [tuple(c) for c in changes]


def test_reject_records_red_x_and_vault(lib, ctx, monkeypatch):
    sid, (s1, p1, _), _ = _staged_session(lib, ctx)
    calls = []
    monkeypatch.setattr(ratings, "run_set_red_x", lambda ctx, ids, on: on and calls.append(("red_x", ids)))
    monkeypatch.setattr(ratings, "delete_red_x_photos",
                        lambda ctx, ids: calls.append(("vault", ids)) or {"changed": 1, "failed": []})
    assert _finish(ctx, archive.reject_waiting_photos(ctx, [p1])) == {"changed": 1, "failed": []}
    assert calls == [("red_x", [p1]), ("vault", [p1])]
    assert lib.staging(s1)["status"] == "Rejected"
    assert lib.db.query_one("SELECT relative_path FROM UniquePhotos WHERE photo_id = ?", (p1,))[0].startswith("_Import/")
    assert lib.db.query_one("SELECT COUNT(*) FROM UnreliableDates WHERE photo_id = ?", (p1,))[0] == 0


def test_approve_and_reject_need_photos(lib, ctx):
    for fn in (archive.approve_waiting_photos, archive.reject_waiting_photos):
        with pytest.raises(ServiceError) as e:
            fn(ctx, [])
        assert e.value.code == "INVALID_INPUT"
    with pytest.raises(ServiceError) as e:
        archive.list_waiting_photos(ctx, "nope")
    assert e.value.code == "NOT_FOUND"


def _archive_three(lib, ctx):
    sid = lib.session("s1")
    ids = []
    for name, date in [("a.jpg", "2019-06-14T10:00:00"), ("b.jpg", "2019-06-14T10:00:00"), ("c.jpg", "2019-06")]:
        ids.append(lib.stage(sid, lib.photo(name, seed=name), date=date,
                             precision="month" if len(date) == 7 else "time", level=1 if len(date) > 7 else 3)[1])
    while archive.run_file_step(ctx, sid)["remaining"]:
        pass
    return ids


def test_template_rules_and_preview(lib, ctx):
    ids = _archive_three(lib, ctx)
    assert archive.get_filename_template(ctx)["template"] == "{year}-{month}-{day}-{hour}{minute}{second}"
    for bad in ("", "{year}-{colour}", "{year", "photo", "{year}/{month}"):
        with pytest.raises(ServiceError) as e:
            archive.set_filename_template(ctx, bad)
        assert e.value.code == "INVALID_INPUT"
    names = [p["new_name"] for p in archive.preview_filename_template(ctx, "{year}-{month}_{original_name}", ids)]
    assert names == ["2019-06_a.jpg", "2019-06_b.jpg", "2019-06_c.jpg"]
    names = [p["new_name"] for p in archive.preview_filename_template(ctx, "{year}{month}", ids[:2] + [999])]
    assert names == ["201906.jpg", "201906-1.jpg"]
    archive.set_filename_template(ctx, "{year}{month}{day}")
    archive.set_filename_template(ctx, "{year}{month}{day}")                    # unchanged: no second record
    assert lib.db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE target_type = 'setting'")[0] == 1


def test_rename_archive_files_is_stable(lib, ctx):
    _archive_three(lib, ctx)
    archive.set_filename_template(ctx, "{day}_{original_name}")
    p = archive.preview_rename_archive_files(ctx)
    assert (p["files_to_rename"], p["files_unchanged"]) == (3, 0)
    result = _finish(ctx, archive.start_rename_archive_files(ctx))
    assert result == {"changed": 3, "failed": []}
    assert sorted(x.name for x in lib.path("disk_a", "2019/06/14").iterdir()) == ["14_a.jpg", "14_b.jpg"]
    assert lib.path("disk_a", "2019/06/00/00_c.jpg").is_file()
    assert archive.preview_rename_archive_files(ctx)["files_to_rename"] == 0
    assert lib.db.query_one("SELECT COUNT(*) FROM FileRenameHistory")[0] == 3
    # back to the default: a and b share a time and swap nothing, so the suffix follows photo order
    archive.set_filename_template(ctx, "{year}-{month}-{day}-{hour}{minute}{second}")
    _finish(ctx, archive.start_rename_archive_files(ctx))
    assert sorted(x.name for x in lib.path("disk_a", "2019/06/14").iterdir()) == \
        ["2019-06-14-100000-1.jpg", "2019-06-14-100000.jpg"]


def test_refile_after_a_date_fix(lib, ctx):
    ids = _archive_three(lib, ctx)
    month = ids[2]
    lib.db.write(lambda c: c.execute(          # C11 sets the approved date
        "UPDATE UniquePhotos SET create_datetime = '2019-06-20T08:30:00', date_precision = 'time' WHERE photo_id = ?",
        (month,)))
    result = archive.run_refile_photos(ctx, [month, ids[0], 424242])
    assert result["changed"] == 1 and [f["code"] for f in result["failed"]] == ["NOT_FOUND"]
    assert lib.path("disk_a", "2019/06/20/2019-06-20-083000.jpg").is_file()
    assert lib.db.query_one("SELECT relative_archive_path FROM UnreliableDates WHERE photo_id = ?", (month,))[0] == \
        "2019/06/20/2019-06-20-083000.jpg"


def test_waiting_photos_say_where_they_wait_and_which_album(lib, ctx):    # CC-008
    sid, (s1, p1, _day), (s2, p2, _month) = _staged_session(lib, ctx)
    src = lib.add_root("Grandma", kind="source", position=None)
    now = "2026-12-16T00:00:00Z"

    def link(c):  # type: ignore[no-untyped-def]
        top = c.execute("INSERT INTO Albums (album_name, created_timestamp) VALUES ('Grandma''s albums', ?)", (now,)).lastrowid
        sub = c.execute("INSERT INTO Albums (album_name, created_timestamp) VALUES ('Tuscany 1982', ?)", (now,)).lastrowid
        d = c.execute("INSERT INTO SourceDirectories (root_id, order_index, added_date, album_id) VALUES (?, 1, ?, ?)",
                      (src, now, top)).lastrowid
        c.execute("INSERT INTO SourceDirectorySubAlbums (source_directory_id, parent_album_id, sub_album_id, "
                  "relative_subdir_path, created_timestamp) VALUES (?, ?, ?, '1982/Tuscany', ?)", (d, top, sub, now))
        c.execute("UPDATE ImportSession SET source_directories = ? WHERE session_id = ?", (f"[{src}]", sid))
        c.execute("UPDATE ImportStaging SET source_relative_path = '1982/Tuscany/IMG_1.JPG' WHERE id = ?", (s1,))
        c.execute("UPDATE ImportStaging SET source_relative_path = 'loose/scan.jpg' WHERE id = ?", (s2,))
    lib.db.write(link)
    rows = {r["photo"]["photo_id"]: r for r in archive.list_waiting_photos(ctx, sid)["items"]}
    assert rows[p1]["album"] == "Grandma's albums › Tuscany 1982"
    assert rows[p2]["album"] == "Grandma's albums"
    assert rows[p1]["staged_in"] == f"_Import/{sid}/2019/06/14"
