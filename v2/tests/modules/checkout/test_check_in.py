"""L5 check-in: each outcome, what waits for review, and approve and reject."""
from __future__ import annotations

from PIL import Image

from core.checkout import service as checkout
from core.db.connection import utc_now
from core.shared import exiftool, runtime
from tests.modules.checkout.conftest import sha
from tests.photo_factory import make_sidecar


def _wait(ctx, job_id):
    runtime.jobs().wait(job_id)
    return runtime.engine().jobs.get_job(ctx, job_id)["result"]


def _check_out(ctx, lib, tmp_path, pid, **kw):
    _wait(ctx, checkout.start_export(ctx, [pid], str(tmp_path / "out"), check_out=True, **kw))
    co = checkout.list_check_outs(ctx, photo_id=pid)["items"][0]
    path = tmp_path / "out" / lib.db.query_one("SELECT relative_path FROM CheckOuts WHERE id = ?",
                                               (co["check_out_id"],))[0]
    return co["check_out_id"], path


def _check_in(ctx, cid):
    result = _wait(ctx, checkout.start_check_in(ctx, [cid]))
    return result, checkout.get_check_out(ctx, cid)


def test_an_untouched_copy_closes_the_check_out(lib, ctx, tmp_path):
    pid = lib.photo()
    lib.rating(pid, 3)
    cid, _ = _check_out(ctx, lib, tmp_path, pid)
    result, co = _check_in(ctx, cid)
    assert result == {"changed": 1, "failed": []}
    assert co["status"] == "Returned unchanged" and co["outcome"] == "unchanged" and co["checked_in"]
    again = _wait(ctx, checkout.start_check_in(ctx, [cid]))
    assert again["failed"][0]["code"] == "CONFLICT"


def test_edit_settings_only_are_kept_as_a_new_sidecar_version(lib, ctx, tmp_path):
    pid = lib.photo("IMG_1.CR2", data=b"raw bytes" * 100)
    side = make_sidecar(tmp_path / "IMG_1.CR2", "xmp")
    lib.sidecar(pid, "IMG_1.xmp", content=side.read_bytes())
    cid, raw = _check_out(ctx, lib, tmp_path, pid)
    exiftool.write_tags(raw.with_suffix(".xmp"), {"XMP-crs:Exposure2012": "+1.00"})
    _, co = _check_in(ctx, cid)
    assert co["status"] == "Accepted" and co["outcome"] == "edit_settings_only" and co["changes"] == 0
    kinds = [r[0] for r in lib.db.query("SELECT version_kind FROM Sidecars WHERE photo_id = ? ORDER BY id", (pid,))]
    assert kinds == ["original", "exported", "checked_in"]
    assert lib.calls == []


def test_a_new_value_where_the_archive_had_none_goes_straight_in(lib, ctx, tmp_path):
    pid = lib.photo()
    cid, copy = _check_out(ctx, lib, tmp_path, pid)
    exiftool.write_tags(copy, {"XMP-xmp:Rating": 4, "XMP-lr:HierarchicalSubject": ["Trips|Italy"]})
    _, co = _check_in(ctx, cid)
    assert co["status"] == "Accepted" and co["outcome"] == "metadata_changed" and not co["has_conflict"]
    assert sorted(lib.calls) == [("add_tags", [pid], ["Trips|Italy"]), ("rating", [pid], 4)]
    fields = {c["field"]: (c["old"], c["new"]) for c in checkout.list_check_in_changes(ctx, cid)["items"]}
    assert fields == {"Rating": (None, "4"), "Keywords": (None, "Trips|Italy")}


def test_a_value_that_disagrees_with_the_archive_waits_for_approval(lib, ctx, tmp_path):
    pid = lib.photo(taken="2013-07-20T10:00:00")
    cid, copy = _check_out(ctx, lib, tmp_path, pid)
    exiftool.write_tags(copy, {"XMP-exif:DateTimeOriginal": "2014:07:20 10:00:00",
                               "XMP-photoshop:DateCreated": "2014:07:20 10:00:00",
                               "XMP-xmp:CreateDate": "2014:07:20 10:00:00",
                               "ExifIFD:DateTimeOriginal": "2014:07:20 10:00:00"})
    _, co = _check_in(ctx, cid)
    assert co["status"] == "In review" and co["has_conflict"] and co["outcome"] == "metadata_changed"
    assert checkout.list_check_in_changes(ctx, cid)["items"] == [
        {"field": "Date", "old": "2013-07-20", "new": "2014-07-20", "conflict": True}]
    assert lib.calls == []
    assert checkout.approve_check_in(ctx, [cid]) == {"changed": 1, "failed": []}
    assert lib.calls == [("date", [pid], {"value": "2014-07-20", "precision": "day"})]
    assert checkout.get_check_out(ctx, cid)["status"] == "Accepted"


def test_reject_keeps_the_archive_values(lib, ctx, tmp_path):
    pid = lib.photo()
    lib.rating(pid, 5)
    cid, copy = _check_out(ctx, lib, tmp_path, pid)
    exiftool.write_tags(copy, {"XMP-xmp:Rating": 1})
    _check_in(ctx, cid)
    assert checkout.reject_check_in(ctx, [cid, 999]) == {
        "changed": 1, "failed": [{"id": 999, "code": "NOT_FOUND", "reason": "check-out not found"}]}
    assert checkout.get_check_out(ctx, cid)["status"] == "Returned changed" and lib.calls == []


def test_review_before_archive_holds_every_change(lib, ctx, tmp_path):
    lib.review_before_archive()
    pid = lib.photo()
    cid, copy = _check_out(ctx, lib, tmp_path, pid)
    exiftool.write_tags(copy, {"XMP-xmp:Rating": 2})
    _, co = _check_in(ctx, cid)
    assert co["status"] == "In review" and not co["has_conflict"] and lib.calls == []


def test_an_edited_picture_waits_and_approving_files_it_as_a_revision(lib, ctx, tmp_path, monkeypatch):
    from core.archive import standin as archive
    revisions = []
    monkeypatch.setattr(archive, "run_add_revision",
                        lambda ctx, pid, root, rel, reason: revisions.append((pid, root, rel, reason)) or "h")
    pid = lib.photo()
    cid, copy = _check_out(ctx, lib, tmp_path, pid)
    with Image.open(copy) as img:
        img.load()
        exif = img.info.get("exif")
        img.transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(copy, "JPEG", exif=exif)
    _, co = _check_in(ctx, cid)
    assert co["status"] == "In review" and co["outcome"] == "pixels_changed"
    assert checkout.approve_check_in(ctx, [cid]) == {"changed": 1, "failed": []}
    row = lib.db.query_one("SELECT root_id, relative_path, status FROM CheckOuts WHERE id = ?", (cid,))
    assert revisions == [(pid, row["root_id"], row["relative_path"], "check_in")] and row["status"] == "Accepted"


def test_the_archive_picture_changing_while_out_is_a_conflict(lib, ctx, tmp_path):
    pid = lib.photo()
    old = lib.db.query_one("SELECT * FROM UniquePhotos WHERE photo_id = ?", (pid,))
    cid, _ = _check_out(ctx, lib, tmp_path, pid)
    lib.sql("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, root_id, "
            "revised_photo, revision_reason, revision_timestamp) VALUES ('new', 1, 'x', ?, ?, 1, ?, 'rotation', ?)",
            (old["relative_path"], pid, old["file_hash"], utc_now()))
    exiftool.write_tags(next((tmp_path / "out").iterdir()), {"XMP-xmp:Rating": 3})
    _, co = _check_in(ctx, cid)
    assert co["outcome"] == "conflict" and co["status"] == "In review" and co["has_conflict"]


def test_a_missing_copy_cannot_be_checked_in(lib, ctx, tmp_path):
    pid = lib.photo()
    cid, copy = _check_out(ctx, lib, tmp_path, pid)
    copy.unlink()
    result, co = _check_in(ctx, cid)
    assert result["failed"][0]["code"] == "EXTERNAL_FAILED" and co["status"] == "Out"


def test_another_picture_in_its_place_is_not_checked_in(lib, ctx, tmp_path):
    a, b = lib.photo("a.jpg", seed="a"), lib.photo("b.jpg", seed="b")
    cid, copy = _check_out(ctx, lib, tmp_path, a)
    _check_out(ctx, lib, tmp_path, b)
    copy.write_bytes((tmp_path / "out" / "b.jpg").read_bytes())
    result, _ = _check_in(ctx, cid)
    assert result["failed"][0]["code"] == "EXTERNAL_FAILED"
    assert sha(lib.file(a)) != sha(copy)


def test_lists_page_newest_first(lib, ctx, tmp_path):
    ids = [lib.photo(f"p{i}.jpg", seed=str(i)) for i in range(3)]
    _wait(ctx, checkout.start_export(ctx, ids, str(tmp_path / "out"), check_out=True))
    first = checkout.list_check_outs(ctx, page_size=2)
    second = checkout.list_check_outs(ctx, cursor=first["next_cursor"], page_size=2)
    assert [c["photo"]["photo_id"] for c in first["items"] + second["items"]] == ids[::-1]
    assert first["total"] == 3 and second["next_cursor"] == ""
    log = checkout.list_export_log(ctx, page_size=1)
    assert log["total"] == 3 and log["items"][0]["photo_id"] == ids[-1]
