"""Check my library (CC-079), every module real, on a real import of made-up files.

- A library with nothing wrong is "All good" in every part.
- Your changes are in the files: an accepted date that never queued a file write (as before CC-068) is
  found, Fix it writes it, and the next check is clean; a file that lost its tags is found and Fix it
  writes them again.
- Nothing missing, nothing extra: a file gone, and a file in the vault the library does not know.
- A disk that is not connected is said once; none of its files is called missing.
- The check changes nothing but what Fix it writes.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.dates import service as dates
from core.ratings import service as ratings
from core.review import service as review
from core.settings import service as settings
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed for a real import")


@pytest.fixture
def ctx():
    return RequestContext.new("test")


@pytest.fixture
def lib(tmp_path, ctx):
    real_import.start(tmp_path)
    settings.set_feature(ctx, "write_into_files", True)
    card = tmp_path / "card"
    for i in range(4):
        make_photo(card / f"IMG_{i:04d}.jpg", taken=f"2019-06-1{i} 10:00:00")
    make_photo(card / "scan.jpg", taken=None)
    ids = real_import.run(ctx, card)
    _write_everything(ctx)
    yield ids, tmp_path
    runtime.stop_engine()


def _write_everything(ctx) -> None:  # type: ignore[no-untyped-def]
    import core.filewriter.service as filewriter
    if filewriter.get_pending_writes_summary(ctx)["photos"]:
        try:
            job = filewriter.start_write_to_files(ctx, {"kind": "pending"})
        except ServiceError:
            job = runtime.db().query_one("SELECT id FROM Jobs WHERE type = 'write_to_files' ORDER BY id DESC")[0]
        runtime.jobs().wait(job, timeout=120)
    for row in runtime.db().query("SELECT id FROM Jobs WHERE type = 'write_to_files' AND state IN ('queued', 'running')"):
        runtime.jobs().wait(row[0], timeout=120)


def _check(ctx, checks=None) -> dict:  # type: ignore[no-untyped-def]
    job = dates.start_check_archive(ctx, checks)
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    result = runtime.jobs().get_job(ctx, job)["result"]
    result["job_id"] = job
    return result


def _kinds(result: dict) -> dict[str, dict]:
    return {f["kind"]: f for f in result["findings"]}


def _file(pid: int) -> Path:
    from core.shared import storage
    r = runtime.db().query_one("SELECT root_id, relative_path FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS "
                               "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash)", (pid,))
    return storage.resolve(runtime.db(), r[0], r[1])


def test_a_library_with_nothing_wrong_is_all_good(lib, ctx):
    result = _check(ctx)
    assert result["findings"] == [], result["findings"]
    outcomes = {line["check"]: line["outcome"] for line in result["checks"]}
    assert outcomes == {"files": "all_good", "in_files": "all_good", "live_photos": "all_good",
                        "complete": "all_good", "counts": "all_good"}
    assert result["all_good"] is True


def test_an_accepted_date_never_sent_to_the_file_is_found_and_fixed(lib, ctx):
    ids, _ = lib
    pid = ids["scan.jpg"]
    review.set_taken_date(ctx, [pid], {"value": "1987-07-04", "precision": "day"})
    # before CC-068 some accepted dates queued no write: take the queued write away
    runtime.db().write(lambda c: c.execute("DELETE FROM PendingFileWrites WHERE photo_id = ?", (pid,)))
    _write_everything(ctx)
    found = _kinds(_check(ctx, ["in_files"]))
    assert found["dates_not_sent"]["photo_ids"] == [pid]
    assert found["dates_not_sent"]["fix"]
    run = _check(ctx, ["in_files"])
    fixed = dates.start_library_fix(ctx, run["job_id"], "in_files:dates")
    assert fixed["done"] and fixed["job_id"]
    runtime.jobs().wait(fixed["job_id"], timeout=120)
    _write_everything(ctx)
    assert _check(ctx, ["in_files"])["findings"] == []
    tags = exiftool.read_tags([_file(pid)])[0]
    assert str(tags.get("XMP-photoshop:DateCreated", "")).startswith("1987:07:04")


def test_a_file_that_lost_its_tags_is_found_and_written_again(lib, ctx):
    ids, _ = lib
    pid = ids["IMG_0001.jpg"]
    ratings.add_tags(ctx, [pid], ["Family|Anna"])
    _write_everything(ctx)
    assert "Anna" in exiftool.read_tags([_file(pid)])[0].get("XMP-dc:Subject", [])
    exiftool.write_tags(_file(pid), {"XMP-dc:Subject": None, "IPTC:Keywords": None, "XMP-lr:HierarchicalSubject": None})
    run = _check(ctx, ["in_files"])
    assert _kinds(run)["file_tags_differs"]["photo_ids"] == [pid]
    fixed = dates.start_library_fix(ctx, run["job_id"], "in_files:file_tags")
    runtime.jobs().wait(fixed["job_id"], timeout=120)
    _write_everything(ctx)
    assert "Anna" in exiftool.read_tags([_file(pid)])[0].get("XMP-dc:Subject", [])


def test_a_nested_tag_the_file_holds_is_not_missing(lib, ctx):      # CC-091
    """Another program may write "Places|Italy|Rome" and no flat word beside it: the file has the tag."""
    ids, _ = lib
    pid = ids["IMG_0002.jpg"]
    ratings.add_tags(ctx, [pid], ["Places|Italy|Rome"])
    _write_everything(ctx)
    exiftool.write_tags(_file(pid), {"XMP-dc:Subject": None, "IPTC:Keywords": None})
    assert exiftool.read_tags([_file(pid)])[0].get("XMP-lr:HierarchicalSubject")
    assert "file_tags_differs" not in _kinds(_check(ctx, ["in_files"]))


def test_a_missing_file_and_a_file_the_library_does_not_know(lib, ctx):
    ids, tmp_path = lib
    gone = ids["IMG_0002.jpg"]
    _file(gone).unlink()
    stray = tmp_path / "archive" / "2019" / "stray.jpg"
    make_photo(stray)
    (tmp_path / "archive" / "Thumbs.db").write_bytes(b"x")          # junk other programs leave is not a finding
    result = _check(ctx, ["complete"])
    found = _kinds(result)
    assert set(found) == {"missing_files", "extra_files"}
    assert found["missing_files"]["photo_ids"] == [gone] and found["missing_files"]["fix"] is None
    assert found["extra_files"]["examples"] == ["Archive/2019/stray.jpg"]
    assert "import" in found["extra_files"]["what_to_do"]
    with pytest.raises(ServiceError) as e:
        dates.start_library_fix(ctx, result["job_id"], "missing_files")
    assert e.value.code is ErrorCode.PRECONDITION_FAILED


def test_a_disk_that_is_not_connected_is_said_once(lib, ctx):
    _, tmp_path = lib
    shutil.move(tmp_path / "archive", tmp_path / "unplugged")
    result = _check(ctx)
    found = _kinds(result)
    assert set(found) == {"disk_not_connected"}, found
    assert found["disk_not_connected"]["count"] == 5
    assert "isn't connected" in found["disk_not_connected"]["title"]
    assert result["missing"] == 0 and result["failed"] == [] and result["unreachable"] == 5


def test_the_check_only_looks(lib, ctx):
    ids, _ = lib
    before = {pid: _file(pid).read_bytes() for pid in ids.values()}
    rows = runtime.db().query("SELECT * FROM UniquePhotos ORDER BY file_hash")
    _check(ctx)
    assert {pid: _file(pid).read_bytes() for pid in ids.values()} == before
    assert [tuple(r) for r in runtime.db().query("SELECT * FROM UniquePhotos ORDER BY file_hash")] == \
        [tuple(r) for r in rows]


def test_choosing_no_check_is_refused(lib, ctx):
    for bad in ([], ["everything"]):
        with pytest.raises(ServiceError) as e:
            dates.start_check_archive(ctx, bad)  # type: ignore[arg-type]
        assert e.value.code is ErrorCode.INVALID_INPUT
