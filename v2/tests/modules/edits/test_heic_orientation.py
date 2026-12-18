"""HEIC orientation end to end, every module real: a HEIC is shown by its container's turn (irot), not its
EXIF flag, at import, after the one-time correction of photos imported the old way (keeping the operator's
turns), when turns are written into files (never into a HEIC), and in the thumbnails drawn again."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from core.edits import _heif_fix, _store
from core.edits import service as edits
from core.images import _images
from core.images import jobs as image_jobs
from core.images import service as images
from core.shared import exiftool, heif, runtime
from tests import real_import

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")
pytest.importorskip("pillow_heif")

RED, GREEN, BLUE, YELLOW = (220, 30, 30), (30, 200, 40), (30, 50, 220), (230, 220, 30)
NAMES = {RED: "R", GREEN: "G", BLUE: "B", YELLOW: "Y"}
# the stored pixels' quarters (top left, top right, bottom left, bottom right) after k turns clockwise
TURNED = {0: "RGBY", 1: "BRYG", 2: "YBGR", 3: "GYRB"}
LEFT = 3


def _picture(seed: str) -> Image.Image:
    w, h = 1200, 900
    img = Image.new("RGB", (w, h))
    for colour, box in ((RED, (0, 0, w // 2, h // 2)), (GREEN, (w // 2, 0, w, h // 2)),
                        (BLUE, (0, h // 2, w // 2, h)), (YELLOW, (w // 2, h // 2, w, h))):
        img.paste(colour, box)
    img.paste(tuple(hashlib.sha256(seed.encode()).digest()[:3]), (w // 4, h // 4, w // 4 + 40, h // 4 + 40))
    return img


def _heic(path: Path, *, irot: bool, exif: int, taken: str) -> Path:
    """A HEIC with its turn in the container (irot 270, the turn of flag 6) or not, and the EXIF flag given."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ex = Image.Exif()
    ex[0x0112] = 6 if irot else 1
    _picture(path.name).save(path, "HEIF", exif=ex.tobytes(), quality=70)
    exiftool.write_tags(path, {"EXIF:Orientation": exif, "EXIF:DateTimeOriginal": taken, "EXIF:Make": "Apple",
                               "EXIF:Model": "iPhone 12"}, keep_modified_time=False)
    return path


def _jpeg(path: Path, *, exif: int, taken: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _picture(path.name).save(path, "JPEG", quality=90)
    exiftool.write_tags(path, {"EXIF:Orientation": exif, "EXIF:DateTimeOriginal": taken, "EXIF:Make": "Canon",
                               "EXIF:Model": "EOS 80D"}, keep_modified_time=False)
    return path


def _corners(data: bytes) -> str:
    px = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"), dtype=np.int32)
    h, w = px.shape[:2]
    out = ""
    for fx, fy in ((0.1, 0.1), (0.9, 0.1), (0.1, 0.9), (0.9, 0.9)):
        c = px[int(fy * (h - 1)), int(fx * (w - 1))]
        out += next((n for k, n in NAMES.items() if max(abs(int(a) - b) for a, b in zip(c, k)) < 45), "?")
    return out


def _shown(ctx, pid: int) -> str:  # type: ignore[no-untyped-def]
    return _corners(images.get_thumbnail(ctx, pid, "medium")["data"])


def _flag(pid: int) -> int:
    return int(runtime.db().query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (pid,))[0])


def _wait_jobs() -> None:
    for (job_id,) in runtime.db().query("SELECT id FROM Jobs WHERE state IN ('queued', 'running')"):
        runtime.jobs().wait(job_id, timeout=120)


@pytest.fixture
def library(tmp_path, ctx):  # type: ignore[no-untyped-def]
    """A real import of: a HEIC turned only in its container (EXIF 1), an iPhone-style HEIC (EXIF 6 and irot),
    a HEIC with only an EXIF flag 6 (no irot) and a JPEG with EXIF flag 6."""
    real_import.start(tmp_path / "real")
    card = tmp_path / "card"
    _heic(card / "irot_only.heic", irot=True, exif=1, taken="2021:05:01 10:00:00")
    _heic(card / "iphone.heic", irot=True, exif=6, taken="2021:05:02 10:00:00")
    _heic(card / "exif_only.heic", irot=False, exif=6, taken="2021:05:03 10:00:00")
    _jpeg(card / "camera.jpg", exif=6, taken="2021:05:04 10:00:00")
    ids = real_import.run(ctx, card)
    _wait_jobs()
    yield ids
    runtime.stop_engine()


def test_import_takes_a_heics_orientation_from_its_container(library, ctx):
    ids = library
    # the stored flag is the container's turn for a HEIC (EXIF flag informative only), the EXIF flag for a JPEG
    assert {n: _flag(p) for n, p in ids.items()} == {"irot_only.heic": 6, "iphone.heic": 6, "exif_only.heic": 1,
                                                      "camera.jpg": 6}
    # and each is shown as other apps show its file: the HEICs by their container, the JPEG by its flag
    assert {n: _shown(ctx, p) for n, p in ids.items()} == {"irot_only.heic": TURNED[1], "iphone.heic": TURNED[1],
                                                           "exif_only.heic": TURNED[0], "camera.jpg": TURNED[1]}
    # nothing to correct in a library imported this way
    assert _heif_fix.correct(ctx) == {"corrected": [], "skipped": {}}


def _imported_the_old_way(pid: int, flag: int) -> None:
    """The stored flag as an import before this fix wrote it: the EXIF flag."""
    runtime.db().write(lambda c: c.execute("UPDATE PhotoFields SET orientation = ? WHERE photo_id = ?", (flag, pid)))


def test_the_correction_keeps_the_operators_turns(library, ctx):
    ids = library
    irot_only, exif_only, iphone, jpg = (ids[n] for n in ("irot_only.heic", "exif_only.heic", "iphone.heic",
                                                          "camera.jpg"))
    _imported_the_old_way(irot_only, 1)
    _imported_the_old_way(exif_only, 6)
    # what the operator saw before 3.0.x: the irot-only HEIC upright as its file shows it; turned left once
    edits.update_orientation(ctx, [irot_only], LEFT)
    edits.update_orientation(ctx, [iphone], LEFT)
    assert _flag(irot_only) == _store.turn(1, LEFT)
    jpg_flag = _flag(jpg)

    result = _heif_fix.correct(ctx)
    assert sorted(result["corrected"]) == sorted([irot_only, exif_only]) and result["skipped"] == {}
    _wait_jobs()
    # the container's turn with the operator's left turn on top: as the operator saw it, turned left
    assert _flag(irot_only) == _store.turn(6, LEFT)
    assert _shown(ctx, irot_only) == TURNED[(1 + LEFT) % 4]
    assert _shown(ctx, exif_only) == TURNED[0]              # as other apps show the file: no irot, not turned
    assert _flag(iphone) == _store.turn(6, LEFT) and _flag(jpg) == jpg_flag   # nothing to correct in these
    # audited, as a fresh start: the turn is still the operator's one Left, and Undo cannot go past it
    rows = runtime.db().query("SELECT old_value, new_value, request_id FROM ChangeLog WHERE target_id = ? "
                              "AND field = 'orientation' ORDER BY id", (str(irot_only),))
    assert rows[-1]["request_id"].startswith(_store.CORRECTED + "6:")
    lst = edits.get_edits(ctx, irot_only)
    assert lst["quarter_turns"] == LEFT and not lst["can_undo"]
    assert edits.get_edits(ctx, exif_only)["quarter_turns"] == 0
    # Back to the original: the file as other apps show it
    edits.delete_edits(ctx, [irot_only])
    assert _flag(irot_only) == 6 and _shown(ctx, irot_only) == TURNED[1]
    # a turn after the correction is an ordinary step again, and Undo takes it back
    edits.update_orientation(ctx, [irot_only], 1)
    edits.undo_edit(ctx, irot_only)
    assert _flag(irot_only) == 6
    # once only: corrected photos are never corrected again
    assert _heif_fix.correct(ctx)["corrected"] == []


def test_the_correction_leaves_photos_it_cannot_judge(library, ctx):
    ids = library
    rewritten, unread = ids["irot_only.heic"], ids["exif_only.heic"]
    _imported_the_old_way(rewritten, 1)
    _imported_the_old_way(unread, 6)
    db = runtime.db()
    # pixels rewritten since import (an Apply rotations revision): its flag belongs to the new pixels
    db.write(lambda c: c.execute("UPDATE UniquePhotos SET revision_reason = 'apply_rotations' WHERE photo_id = ?",
                                 (rewritten,)))
    # no import reading to compare with
    db.write(lambda c: c.execute("DELETE FROM MetadataEvidence WHERE staging_id IN (SELECT id FROM ImportStaging "
                                 "WHERE photo_id = ?)", (unread,)))
    result = _heif_fix.correct(ctx)
    assert result == {"corrected": [], "skipped": {"pixels rewritten since import": 1, "no import reading": 1}}
    assert (_flag(rewritten), _flag(unread)) == (1, 6)


def test_the_correction_runs_at_engine_start(library, ctx, tmp_path):
    ids = library
    _imported_the_old_way(ids["irot_only.heic"], 1)
    runtime.stop_engine()
    runtime.open_engine(tmp_path / "real" / "real.db", standins=set(), resume=False)
    assert _flag(ids["irot_only.heic"]) == 6


def test_turns_are_not_written_into_a_heic(library, ctx):
    ids = library
    heic, jpg = ids["iphone.heic"], ids["camera.jpg"]
    db = runtime.db()

    def current(pid: int) -> tuple[str, Path]:
        row = db.query_one("SELECT u.file_hash, u.root_id, u.relative_path FROM UniquePhotos u WHERE u.photo_id = ? "
                           "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash)", (pid,))
        from core.shared import storage
        return row["file_hash"], storage.resolve(db, row["root_id"], row["relative_path"])

    heic_hash, heic_path = current(heic)
    before = heic_path.read_bytes()
    edits.update_orientation(ctx, [heic, jpg], LEFT)
    _wait_jobs()
    # the HEIC is left as it is: no EXIF flag written, no new revision; the turn stays in the archive
    assert current(heic)[0] == heic_hash and heic_path.read_bytes() == before
    assert db.query_one("SELECT COUNT(*) FROM PendingFileWrites WHERE photo_id = ?", (heic,))[0] == 0
    assert _shown(ctx, heic) == TURNED[(1 + LEFT) % 4]
    # the JPEG gets its turn written, so other apps see it
    jpg_hash, jpg_path = current(jpg)
    assert exiftool.read_tags([jpg_path])[0]["IFD0:Orientation"] == _store.turn(6, LEFT)
    assert heif.container_flag(heic_path) == 6


def test_heic_thumbnails_drawn_the_old_way_are_drawn_again_at_start(library, ctx):
    ids = library
    pid = ids["iphone.heic"]
    images.get_thumbnail(ctx, pid, "medium")
    version = runtime.db().query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,))[0]
    assert _images.stale_heif_photos(runtime.db()) == []
    # as a build before this one left it: the images drawn with the state that had no drawing rule
    photo = _images.find_photo(runtime.db(), pid)
    old = hashlib.sha1(json.dumps({"o": photo.orientation, "e": photo.edits}, sort_keys=True,
                            separators=(",", ":")).encode()).hexdigest()[:16]
    runtime.db().write(lambda c: c.execute("UPDATE ThumbnailCache SET file_modified_timestamp = ?", (old,)))
    assert _images.stale_heif_photos(runtime.db()) == [pid]        # only the HEIC: a JPEG's state has no rule
    image_jobs.register(runtime.jobs())                             # what engine start does
    job = runtime.db().query_one("SELECT id, priority, params FROM Jobs WHERE type = 'rebuild_thumbnails' "
                                 "ORDER BY id DESC LIMIT 1")
    assert job["priority"] == "low" and json.loads(job["params"])["photo_ids"] == [pid]
    assert runtime.jobs().wait(job["id"], timeout=120) == "succeeded"
    assert runtime.db().query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,))[0] > version
    assert _images.stale_heif_photos(runtime.db()) == []
    image_jobs.register(runtime.jobs())                             # nothing more at the next start
    assert runtime.db().query_one("SELECT COUNT(*) FROM Jobs WHERE type = 'rebuild_thumbnails'")[0] == 1
