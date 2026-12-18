"""C12 with C7: Turn left on generated HEIC files (and the same on JPEG) shows in the edit view's picture,
the grid's thumbnail and the large view at once, and stays so after the turn is written into the file.

The edit view's picture did not change on a HEIC: core.filewriter writes the turn into the file as
EXIF:Orientation, but a HEIC is shown by its irot box, which that write leaves alone. Drawing took the
rewritten EXIF flag for the turn the decoded picture already had, so the turn was undone on screen
(core/edits/_heif.py, core/images/_heif.py).
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from core.contracts.errors import ErrorCode
from core.db.connection import utc_now
from core.edits import _draw, _heif
from core.edits import service as edits
from core.images import _heif as images_heif
from core.images import _render
from core.images import service as images
from core.shared import exiftool
from tests.modules.edits.test_edits_real import archive, ctx  # noqa: F401  (fixtures)

RED, GREEN, BLUE, YELLOW = (220, 30, 30), (30, 200, 40), (30, 50, 220), (230, 220, 30)
NAMES = {RED: "R", GREEN: "G", BLUE: "B", YELLOW: "Y"}
W, H = 4032, 3024                       # an iPhone photo
LEFT = 3                                # Turn left: three quarter turns clockwise

# the picture's quarters (top left, top right, bottom left, bottom right) as shown after k turns clockwise
TURNED = {0: "RGBY", 1: "BRYG", 2: "YBGR", 3: "GYRB"}


def _quadrants(w: int, h: int) -> Image.Image:
    img = Image.new("RGB", (w, h))
    for colour, box in ((RED, (0, 0, w // 2, h // 2)), (GREEN, (w // 2, 0, w, h // 2)),
                        (BLUE, (0, h // 2, w // 2, h)), (YELLOW, (w // 2, h // 2, w, h))):
        img.paste(colour, box)
    return img


def _corners(data: bytes) -> str:
    px = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"), dtype=np.int32)
    h, w = px.shape[:2]
    out = ""
    for fx, fy in ((0.1, 0.1), (0.9, 0.1), (0.1, 0.9), (0.9, 0.9)):
        c = px[int(fy * (h - 1)), int(fx * (w - 1))]
        out += next((n for k, n in NAMES.items() if max(abs(int(a) - b) for a, b in zip(c, k)) < 40), "?")
    return out


def _root(archive) -> Path:  # type: ignore[no-untyped-def]
    return Path(archive.db.query_one("SELECT path FROM RootLocations")["path"])


def _file(archive, name: str, *, exif: int = 1, irot_only: bool = False) -> tuple[int, Path]:  # type: ignore[no-untyped-def]
    """A generated photo filed in the archive. A HEIC saved with EXIF flag 6 carries an irot box of the same
    turn, as an iPhone's does; irot_only then sets the EXIF flag back to 1 (the turn only in the container).
    The photo is imported with the flag that shows it as its file does (what the import reads)."""
    path = _root(archive) / name
    pixels = _quadrants(W, H)
    pixels.paste(tuple(hashlib.sha256(name.encode()).digest()[:3]), (W // 4, H // 4, W // 4 + 64, H // 4 + 64))
    if path.suffix == ".heic":
        ex = Image.Exif()
        ex[0x0112] = exif
        pixels.save(path, "HEIF", exif=ex.tobytes(), quality=60)
        if irot_only:
            exiftool.write_tags(path, {"EXIF:Orientation": 1})
    else:
        ex = Image.Exif()
        ex[0x0112] = exif
        pixels.resize((W // 8, H // 8)).save(path, "JPEG", quality=90, exif=ex.tobytes())
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    now = utc_now()

    def write(c):  # type: ignore[no-untyped-def]
        pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)", (digest, now)).lastrowid
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, root_id) "
                  "VALUES (?,?,?,?,?,1)", (digest, path.stat().st_size, name, name, pid))
        c.execute("INSERT INTO PhotoFields (photo_id, media_kind, orientation) VALUES (?, 'photo', ?)", (pid, exif))
        return pid
    return int(archive.db.write(write)), path


def _write_turn_into_file(archive, pid: int, path: Path) -> None:  # type: ignore[no-untyped-def]
    """What core.filewriter's write job does with a turn: EXIF:Orientation written into the file (keeping
    its modified time), and the photo's current file is a new revision with a new hash."""
    flag = archive.db.query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (pid,))[0]
    exiftool.write_tags(path, {"EXIF:Orientation": flag})
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    archive.db.write(lambda c: c.execute("UPDATE UniquePhotos SET file_hash = ?, file_size = ? WHERE photo_id = ?",
                                         (digest, path.stat().st_size, pid)))


def _active(ctx, pid):  # type: ignore[no-untyped-def]
    return [{"kind": e["kind"], "params": e["params"]} for e in edits.get_edits(ctx, pid)["edits"]]


def _seen(ctx, pid) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """The photo as the edit view (preview), the grid (medium thumbnail) and the large view (screen) show it."""
    return {"edit view": _corners(edits.preview_edit(ctx, pid, _active(ctx, pid))["data"]),
            "grid": _corners(images.get_thumbnail(ctx, pid, "medium")["data"]),
            "large view": _corners(images.get_image(ctx, pid, "screen")["data"])}


def _all(quarters: str) -> dict[str, str]:
    return {"edit view": quarters, "grid": quarters, "large view": quarters}


def _reopen() -> None:
    """A new start of the engine: nothing kept in memory."""
    _draw.forget()
    _render.forget()


needs_exiftool = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is not installed")

# (file name, EXIF flag, irot only): how the file is shown before any turn
FILES = [("plain.heic", 1, False), ("iphone.heic", 6, False), ("plain.jpg", 1, False), ("sideways.jpg", 6, False)]


@pytest.fixture(autouse=True)
def _heic_ok():  # type: ignore[no-untyped-def]
    pytest.importorskip("pillow_heif")


def _start(flag: int) -> int:
    return {1: 0, 6: 1}[flag]


@needs_exiftool
@pytest.mark.parametrize(("name", "flag", "irot_only"), FILES)
def test_turn_left_shows_everywhere_at_once_and_after_the_turn_is_written_into_the_file(archive, ctx, name, flag,
                                                                                         irot_only):  # noqa: F811
    pid, path = _file(archive, name, exif=flag, irot_only=irot_only)
    k = _start(flag)
    assert _seen(ctx, pid) == _all(TURNED[k])
    for n in (1, 2):
        assert edits.update_orientation(ctx, [pid], LEFT) == {"changed": 1, "failed": []}
        assert _seen(ctx, pid) == _all(TURNED[(k + n * LEFT) % 4]), n
        assert edits.get_edits(ctx, pid)["quarter_turns"] == (n * LEFT) % 4
    # the write job writes the turn into the file; the edit view still shows it turned (it showed the
    # photo as imported on a HEIC), and so does every picture drawn again from the file
    _write_turn_into_file(archive, pid, path)
    _reopen()
    assert _seen(ctx, pid) == _all(TURNED[(k + 2 * LEFT) % 4])
    # one more Turn left on the rewritten file turns from there
    edits.update_orientation(ctx, [pid], LEFT)
    assert _seen(ctx, pid) == _all(TURNED[(k + 3 * LEFT) % 4])
    # Back to the original: as imported, and so after that is written into the file too
    edits.delete_edits(ctx, [pid])
    assert _seen(ctx, pid) == _all(TURNED[k])
    _write_turn_into_file(archive, pid, path)
    _reopen()
    assert _seen(ctx, pid) == _all(TURNED[k])


@needs_exiftool
def test_turn_left_from_the_grid_on_a_selection_of_heic_and_jpeg(archive, ctx):  # noqa: F811
    photos = [_file(archive, name, exif=flag, irot_only=irot) for name, flag, irot in FILES]
    ids = [pid for pid, _ in photos]
    for pid in ids:                                       # the grid has shown them
        images.get_thumbnail(ctx, pid, "medium")
    before = {pid: archive.db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,))[0]
              for pid in ids}
    assert edits.update_orientation(ctx, ids, LEFT) == {"changed": len(ids), "failed": []}
    for (pid, path), (_, flag, _) in zip(photos, FILES):
        # the thumbnail version is raised, so the grid's /img address is new and the browser asks again
        assert archive.db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,))[0] > before[pid]
        assert _seen(ctx, pid) == _all(TURNED[(_start(flag) + LEFT) % 4])
        _write_turn_into_file(archive, pid, path)
    _reopen()
    for pid, (_, flag, _) in zip(ids, FILES):
        assert _seen(ctx, pid) == _all(TURNED[(_start(flag) + LEFT) % 4])


@needs_exiftool
@pytest.mark.parametrize("name", ["iphone.heic", "plain.jpg"])
def test_a_crop_and_a_straighten_stay_on_the_same_part_through_turn_left(archive, ctx, name):  # noqa: F811
    pid, path = _file(archive, name, exif=6 if name.endswith(".heic") else 1)
    k = _start(6 if name.endswith(".heic") else 1)
    # keep the picture's top half as shown (its first two quarters), straightened a little
    edits.add_edit(ctx, [pid], {"kind": "straighten", "params": {"angle": 2}})
    edits.add_edit(ctx, [pid], {"kind": "crop", "params": {"shape": "free", "orientation": "wide", "left": 0.1,
                                                            "top": 0.1, "right": 0.9, "bottom": 0.45}})
    top = TURNED[k][:2]

    def halves(data: bytes) -> str:
        px = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"), dtype=np.int32)
        h, w = px.shape[:2]
        pts = ((0.2, 0.5), (0.8, 0.5)) if w >= h else ((0.5, 0.2), (0.5, 0.8))
        return "".join(next((n for c, n in NAMES.items() if max(abs(int(a) - b) for a, b in
                                                           zip(px[int(fy * (h - 1)), int(fx * (w - 1))], c)) < 40), "?")
                       for fx, fy in pts)

    assert halves(edits.preview_edit(ctx, pid, _active(ctx, pid))["data"]) == top
    edits.update_orientation(ctx, [pid], LEFT)
    # turned left, the strip kept is now standing on the left: its first quarter at the bottom
    shown = edits.preview_edit(ctx, pid, _active(ctx, pid))
    assert shown["height"] > shown["width"]
    assert halves(shown["data"]) == top[::-1]
    assert halves(images.get_thumbnail(ctx, pid, "medium")["data"]) == top[::-1]
    _write_turn_into_file(archive, pid, path)
    _reopen()
    assert halves(edits.preview_edit(ctx, pid, _active(ctx, pid))["data"]) == top[::-1]
    assert halves(images.get_image(ctx, pid, "screen")["data"]) == top[::-1]


@needs_exiftool
def test_the_heic_working_copy_is_drawn_with_the_turn_of_now(archive, ctx):  # noqa: F811
    _render.forget()
    pid, path = _file(archive, "iphone.heic", exif=6)
    images.get_image(ctx, pid, "screen")                 # the working copy is made and kept
    assert len(_render._work) == 1
    edits.update_orientation(ctx, [pid], LEFT)
    assert _corners(images.get_image(ctx, pid, "screen")["data"]) == TURNED[(1 + LEFT) % 4]
    _write_turn_into_file(archive, pid, path)            # -P keeps the modified time; the size changes
    assert _corners(images.get_image(ctx, pid, "screen")["data"]) == TURNED[(1 + LEFT) % 4]
    assert _corners(images.get_thumbnail(ctx, pid, "large")["data"]) == TURNED[(1 + LEFT) % 4]


@needs_exiftool
def test_a_turn_written_into_a_heic_still_counts_as_an_edit_for_copies(archive, ctx):  # noqa: F811
    # the file's own EXIF flag now says what the database says, but the file still shows the photo by its
    # irot box: a copy (export, album) must be drawn turned, not sent as the file is
    pid, path = _file(archive, "iphone.heic", exif=6)
    edits.update_orientation(ctx, [pid], LEFT)
    _write_turn_into_file(archive, pid, path)
    assert _render.file_flag(path) == 6
    assert images.run_get_edit_state(ctx, pid) != ""
    pid2, _ = _file(archive, "untouched.heic", exif=6)
    assert images.run_get_edit_state(ctx, pid2) == ""


@needs_exiftool
@pytest.mark.parametrize("reader", [_heif.container_flag, images_heif.container_flag])
def test_the_container_turn_is_read_from_the_irot_box(archive, tmp_path, reader):  # noqa: F811
    for name, exif, irot_only, want in (("a.heic", 1, False, 1), ("b.heic", 6, False, 6), ("c.heic", 6, True, 6),
                                        ("d.heic", 8, False, 8), ("e.heic", 3, False, 3)):
        _, path = _file(archive, name, exif=exif, irot_only=irot_only)
        assert reader(path) == want, name
    # the EXIF flag rewritten leaves the container's turn as it is
    _, path = _file(archive, "f.heic", exif=6)
    exiftool.write_tags(path, {"EXIF:Orientation": 1})
    assert reader(path) == 6
    # not a HEIC, a cut-off file or no file: not read this way
    jpg = tmp_path / "x.jpg"
    _quadrants(40, 30).save(jpg, "JPEG")
    cut = tmp_path / "cut.heic"
    cut.write_bytes(path.read_bytes()[:40])
    assert reader(jpg) is None and reader(cut) is None and reader(tmp_path / "missing.heic") is None


def test_preview_refuses_full_with_invalid_input(archive, ctx):  # noqa: F811
    # what the loupe asked for while a crop corner was dragged after Crop for me (the 400 in the log)
    from core.contracts.errors import ServiceError
    pid = archive("p.jpg", picture=_quadrants(400, 300))
    with pytest.raises(ServiceError) as e:
        edits.preview_edit(ctx, pid, [], "full")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT and "size" in str(e.value.details)
    assert edits.preview_edit(ctx, pid, [], "screen")["width"] == 400


def test_quick_fix_pressed_again_is_not_stacked(archive, ctx):  # noqa: F811
    pid = archive("q.jpg", picture=_quadrants(400, 300))
    other = archive("r.jpg", picture=_quadrants(402, 300))
    assert edits.add_edit(ctx, [pid], {"kind": "quick_fix", "params": {}})["changed"] == 1
    version = archive.db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,))[0]
    steps = archive.db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE field = 'edits'")[0]
    assert edits.add_edit(ctx, [pid, other], {"kind": "quick_fix", "params": {}}) == {"changed": 1, "failed": []}
    assert [e["kind"] for e in edits.get_edits(ctx, pid)["edits"]] == ["quick_fix"]
    assert [e["kind"] for e in edits.get_edits(ctx, other)["edits"]] == ["quick_fix"]
    # nothing recorded or drawn again for the photo that had it
    assert archive.db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,))[0] == version
    assert archive.db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE field = 'edits'")[0] == steps + 1
    # Undo on that photo takes back its own Quick Fix (the call that changed nothing is no step)
    edits.undo_edit(ctx, pid)
    assert edits.get_edits(ctx, pid)["edits"] == []
    # stacked rows from an earlier build are left as they are (the edit view shows them and makes them one)
    archive.db.write(lambda c: c.executemany(
        "INSERT INTO PhotoEdits (photo_id, position, kind, params, state, request_id, created_timestamp) "
        "VALUES (?, ?, 'quick_fix', '{}', 'active', 'old', ?)", [(pid, n, utc_now()) for n in (11, 12, 13)]))
    assert edits.add_edit(ctx, [pid], {"kind": "quick_fix", "params": {}})["changed"] == 0
    assert [e["kind"] for e in edits.get_edits(ctx, pid)["edits"]] == ["quick_fix"] * 3
