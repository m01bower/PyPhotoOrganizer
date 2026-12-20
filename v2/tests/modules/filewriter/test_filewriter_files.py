"""C6 Write to files against real files: photos made by tests/photo_factory.py under a
temporary archive root, written by the real module, read back with ExifTool."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.db.connection import utc_now
from core.filewriter import _job
from core.filewriter import service as fw
from core.jobs import service as jobs
from core.shared import exiftool, fakes, runtime, storage
from tests.photo_factory import make_photo, make_video

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")

MODULES = {p.parent.name for p in Path(runtime.__file__).parents[1].glob("*/service.py")}


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def archive(tmp_path):
    """A real filewriter (and jobs) over a fresh database; every other module is a stand-in."""
    fakes.reset()
    db = create_database(tmp_path / "fw.db")
    runtime.start_engine(db, standins=MODULES - {"filewriter", "jobs"})
    roots = {}
    for kind in ("archive", "source"):
        folder = tmp_path / kind
        folder.mkdir()
        roots[kind] = db.write(lambda c, k=kind: c.execute(
            "INSERT INTO StorageRoots (kind, name, created_timestamp) VALUES (?, ?, ?)", (k, k, utc_now())).lastrowid)
        db.write(lambda c, k=kind, f=folder: c.execute(
            "INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
            (roots[k], storage.machine_id(), str(f))))
    yield db, tmp_path, roots
    runtime.stop_engine()
    exiftool.close()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _add(db, tmp_path, roots, rel: str, *, root: str = "archive", media_kind: str = "photo",
         taken_local: str | None = None, offset: str | None = None) -> int:
    """Record a file already under the root as an archived photo."""
    path = tmp_path / root / rel
    h = _sha(path)

    def ins(c):
        pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)", (h, utc_now())).lastrowid
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, root_id) "
                  "VALUES (?, ?, ?, ?, ?, ?)", (h, path.stat().st_size, path.name, rel, pid, roots[root]))
        c.execute("INSERT INTO PhotoFields (photo_id, media_kind, taken_local, taken_utc_offset) VALUES (?, ?, ?, ?)",
                  (pid, media_kind, taken_local, offset))
        return pid
    return db.write(ins)


def _tag(db, pid: int, path: str, origin: str = "operator", album_id: int | None = None) -> None:
    db.write(lambda c: c.execute(
        "INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, album_id, added_timestamp) VALUES (?, ?, ?, ?, ?, ?)",
        (pid, path.split("|")[-1], path, origin, album_id, utc_now())))


def _marks(db, pid: int, rating: int, label: str | None = None) -> None:
    db.write(lambda c: c.execute(
        "INSERT INTO PhotoMarks (photo_id, rating, color_label, changed_timestamp) VALUES (?, ?, ?, ?)",
        (pid, rating, label, utc_now())))


def _changed(db, pid: int, field: str, old, new) -> None:
    """The change history of a person's change made behind the services' back here."""
    from core.shared import audit_route
    db.write(lambda c: audit_route.record_change(RequestContext.new("screen"), c, "photo", pid, field, old, new))


def _read(path: Path) -> dict:
    """Read tags back (the shared ExifTool always knows the private XMP section)."""
    [tags] = exiftool.read_tags([path])
    return tags


def _last_job(ctx) -> int:
    return fw.list_write_runs(ctx)["items"][0]["job_id"]


def _finish(ctx, job_id) -> dict:
    assert runtime.jobs().wait(job_id) == "succeeded"
    return jobs.get_job(ctx, job_id)["result"]


def test_rating_tags_date_and_private_section_are_written(archive, ctx):
    db, tmp, roots = archive
    make_photo(tmp / "archive/2019/06/14/a.jpg", taken="2001-01-01 00:00:00")
    pid = _add(db, tmp, roots, "2019/06/14/a.jpg", taken_local="2019-06-14T10:30:00", offset="+02:00")
    old_hash = db.query_one("SELECT file_hash FROM UniquePhotos WHERE photo_id = ?", (pid,))[0]
    album = db.write(lambda c: c.execute("INSERT INTO Albums (album_name, created_timestamp) VALUES ('My Homes', ?)",
                                         (utc_now(),)).lastrowid)
    _tag(db, pid, "Trips|Italy|Venice")
    _tag(db, pid, "Albums|My Homes|Spain", origin="album", album_id=album)
    _marks(db, pid, 4, "Red")
    db.write(lambda c: c.execute("INSERT INTO PhotoFolders (photo_id, folder_path, is_original, added_timestamp) "
                                 "VALUES (?, 'D:/Cards/2019 Tuscany', 1, ?)", (pid, utc_now())))
    db.write(lambda c: c.execute("INSERT INTO PhotoEdits (photo_id, position, kind, params, request_id, "
                                 "created_timestamp) VALUES (?, 1, 'crop', '{\"x\":1}', 'r', ?)", (pid, utc_now())))
    db.write(lambda c: c.execute("INSERT INTO PhotoGPS (photo_id, latitude, longitude, precision, status, method, "
                                 "created_timestamp) VALUES (?, -33.5, 151.25, 'operator', 'approved', 'operator', ?)",
                                 (pid, utc_now())))
    assert fw.run_queue_writes(ctx, [pid], ["date", "photo_id", "original_folder", "edits", "place"]) == \
        {"changed": 1, "failed": []}
    s = fw.get_pending_writes_summary(ctx)
    assert s["photos"] == 1 and {"tags", "albums", "rating", "colour_label", "date", "gps"} <= set(s["by_kind"])

    # the small change started the write job at once
    [run] = fw.list_write_runs(ctx)["items"]
    result = _finish(ctx, run["job_id"])
    assert result["changed"] == 1 and result["failed"] == []

    t = _read(tmp / "archive/2019/06/14/a.jpg")
    assert t["XMP-xmp:Rating"] == 4 and t["XMP-xmp:Label"] == "Red"
    assert sorted(t["XMP-lr:HierarchicalSubject"]) == ["Albums|My Homes|Spain", "Trips|Italy|Venice"]
    assert set(t["XMP-dc:Subject"]) == {"Trips", "Italy", "Venice", "My Homes", "Spain"}
    assert set(t["IPTC:Keywords"]) == set(t["XMP-dc:Subject"])
    assert t["ExifIFD:DateTimeOriginal"] == "2019:06:14 10:30:00" and t["ExifIFD:OffsetTimeOriginal"] == "+02:00"
    assert t["XMP-photoshop:DateCreated"] == "2019:06:14 10:30:00+02:00" and t["IPTC:DateCreated"] == "2019:06:14"
    assert t["XMP-pyphoto:PhotoID"] == pid and t["XMP-pyphoto:OriginalFolder"] == "D:/Cards/2019 Tuscany"
    assert t["XMP-pyphoto:AlbumIDs"] == album and t["XMP-pyphoto:AlbumPaths"] == "Albums|My Homes|Spain"
    assert json.loads(t["XMP-pyphoto:Edits"]) == [{"kind": "crop", "params": {"x": 1}}]
    assert t["GPS:GPSLatitude"] == 33.5 and t["GPS:GPSLatitudeRef"] == "S"
    assert t["XMP-pyphoto:PositionMethod"] == "operator"

    # nothing waits any more; the new hash is a tag_write revision and the old row has no file
    assert fw.get_pending_writes_summary(ctx)["photos"] == 0
    assert db.query_one("SELECT COUNT(*) FROM PhotoTags WHERE written_to_file = 0")[0] == 0
    new = db.query_one("SELECT * FROM UniquePhotos WHERE revised_photo = ?", (old_hash,))
    assert new["file_hash"] == _sha(tmp / "archive/2019/06/14/a.jpg") and new["revision_reason"] == "tag_write"
    assert new["relative_path"] == "2019/06/14/a.jpg" and new["photo_id"] == pid
    assert db.query_one("SELECT root_id FROM UniquePhotos WHERE file_hash = ?", (old_hash,))[0] is None
    audit = {r["field"]: r for r in db.query("SELECT * FROM ChangeLog WHERE target_id = ?", (str(pid),))}
    assert json.loads(audit["file_hash"]["old_value"]) == old_hash and audit["file_hash"]["job_id"] == run["job_id"]
    log = db.query_one("SELECT * FROM MarkWriteJobs WHERE job_id = ?", (run["job_id"],))
    assert (log["files_total"], log["files_written"], log["errors"], log["status"]) == (1, 1, 0, "succeeded")
    assert log["finished"]

    # a later change makes it pending again; a second write finds the newest revision
    db.write(lambda c: c.execute("UPDATE PhotoMarks SET rating = 2, color_label = NULL, written_to_file = 0, "
                                 "changed_timestamp = ? WHERE photo_id = ?", (utc_now(), pid)))
    _changed(db, pid, "colour_label", "Red", None)
    _finish(ctx, fw.start_write_to_files(ctx, {"kind": "pending"}))
    t = _read(tmp / "archive/2019/06/14/a.jpg")
    assert t["XMP-xmp:Rating"] == 2 and "XMP-xmp:Label" not in t and t["XMP-pyphoto:PhotoID"] == pid
    assert db.query_one("SELECT COUNT(*) FROM UniquePhotos WHERE photo_id = ? AND root_id IS NOT NULL", (pid,))[0] == 1


def test_partial_date_clears_exif_and_keeps_precision(archive, ctx):
    db, tmp, roots = archive
    make_photo(tmp / "archive/1987/06/00/scan.jpg", taken="2001-01-01 00:00:00")
    pid = _add(db, tmp, roots, "1987/06/00/scan.jpg", taken_local="1987-06")
    fw.run_queue_writes(ctx, [pid], ["date"])
    _finish(ctx, _last_job(ctx))
    t = _read(tmp / "archive/1987/06/00/scan.jpg")
    assert "ExifIFD:DateTimeOriginal" not in t
    assert t["XMP-photoshop:DateCreated"] == "1987:06" and t["IPTC:DateCreated"] == "1987:06:00"


def test_video_gets_sidecar_and_waits_for_the_batch_job(archive, ctx):
    db, tmp, roots = archive
    video = make_video(tmp / "archive/2020/01/01/clip.avi")
    before = _sha(video)
    pid = _add(db, tmp, roots, "2020/01/01/clip.avi", media_kind="video")
    _tag(db, pid, "Family|Anna")
    assert fw.run_queue_writes(ctx, [pid], ["tags"])["changed"] == 1
    assert fw.list_write_runs(ctx)["items"] == []          # videos never write at once
    assert fw.preview_write_to_files(ctx, {"kind": "pending"}) == \
        {"files": 1, "videos": 1, "sidecars": 1, "by_kind": {"tags": 1}}
    result = _finish(ctx, fw.start_write_to_files(ctx, {"kind": "pending"}))
    assert result["changed"] == 1
    t = _read(video.with_suffix(".xmp"))
    assert t["XMP-lr:HierarchicalSubject"] == "Family|Anna" and t["XMP-pyphoto:PhotoID"] == pid
    assert _sha(video) == before                               # the video itself is untouched
    assert db.query_one("SELECT COUNT(*) FROM UniquePhotos WHERE photo_id = ?", (pid,))[0] == 1


def test_failed_file_is_reported_and_the_batch_goes_on(archive, ctx):
    db, tmp, roots = archive
    good = [make_photo(tmp / f"archive/2019/06/14/{n}.jpg") for n in ("a", "c")]
    bad = tmp / "archive/2019/06/14/b.jpg"
    bad.write_bytes(b"not an image at all")
    ids = [_add(db, tmp, roots, f"2019/06/14/{n}.jpg") for n in ("a", "b", "c")]
    for pid in ids:
        _marks(db, pid, 3)
    result = _finish(ctx, fw.start_write_to_files(ctx, {"kind": "photo_ids", "photo_ids": ids}))
    assert result["changed"] == 2
    assert [(f["id"], f["code"]) for f in result["failed"]] == [(ids[1], "EXTERNAL_FAILED")]
    assert all(_read(p)["XMP-xmp:Rating"] == 3 for p in good)
    assert [p["photo_id"] for p in fw.list_pending_writes(ctx)["items"]] == [ids[1]]
    [err] = fw.list_write_errors(ctx, _last_job(ctx))["items"]
    assert err["photo_id"] == ids[1] and err["file_name"] == "b.jpg" and err["reason"]
    run = fw.list_write_runs(ctx)["items"][0]
    assert (run["files_total"], run["files_written"], run["errors"]) == (3, 2, 1)


def test_a_source_file_is_never_written(archive, ctx):
    db, tmp, roots = archive
    src = make_photo(tmp / "source/card/a.jpg")
    before = _sha(src)
    pid = _add(db, tmp, roots, "card/a.jpg", root="source")
    _marks(db, pid, 5)
    result = _finish(ctx, fw.start_write_to_files(ctx, {"kind": "pending"}))
    assert result["changed"] == 0 and result["failed"][0]["code"] == "CONFLICT"
    assert _sha(src) == before


def test_queue_rules_limit_and_conflict(archive, ctx):
    db, tmp, roots = archive
    for n in "ab":
        make_photo(tmp / f"archive/x/{n}.jpg")
    ids = [_add(db, tmp, roots, f"x/{n}.jpg") for n in "ab"]
    r = fw.run_queue_writes(ctx, [ids[0], 999], ["orientation"])
    assert r["changed"] == 1 and r["failed"][0]["id"] == 999 and r["failed"][0]["code"] == "NOT_FOUND"
    _finish(ctx, _last_job(ctx))
    with pytest.raises(ServiceError) as e:
        fw.run_queue_writes(ctx, ids, ["stars"])
    assert e.value.code is ErrorCode.INVALID_INPUT

    # over the immediate-write limit: stays pending for the batch job
    db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET filter_defaults = ? WHERE id = 1",
                                 (json.dumps({"immediate_write_limit": 1}),)))
    fw.run_queue_writes(ctx, ids, ["title", "caption"])
    assert len(fw.list_write_runs(ctx)["items"]) == 1
    page = fw.list_pending_writes(ctx, page_size=1)
    assert page["total"] == 2 and page["items"][0]["kinds"] == ["title_caption"] and page["next_cursor"]
    assert len(fw.list_pending_writes(ctx, cursor=page["next_cursor"], page_size=1)["items"]) == 1

    # a write job that is still active refuses another
    db.write(lambda c: c.execute("INSERT INTO Jobs (type, state, user_id, source, request_id, created_timestamp) "
                                 "VALUES ('write_to_files', 'running', 1, 'test', 'r', ?)", (utc_now(),)))
    with pytest.raises(ServiceError) as e:
        fw.start_write_to_files(ctx, {"kind": "pending"})
    assert e.value.code is ErrorCode.CONFLICT
    fw.run_queue_writes(ctx, ids[:1], ["date"])                 # waits quietly instead


def test_a_title_goes_to_xmp_iptc_and_windows_alike(archive, ctx):
    """CC-073: XMP-dc:Title is the master; saving a title writes the same text to IPTC Object Name and Windows'
    XPTitle, so every program shows one title. Clearing it clears all three."""
    db, tmp, roots = archive
    make_photo(tmp / "archive/2019/06/14/t.jpg", taken="2019-06-14 10:30:00",
               extra={"IPTC:ObjectName": "Old IPTC", "EXIF:XPTitle": "Old Windows"})
    pid = _add(db, tmp, roots, "2019/06/14/t.jpg", taken_local="2019-06-14T10:30:00")
    db.write(lambda c: c.execute("UPDATE PhotoFields SET title = 'Grandma''s 80th', caption = 'In the garden' "
                                 "WHERE photo_id = ?", (pid,)))
    fw.run_queue_writes(ctx, [pid], ["title", "caption"])
    _finish(ctx, _last_job(ctx))
    t = _read(tmp / "archive/2019/06/14/t.jpg")
    assert t["XMP-dc:Title"] == t["IPTC:ObjectName"] == t["IFD0:XPTitle"] == "Grandma's 80th"
    assert t["XMP-dc:Description"] == t["IPTC:Caption-Abstract"] == "In the garden"
    db.write(lambda c: c.execute("UPDATE PhotoFields SET title = NULL WHERE photo_id = ?", (pid,)))
    _changed(db, pid, "title", "Grandma's 80th", None)
    fw.run_queue_writes(ctx, [pid], ["title"])
    _finish(ctx, _last_job(ctx))
    t = _read(tmp / "archive/2019/06/14/t.jpg")
    assert not {"XMP-dc:Title", "IPTC:ObjectName", "IFD0:XPTitle"} & set(t)
