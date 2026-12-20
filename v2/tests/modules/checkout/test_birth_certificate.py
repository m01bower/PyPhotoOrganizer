"""An exported copy's birth certificate, and what an import makes of it (CC-080). Every module real, real
imports of made-up photos.

- Exported edited, imported again into the same library: filed with its photo as an exported copy, no new photo.
- Exported original (byte for byte): skipped as an exact copy, no new photo. Changed in another program, it is
  still known: the archive file itself names its photo and this library (CC-084).
- Edited in another program after export: filed with its photo and offered as a new version; keeping it puts
  it in as the photo's file by the check-in path and takes the turn drawn into it off the photo.
- Certificate removed, or from another library: matched as any other file (a new photo here).
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PIL import Image

from core.checkout import service as checkout
from core.contracts.context import RequestContext
from core.copies import service as copies
from core.edits import service as edits
from core.imports import service as imports
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed for a real import")
PRIVATE = "XMP-pyphoto"


@pytest.fixture
def ctx():
    return RequestContext.new("test")


@pytest.fixture
def photo(tmp_path, ctx):
    """One photo imported from a card and turned right in the app (so its export is drawn)."""
    real_import.start(tmp_path)
    try:
        make_photo(tmp_path / "card" / "IMG_0001.jpg", size=(400, 300))
        pid = real_import.run(ctx, tmp_path / "card")["IMG_0001.jpg"]
        yield pid
    finally:
        runtime.stop_engine()


def _export(ctx, pid: int, folder: Path, **kw) -> Path:
    job = checkout.start_export(ctx, [pid], str(folder), **kw)
    assert runtime.jobs().wait(job) == "succeeded"
    assert runtime.engine().jobs.get_job(ctx, job)["result"]["failed"] == []
    return next(p for p in folder.iterdir() if p.suffix.lower() == ".jpg")


def _import(ctx, tmp_path: Path, name: str, *files: Path) -> list:
    """Import these files from a folder of their own; their ImportStaging rows."""
    folder = tmp_path / name
    folder.mkdir()
    for f in files:
        shutil.copyfile(f, folder / f.name)
    rid = imports.add_import_source(ctx, str(folder), name=name, kind="card")["root_id"]
    assert runtime.jobs().wait(imports.start_import(ctx, {"sources": [{"root_id": rid}]}), timeout=120) == "succeeded"
    return runtime.db().query("SELECT * FROM ImportStaging WHERE source_root_id = ? ORDER BY id", (rid,))


def _photos() -> int:
    return runtime.db().query_one("SELECT COUNT(*) FROM PhotoIds")[0]


def _library_id() -> str:
    return runtime.db().query_one("SELECT library_id FROM DatabaseMetadata WHERE id = 1")[0]


def _certificate(path: Path) -> dict:
    tags = exiftool.read_tags([path])[0]
    return {k.split(":", 1)[1]: v for k, v in tags.items() if k.startswith(PRIVATE + ":")}


def _kind(ctx, file_id: int):
    found = copies.run_find_exported_copies(ctx, [file_id])
    return found[0]["kind"] if found else None


def _edit_outside(copy: Path, dest: Path, keep_certificate: bool = True) -> Path:
    """Another program changes the picture; it keeps the XMP it found (most do)."""
    cert = _certificate(copy)
    with Image.open(copy) as img:
        img.load()
        img.transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(dest, "JPEG", exif=img.info.get("exif"), quality=90)
    if keep_certificate:
        exiftool.write_tags(dest, {f"{PRIVATE}:{k}": v for k, v in cert.items()})
    return dest


def test_an_exported_edited_copy_carries_its_certificate_and_comes_back_linked(photo, ctx, tmp_path):
    edits.update_orientation(ctx, [photo], 1)
    copy = _export(ctx, photo, tmp_path / "out")
    cert = _certificate(copy)
    assert int(cert["PhotoID"]) == photo and cert["LibraryID"] == _library_id() and cert["Exported"]
    before = _photos()
    rows = _import(ctx, tmp_path, "back", copy)
    assert [(r["photo_id"], r["status"]) for r in rows] == [(photo, "NotKept")]   # filed with its photo
    assert _photos() == before                                                       # never a new photo
    assert _kind(ctx, rows[0]["id"]) == "exported_copy"
    files = imports.list_import_files(ctx, rows[0]["session_id"])["items"]
    assert [(f["exported"], f["already_in_archive"]) for f in files] == [("exported_copy", True)]
    group = copies.get_copy_group(ctx, photo)
    assert [m["exported"] for m in group["members"] if m["file_id"] == rows[0]["id"]] == ["exported_copy"]


def test_an_exported_original_is_skipped_as_an_exact_copy(photo, ctx, tmp_path):
    copy = _export(ctx, photo, tmp_path / "out", mode="original", picture="original")
    cert = _certificate(copy)                                         # byte for byte: what the archive file says
    assert (int(cert["PhotoID"]), cert["LibraryID"]) == (photo, _library_id()) and "Exported" not in cert
    before = _photos()
    rows = _import(ctx, tmp_path, "back", copy)
    assert [(r["photo_id"], r["status"]) for r in rows] == [(photo, "NotKept")]
    assert _photos() == before


@pytest.mark.parametrize("mode", ["original", "enriched"])
@pytest.mark.parametrize("review_first", [False, True])
def test_an_unedited_photo_exported_and_brightened_elsewhere_is_its_photo(photo, ctx, tmp_path, mode, review_first):
    """No backup was ever made and the photo has no edits of its own, so an Original export is byte for byte."""
    from PIL import ImageEnhance
    from core.settings import service as settings
    if review_first:
        settings.set_feature(ctx, "review_before_archive", True)
    copy = _export(ctx, photo, tmp_path / "out", mode=mode, picture="original")
    bright = tmp_path / "bright.jpg"
    with Image.open(copy) as img:
        img.load()
        ImageEnhance.Brightness(img).enhance(1.4).save(bright, "JPEG", quality=90, exif=img.info["exif"],
                                                       xmp=img.info["xmp"])
    before = _photos()
    folder = tmp_path / "back"
    folder.mkdir()
    shutil.copyfile(bright, folder / "bright.jpg")
    rid = imports.add_import_source(ctx, str(folder), name="back", kind="card")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "review_first": review_first}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    row = runtime.db().query_one("SELECT * FROM ImportStaging WHERE source_root_id = ?", (rid,))
    assert (row["photo_id"], row["status"]) == (photo, "NotKept") and _photos() == before
    assert _kind(ctx, row["id"]) == "edited_elsewhere"
    assert runtime.db().query_one("SELECT COUNT(*) FROM SimilarGroupMembers")[0] == 0
    assert checkout.approve_new_version(ctx, [row["id"]]) == {"changed": 1, "failed": []}
    assert _kind(ctx, row["id"]) == "new_version"


def test_a_copy_whose_certificate_is_in_its_notes_file_is_its_photo(ctx, tmp_path):
    """A photo imported with an .xmp: an Enriched export updates the .xmp, which carries the certificate."""
    from tests.photo_factory import make_sidecar
    real_import.start(tmp_path)
    try:
        made = make_photo(tmp_path / "card" / "IMG_0002.jpg", size=(400, 300))
        make_sidecar(made, "xmp", **{"XMP-dc:Title": "Garden"})
        pid = real_import.run(ctx, tmp_path / "card")["IMG_0002.jpg"]
        out = tmp_path / "out"
        copy = _export(ctx, pid, out, mode="enriched", picture="original")
        side = next(p for p in out.iterdir() if p.suffix == ".xmp")
        assert _certificate(side)["LibraryID"] == _library_id()
        changed = _edit_outside(copy, tmp_path / copy.name, keep_certificate=False)     # only the .xmp says it
        assert "PhotoID" not in _certificate(changed)
        rows = _import(ctx, tmp_path, "back", changed, side)
        rows = [r for r in rows if r["original_filename"] == copy.name]
        assert [(r["photo_id"], r["status"]) for r in rows] == [(pid, "NotKept")]
        assert _kind(ctx, rows[0]["id"]) == "edited_elsewhere"
    finally:
        runtime.stop_engine()


def test_a_copy_edited_elsewhere_is_offered_and_kept_as_a_new_version(photo, ctx, tmp_path):
    edits.update_orientation(ctx, [photo], 1)
    copy = _export(ctx, photo, tmp_path / "out")
    changed = _edit_outside(copy, tmp_path / "IMG_0001_edited.jpg")
    before = _photos()
    rows = _import(ctx, tmp_path, "back", changed)
    assert [(r["photo_id"], r["status"]) for r in rows] == [(photo, "NotKept")]
    assert _photos() == before
    fid = rows[0]["id"]
    assert _kind(ctx, fid) == "edited_elsewhere"
    assert checkout.approve_new_version(ctx, [fid]) == {"changed": 1, "failed": []}
    new = runtime.db().query_one("SELECT revision_reason FROM UniquePhotos WHERE file_hash = ?",
                                 (rows[0]["file_hash"],))
    assert new["revision_reason"] == "check_in"                     # the check-in revision path
    flag = runtime.db().query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (photo,))[0]
    assert (flag or 1) == 1                                          # the turn drawn into it is off the photo
    assert _kind(ctx, fid) == "new_version"
    again = checkout.approve_new_version(ctx, [fid])
    assert again["changed"] == 0 and again["failed"][0]["code"] == "CONFLICT"


def test_without_its_certificate_a_copy_is_matched_as_any_other(photo, ctx, tmp_path):
    edits.update_orientation(ctx, [photo], 1)
    copy = _export(ctx, photo, tmp_path / "out")
    stripped = _edit_outside(copy, tmp_path / "stripped.jpg", keep_certificate=False)
    before = _photos()
    rows = _import(ctx, tmp_path, "back", stripped)
    assert rows[0]["photo_id"] != photo and _photos() == before + 1    # "if they removed that tag, it's on them"
    assert _kind(ctx, rows[0]["id"]) is None


def test_a_certificate_from_another_library_is_ignored(photo, ctx, tmp_path):
    edits.update_orientation(ctx, [photo], 1)
    copy = _export(ctx, photo, tmp_path / "out")
    exiftool.write_tags(copy, {f"{PRIVATE}:LibraryID": "another-library"})
    before = _photos()
    rows = _import(ctx, tmp_path, "back", copy)
    assert rows[0]["photo_id"] != photo and _photos() == before + 1
    assert _kind(ctx, rows[0]["id"]) is None
