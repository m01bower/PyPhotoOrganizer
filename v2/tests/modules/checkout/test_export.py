"""L5 export: what goes out, in which file, and that the archive file is never touched."""
from __future__ import annotations

import pytest
from PIL import Image

from core.checkout import service as checkout
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import exiftool, runtime
from tests.modules.checkout.conftest import sha
from tests.photo_factory import make_sidecar

RAW_BYTES = b"II*\x00fake raw picture data" * 50


def _export(ctx, lib, ids, folder, **kw):
    job = runtime.jobs()
    job_id = checkout.start_export(ctx, ids, str(folder), **kw)
    job.wait(job_id)
    return runtime.engine().jobs.get_job(ctx, job_id)["result"]


def _tags(path):
    return exiftool.read_tags([path])[0]


def test_enriched_jpeg_gets_the_approved_values_and_the_archive_file_is_untouched(lib, ctx, tmp_path):
    pid = lib.photo(taken="2019-06-15T09:30:00", tags=None)
    lib.tag(pid, "Trips|Italy")
    lib.rating(pid, 4)
    lib.gps(pid, 43.318, 11.331)
    before = sha(lib.file(pid))
    result = _export(ctx, lib, [pid], tmp_path / "Lightroom out", check_out=True)
    assert result["changed"] == 1 and result["failed"] == [] and result["files"] == 1
    copy = tmp_path / "Lightroom out" / "2019-06-14_10-00-00.jpg"
    t = _tags(copy)
    assert t["ExifIFD:DateTimeOriginal"] == "2019:06:15 09:30:00"
    assert t["XMP-lr:HierarchicalSubject"] == "Trips|Italy" and t["XMP-dc:Subject"] == ["Trips", "Italy"]
    assert t["XMP-xmp:Rating"] == 4 and abs(t["XMP-exif:GPSLatitude"] - 43.318) < 1e-4
    assert t["XMP-xmpMM:DocumentID"].startswith("xmp.did:pyphoto-")
    assert sha(lib.file(pid)) == before
    co = checkout.list_check_outs(ctx)["items"][0]
    assert co["status"] == "Out" and co["destination_name"] == "Lightroom out" and co["photo"]["photo_id"] == pid
    log = checkout.list_export_log(ctx, photo_id=pid)["items"][0]
    assert log["file_hash"] == before and log["mode"] == "enriched"
    root = lib.db.query_one("SELECT kind, name FROM StorageRoots WHERE kind = 'export'")
    assert tuple(root) == ("export", "Lightroom out")


def test_a_date_waiting_for_review_goes_out_as_imported(lib, ctx, tmp_path):
    pid = lib.photo(taken="2020-01-01T00:00:00")
    lib.sql("INSERT INTO UnreliableDates (file_hash, source_path, photo_id, review_status) "
            "SELECT file_hash, 'x', photo_id, 'Pending' FROM UniquePhotos WHERE photo_id = ?", (pid,))
    preview = checkout.preview_export(ctx, [pid])
    assert any("waiting for review" in w for w in preview["sample"][0]["warnings"])
    _export(ctx, lib, [pid], tmp_path / "out")
    assert _tags(tmp_path / "out" / "2019-06-14_10-00-00.jpg")["ExifIFD:DateTimeOriginal"] == "2019:06:14 10:00:00"


def test_raw_is_never_written_its_sidecars_follow_its_name(lib, ctx, tmp_path):
    pid = lib.photo("2019-06-14_10-00-00.CR2", data=RAW_BYTES, original_name="IMG_1234.CR2")
    lib.tag(pid, "Family")
    side = make_sidecar(tmp_path / "IMG_1234.CR2", "xmp", **{"XMP-crs:Exposure2012": "+0.50"})
    lib.sidecar(pid, "IMG_1234.xmp", content=side.read_bytes())
    lib.sidecar(pid, "IMG_1234.CR2.aae", "aae", b"<plist>apple</plist>")
    lib.sidecar(pid, "IMG_1234.CR2.json", "takeout_json", b"{}")
    checkout.set_sidecar_formats(ctx, ["xmp", "aae"])
    item = checkout.preview_export(ctx, [pid])["sample"][0]
    assert item["image_action"] == "copy_raw_untouched"
    assert {s["name"]: s["action"] for s in item["sidecars"]} == {
        "2019-06-14_10-00-00.xmp": "updated", "2019-06-14_10-00-00.CR2.aae": "copied_unchanged",
        "IMG_1234.CR2.json": "not_exported"}
    result = _export(ctx, lib, [pid], tmp_path / "out")
    assert result["files"] == 3
    out = tmp_path / "out"
    assert (out / "2019-06-14_10-00-00.CR2").read_bytes() == RAW_BYTES
    assert (out / "2019-06-14_10-00-00.CR2.aae").read_bytes() == b"<plist>apple</plist>"
    assert not (out / "IMG_1234.CR2.json").exists()
    t = _tags(out / "2019-06-14_10-00-00.xmp")
    assert t["XMP-dc:Subject"] == "Family" and t["XMP-crs:Exposure2012"] == "+0.50"   # edit settings left alone
    kinds = [r[0] for r in lib.db.query("SELECT kind FROM Sidecars WHERE version_kind = 'exported' ORDER BY kind")]
    assert kinds == ["aae", "xmp"]


def test_raw_without_a_sidecar_gets_a_companion_xmp(lib, ctx, tmp_path):
    pid = lib.photo("IMG_9.NEF", data=RAW_BYTES)
    lib.rating(pid, 2)
    item = checkout.preview_export(ctx, [pid])["sample"][0]
    assert item["sidecars"] == [{"name": "IMG_9.xmp", "action": "companion_xmp"}]
    _export(ctx, lib, [pid], tmp_path / "out")
    assert _tags(tmp_path / "out" / "IMG_9.xmp")["XMP-xmp:Rating"] == 2


def test_a_raw_files_birth_certificate_is_in_its_companion_xmp(lib, ctx, tmp_path):
    """CC-080: the RAW file goes out untouched; the photo, the library and the export time go in the .xmp beside it."""
    pid = lib.photo("IMG_9.NEF", data=RAW_BYTES)
    _export(ctx, lib, [pid], tmp_path / "out")
    assert sha(tmp_path / "out" / "IMG_9.NEF") == sha(lib.file(pid))
    t = _tags(tmp_path / "out" / "IMG_9.xmp")
    assert t["XMP-pyphoto:PhotoID"] == pid and t["XMP-pyphoto:LibraryID"] and t["XMP-pyphoto:Exported"]
    row = lib.db.query_one("SELECT timestamp FROM ExportLog WHERE photo_id = ?", (pid,))
    assert t["XMP-pyphoto:Exported"] == row["timestamp"]


def test_original_mode_writes_nothing_into_any_file(lib, ctx, tmp_path):
    pid = lib.photo()
    lib.rating(pid, 5)
    lib.sidecar(pid, "2019-06-14_10-00-00.xmp", content=b"<x:xmpmeta>as imported</x:xmpmeta>")
    _export(ctx, lib, [pid], tmp_path / "out", mode="original")
    assert sha(tmp_path / "out" / "2019-06-14_10-00-00.jpg") == sha(lib.file(pid))
    assert (tmp_path / "out" / "2019-06-14_10-00-00.xmp").read_bytes() == b"<x:xmpmeta>as imported</x:xmpmeta>"


def test_straightening_is_applied_to_the_copy_only(lib, ctx, tmp_path):
    pid = lib.photo()
    lib.straighten(pid, 5)
    before = sha(lib.file(pid))
    assert checkout.preview_export(ctx, [pid])["sample"][0]["image_action"] == "copy_edited"
    _export(ctx, lib, [pid], tmp_path / "out")
    copy = tmp_path / "out" / "2019-06-14_10-00-00.jpg"
    with Image.open(copy) as a, Image.open(lib.file(pid)) as b:
        assert a.size != b.size and abs(a.size[0] / a.size[1] - b.size[0] / b.size[1]) < 0.05
    assert sha(lib.file(pid)) == before and _tags(copy)["ExifIFD:DateTimeOriginal"]


def test_a_second_export_never_overwrites_the_first(lib, ctx, tmp_path):
    pid = lib.photo()
    _export(ctx, lib, [pid], tmp_path / "out", check_out=True)
    _export(ctx, lib, [pid], tmp_path / "out", check_out=True)
    assert (tmp_path / "out" / "2019-06-14_10-00-00 (2).jpg").exists()
    assert lib.db.query_one("SELECT COUNT(*) FROM StorageRoots WHERE kind = 'export'")[0] == 1
    paths = [r[0] for r in lib.db.query("SELECT relative_path FROM CheckOuts ORDER BY id")]
    assert paths == ["2019-06-14_10-00-00.jpg", "2019-06-14_10-00-00 (2).jpg"]


def test_a_missing_archive_file_fails_that_photo_only(lib, ctx, tmp_path):
    gone, ok = lib.photo("gone.jpg"), lib.photo()
    lib.file(gone).unlink()
    result = _export(ctx, lib, [gone, ok, 777], tmp_path / "out")
    assert result["changed"] == 1
    assert {f["id"]: f["code"] for f in result["failed"]} == {gone: "EXTERNAL_FAILED", 777: "NOT_FOUND"}
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["2019-06-14_10-00-00.jpg"]


def test_a_folder_that_cannot_be_written_is_refused(lib, ctx, tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        with pytest.raises(ServiceError) as e:
            checkout.start_export(ctx, [1], str(locked))
        assert e.value.code is ErrorCode.EXTERNAL_FAILED
    finally:
        locked.chmod(0o700)


def test_sidecar_formats_are_kept_and_audited(lib, ctx):
    assert checkout.get_sidecar_formats(ctx) == ["xmp"]
    checkout.set_sidecar_formats(ctx, ["aae", "xmp", "aae"])
    assert checkout.get_sidecar_formats(ctx) == ["aae", "xmp"]
    checkout.set_sidecar_formats(ctx, ["aae", "xmp"])           # the same again is not a change
    assert lib.db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE field = 'sidecar_formats'")[0] == 1
