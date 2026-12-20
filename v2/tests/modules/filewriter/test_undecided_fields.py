"""CC-089: the writer never takes out, blanks or changes a field the person did not decide. One file with every field
the writer knows; each kind of change is queued alone, with nothing in the library for any other field."""
from __future__ import annotations

import pytest

from core.filewriter import service as fw
from core.jobs import service as jobs
from core.shared import exiftool
from tests.modules.filewriter.test_filewriter_files import _add, _changed, _marks, archive, ctx  # noqa: F401
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")

OWN = {"EXIF:DateTimeOriginal": "2019:06:14 10:00:00", "EXIF:OffsetTimeOriginal": "+02:00",
       "XMP-xmp:Rating": 4, "XMP-xmp:Label": "To Print", "XMP-dc:Subject": ["Own", "Word"],
       "XMP-lr:HierarchicalSubject": ["Own", "Trip|Word"], "IPTC:Keywords": ["Own", "Word"],
       "XMP-dc:Title": "Own title", "IPTC:ObjectName": "Own name", "EXIF:XPTitle": "Own XP",
       "XMP-dc:Description": "Own caption", "IPTC:Caption-Abstract": "Own abstract", "EXIF:ImageDescription": "Own desc",
       "XMP-mwg-rs:RegionName": "Anna", "XMP-iptcExt:PersonInImage": "Anna", "EXIF:Orientation#": 6,
       "EXIF:GPSLatitude": 46.36, "EXIF:GPSLatitudeRef": "N", "EXIF:GPSLongitude": 14.09, "EXIF:GPSLongitudeRef": "E",
       "XMP-photoshop:City": "Bled", "IPTC:City": "Bled"}
PLAIN = ("System:", "File:", "ExifTool:", "Composite:", "XMP-x:", "XMP-pyphoto:")
KINDS = ["tags", "rating", "colour_label", "date", "orientation", "favourite", "original_folder", "photo_id", "edits",
         "place", "title", "caption", "tags_again"]


def _everything(path) -> dict:
    return {k: v for k, v in exiftool.read_tags([path])[0].items() if not k.startswith(PLAIN)}


def _write(ctx, pid, fields) -> dict:  # noqa: F811
    fw.run_queue_writes(ctx, [pid], fields)
    import time
    for _ in range(600):
        rows = jobs.list_jobs(ctx, job_type="write_to_files")["items"]
        if all(r["state"] == "succeeded" for r in rows):
            return rows[0]["result"] if rows else {}
        time.sleep(0.05)
    raise AssertionError(rows)


@pytest.mark.parametrize("kind", [*KINDS, "all"])
def test_a_field_nobody_decided_stays_as_the_file_has_it(archive, ctx, kind):  # noqa: F811
    db, tmp, roots = archive
    path = make_photo(tmp / "archive" / "own.jpg", taken=None)
    exiftool.write_tags(path, OWN)
    pid = _add(db, tmp, roots, "own.jpg", taken_local="2019-06-14T10:00:00", offset="+02:00")
    db.write(lambda c: c.execute("UPDATE PhotoFields SET orientation = 6 WHERE photo_id = ?", (pid,)))   # as an import
    before = _everything(path)
    assert before["XMP-xmp:Label"] == "To Print" and before["IFD0:Orientation"] == 6, before
    assert not _write(ctx, pid, KINDS if kind == "all" else [kind]).get("failed")
    after = _everything(path)
    if kind in ("date", "all"):          # the photo's date goes into every date field (Spec 3): more, never other ones
        assert {k for k in after if k not in before} <= {
            "ExifIFD:CreateDate", "IPTC:DateCreated", "IPTC:TimeCreated", "XMP-exif:DateTimeOriginal",
            "XMP-photoshop:DateCreated", "XMP-xmp:CreateDate", "ExifIFD:OffsetTimeDigitized"}
        after = {k: v for k, v in after.items() if k in before}
    assert after == before


@pytest.mark.parametrize("field, old, new, rating, label", [
    ("rating", None, 2, 2, None), ("color_label", None, "Blue", 0, "Blue")])
def test_a_decided_mark_leaves_the_other_one_alone(archive, ctx, field, old, new, rating, label):  # noqa: F811
    db, tmp, roots = archive
    path = make_photo(tmp / "archive" / "own.jpg", taken=None)
    exiftool.write_tags(path, OWN)
    pid = _add(db, tmp, roots, "own.jpg")
    _marks(db, pid, rating, label)
    _changed(db, pid, field, old, new)
    before = _everything(path)
    _write(ctx, pid, ["rating"])
    after = _everything(path)
    key = "XMP-xmp:Rating" if field == "rating" else "XMP-xmp:Label"
    assert after[key] == new
    assert {k: v for k, v in after.items() if not k.startswith(key)} == \
        {k: v for k, v in before.items() if not k.startswith(key)}
