"""C12 Crop for me (CC-028, CC-044): corners, the print and framing, on synthetic pictures only.

Corners are checked by drawing through the engine (edit_maths.apply and preview_edit): the
suggested crop must leave no blank pixel. Scans are generated: a print on a white, black or grey
border, tilted a few degrees, saved as JPEG; photos of prints on a desk come from the print finder's
benchmark generator (tests/modules/edits/print_finder_bench), never from the operator's photos.
"""
from __future__ import annotations

import hashlib
import io
import time

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from core.contracts.context import RequestContext
from core.db import create_database
from core.db.connection import utc_now
from core.edits import _autocrop, _border, _draw, _framing
from core.edits import service as edits
from core.shared import fakes, runtime, storage
from core.shared.edit_maths import apply
from tests.modules.edits.print_finder_bench import generate as bench
from tests.modules.edits.print_finder_bench.score import iou
from tests.photo_factory import make_photo


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def archive(tmp_path):
    """A real engine with one archive root; add(name, picture) files a picture and returns its ID."""
    fakes.reset()
    _draw.forget()
    db = create_database(tmp_path / "real.db")
    runtime.start_engine(db, standins=set())
    # no write job: an added instruction stays queued, so the files are only ever read here
    db.write(lambda c: c.execute(
        "UPDATE DatabaseMetadata SET enabled_features = (SELECT json_group_array(value) FROM "
        "json_each(enabled_features) WHERE value != 'write_into_files') WHERE id = 1"))
    root = tmp_path / "archive"
    root.mkdir()
    now = utc_now()
    root_id = db.write(lambda c: c.execute(
        "INSERT INTO StorageRoots (kind, name, created_timestamp) VALUES ('archive', 'Archive', ?)", (now,)).lastrowid)
    db.write(lambda c: c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                                 (root_id, storage.machine_id(), str(root))))

    def add(name: str, picture: Image.Image | None = None, orientation: int = 1) -> int:
        path = root / name
        if picture is None:
            make_photo(path)
        else:
            picture.save(path, "JPEG", quality=90)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()

        def write(c):  # type: ignore[no-untyped-def]
            pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)", (digest, now)).lastrowid
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, root_id) "
                      "VALUES (?,?,?,?,?,?)", (digest, path.stat().st_size, name, name, pid, root_id))
            c.execute("INSERT INTO PhotoFields (photo_id, media_kind, orientation) VALUES (?,?,?)",
                      (pid, "photo", orientation))
            return pid
        return int(db.write(write))

    add.root = root  # type: ignore[attr-defined]
    yield add
    runtime.stop_engine()


# -- synthetic pictures ------------------------------------------------------

def coloured(w: int, h: int, seed: int = 1) -> Image.Image:
    """A bright picture with no near-black pixel, so any blank wedge pixel shows."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    a = np.stack([90 + 100 * xx / w, 70 + 120 * yy / h, 150 + 50 * np.sin(xx / 37)], 2) + rng.normal(0, 5, (h, w, 3))
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def blank(img: Image.Image | np.ndarray) -> int:
    a = np.asarray(img).astype(int)
    return int((a.sum(axis=2) < 150).sum())


def textured(w: int, h: int, seed: int = 2) -> Image.Image:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    a = np.stack([120 + 80 * np.sin(xx / 53 + yy / 71), 100 + 60 * np.cos(yy / 41),
                  90 + 50 * np.sin((xx + yy) / 29)], 2) + rng.normal(0, 6, (h, w, 3))
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def jpeg(img: Image.Image, quality: int = 80) -> Image.Image:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


def scan(tilt: float, bg: tuple[int, int, int], size=(1600, 1200), print_size=(1200, 850),
         uneven: float = 6.0, right_edge: tuple[int, int, int] | None = None) -> Image.Image:
    """A print lying tilt degrees clockwise on a plain scanner border (slightly uneven), as a JPEG."""
    w, h = size
    base = np.ones((h, w, 3)) * np.array(bg, float) + uneven * np.linspace(-1, 1, w)[None, :, None]
    if right_edge is not None:           # the lid's black edge down one side
        base[:, -60:] = right_edge
    canvas = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    p = textured(*print_size).convert("RGBA").rotate(-tilt, expand=True, resample=Image.Resampling.BICUBIC)
    canvas.paste(p, ((w - p.width) // 2 + 20, (h - p.height) // 2 - 10), p)
    return jpeg(canvas)


def scene(w: int, h: int, cx: int, cy: int, r: int) -> Image.Image:
    """A dull green field with one bright yellow ball: the eye-catching part."""
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[0:h, 0:w]
    a = np.stack([60 + 30 * yy / h, 90 + 20 * xx / w, 60 + 0 * xx], 2) + rng.normal(0, 8, (h, w, 3))
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    ImageDraw.Draw(im).ellipse((cx - r, cy - r, cx + r, cy + r), fill=(250, 200, 40))
    return im


# -- corners -------------------------------------------------------------------

@pytest.mark.parametrize("size", [(1600, 1200), (1200, 1600), (400, 300), (1000, 667)])
@pytest.mark.parametrize("angle", [7.0, -7.0, 2.5, 30.0])
@pytest.mark.parametrize("shape,orientation", [("as_taken", None), ("16:9", "wide"), ("square", None),
                                               ("4:3", "tall")])
def test_corners_leave_no_blank_pixel_when_drawn(size, angle, shape, orientation):
    img = coloured(*size)
    frame = _autocrop.Frame(*size, [angle])
    ratio = _autocrop.shape_ratio(shape, orientation or "wide", frame.w / frame.h)
    box = frame.largest(ratio)
    params = _autocrop.crop_params(box, frame.w, frame.h, shape, orientation)
    out = apply(img, [("straighten", {"angle": angle}), ("crop", params)])
    assert blank(out) == 0
    # the largest: the crop has the shape asked for and touches the frame on two sides
    assert out.width / out.height == pytest.approx(ratio, rel=0.02)
    assert (box[2] - box[0]) >= frame.w - 2 or (box[3] - box[1]) >= frame.h - 2


def test_corners_geometry_is_exact_on_a_turn_that_keeps_its_wedges():
    """The geometry itself, on a turned picture whose empty wedges are kept (no straighten crop):
    the box is inside the picture part, and as large as can be (growing it shows a blank pixel)."""
    w, h, angle = 800, 600, 7.0
    img = coloured(w, h)
    frame = _autocrop.Frame(w, h, [])
    frame.poly = _autocrop._clip(_autocrop.turn_points([(0, 0), (w, 0), (w, h), (0, h)], w, h, angle), w, h)
    left, top, right, bottom = frame.largest(w / h)
    turned = img.rotate(-angle, resample=Image.Resampling.BICUBIC)
    inner = turned.crop((int(np.ceil(left)) + 1, int(np.ceil(top)) + 1, int(right) - 1, int(bottom) - 1))
    assert blank(inner) == 0
    grown = turned.crop((int(left) - 4, int(top) - 4, int(right) + 4, int(bottom) + 4))
    assert blank(grown) > 0
    assert (right - left) / (bottom - top) == pytest.approx(w / h, rel=1e-6)


def test_corners_through_the_service_and_the_preview(archive, ctx):
    pid = archive("colour.jpg", coloured(2000, 1500))
    edits.add_edit(ctx, [pid], {"kind": "straighten", "params": {"angle": 7}})
    out = edits.find_crop_suggestions(ctx, pid, ["corners"], shape="16:9", orientation="wide")
    (s,) = out["suggestions"]
    assert s["kind"] == "corners" and s["angle"] is None and s["crop"]["shape"] == "16:9"
    for size in ("screen", "large", "medium"):
        img = edits.preview_edit(ctx, pid, [{"kind": "straighten", "params": {"angle": 7}},
                                            {"kind": "crop", "params": s["crop"]}], size)
        assert blank(Image.open(io.BytesIO(img["data"])).convert("RGB")) == 0
    # the slider's angle and a turned photo (orientation 6: a quarter turn)
    tall = archive("tall.jpg", coloured(1500, 1000), orientation=6)
    (s,) = edits.find_crop_suggestions(ctx, tall, ["corners"], angle=-7.0)["suggestions"]
    img = edits.preview_edit(ctx, tall, [{"kind": "straighten", "params": {"angle": -7}},
                                         {"kind": "crop", "params": s["crop"]}])
    assert img["height"] > img["width"]
    assert blank(Image.open(io.BytesIO(img["data"])).convert("RGB")) == 0


# -- scanner borders ---------------------------------------------------------

@pytest.mark.parametrize("bg,tilt", [((250, 250, 250), 3.0), ((10, 10, 10), 3.0), ((250, 250, 250), -3.0),
                                     ((128, 128, 130), 2.0), ((245, 245, 245), 0.0), ((15, 15, 15), -6.5)])
def test_scan_gives_the_print_and_its_angle(bg, tilt):
    img = scan(tilt, bg)
    found = _border.find_border(img)
    assert found is not None
    assert found.angle == pytest.approx(-tilt, abs=0.3)
    frame = _autocrop.Frame(img.width, img.height, [found.angle])
    box = _border.inner_box(frame.to_frame(found.corners), frame.w, frame.h)
    params = _autocrop.crop_params(box, frame.w, frame.h, "free")
    out = np.asarray(apply(img, [("straighten", {"angle": found.angle}), ("crop", params)])).astype(int)
    h, w = out.shape[:2]
    assert 0.96 * 1200 <= w <= 1200 and 0.96 * 850 <= h <= 850      # nearly all of the print, nothing more
    ring = np.concatenate([out[:2].reshape(-1, 3), out[-2:].reshape(-1, 3), out[:, :2].reshape(-1, 3),
                           out[:, -2:].reshape(-1, 3)])
    assert float((np.abs(ring - np.array(bg)).max(axis=1) < 12).mean()) < 0.05   # no border left at the edges


def test_white_and_black_border_together():
    found = _border.find_border(scan(3.0, (250, 250, 250), right_edge=(8, 8, 8)))
    assert found is not None and found.angle == pytest.approx(-3.0, abs=0.3)
    assert found.reason == "Finds the print and squares it"
    assert not found.at_an_angle and found.prints == 1


def _plain_photos() -> list[Image.Image]:
    sky = np.asarray(textured(1600, 1200)).copy()
    sky[:400] = 235                       # an overcast sky above
    sky[900:] = 20                        # and a dark foreground
    product = Image.new("RGB", (1600, 1200), (245, 245, 245))
    ImageDraw.Draw(product).ellipse((500, 300, 1100, 900), fill=(200, 40, 40))
    night = Image.new("RGB", (1600, 1200), (5, 5, 5))
    ImageDraw.Draw(night).polygon([(800, 200), (1300, 1000), (300, 1000)], fill=(240, 200, 80))
    return [textured(1600, 1200, s) for s in range(3)] + [coloured(1600, 1200), Image.fromarray(sky), product,
                                                         night, scene(1600, 1200, 500, 500, 120)]


@pytest.mark.parametrize("i", range(8))
def test_ordinary_photos_have_no_border(i):
    assert _border.find_border(jpeg(_plain_photos()[i])) is None


def desk(kind: str, seed: int, n: int = 1, keystone: tuple[float, float] = (0, 0), tilt: tuple[float, float] = (4, 12),
         border: float = 0.0) -> tuple[Image.Image, list[bench.Quad]]:
    """A phone photo of n prints lying on a desk (the benchmark's generator), as a JPEG."""
    rng = np.random.default_rng(seed)
    a, quads = bench.compose(rng, kind, n, 1050, 1400, {"share": (0.3, 0.45) if n == 1 else (0.2, 0.3),
                                                       "tilt": tilt, "keystone": keystone,
                                                       "light": 0.3, "border": border, "look": "sepia"})
    return bench.to_jpeg(a, 85), quads


def test_lean_and_corner_error():
    square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert _border.lean(square) == pytest.approx(0.0, abs=1e-9) and _border.corner_error(square) < 1e-6
    turned = _autocrop.turn_points(square, 10, 10, 7.0)
    assert _border.lean(turned) == pytest.approx(7.0, abs=1e-6)
    assert _border.corner_error([(2.0, 0.0), (8.0, 0.0), (10.0, 10.0), (0.0, 10.0)]) > 10   # a trapezoid


def test_inner_box_of_a_trapezoid_lies_inside_it():
    quad = [(120.0, 100.0), (880.0, 110.0), (950.0, 700.0), (40.0, 690.0)]       # seen at an angle
    left, top, right, bottom = _border.inner_box(quad, 1000, 800)
    assert (left, right) == pytest.approx((120 + 0.004 * 760 + 1, 880 - 0.004 * 760 - 1), abs=1e-6)
    poly = np.array(quad, np.float32)
    for x, y in ((left, top), (right, top), (right, bottom), (left, bottom)):
        assert cv2.pointPolygonTest(poly, (float(x), float(y)), False) >= 0


@pytest.mark.parametrize("kind,seed", [("wood_dark", 3), ("wood_mid", 4), ("wood_light", 5), ("carpet", 6)])
def test_print_on_a_desk_is_found_and_squared(kind, seed):
    img, (truth,) = desk(kind, seed)
    found = _border.find_border(img)
    assert found is not None and found.prints == 1 and not found.at_an_angle
    assert iou(found.corners, truth) >= 0.95
    assert found.angle == pytest.approx(-_border.lean(truth), abs=0.5)
    frame = _autocrop.Frame(img.width, img.height, [found.angle])
    box = _border.inner_box(frame.to_frame(found.corners), frame.w, frame.h)
    # the crop, squared, lies inside the print
    inside = frame.to_frame(truth)
    poly = np.array(inside, np.float32)
    for x, y in ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])):
        assert cv2.pointPolygonTest(poly, (float(x), float(y)), True) >= -2


def test_a_print_seen_at_an_angle_is_found_as_it_is():
    img, (truth,) = desk("wood_mid", 7, keystone=(13, 15), tilt=(2, 6))
    found = _border.find_border(img)
    assert found is not None and found.at_an_angle and iou(found.corners, truth) >= 0.92


def test_border_through_the_service(archive, ctx):
    pid = archive("scan_001.jpg", scan(3.0, (250, 250, 250)))
    out = edits.find_crop_suggestions(ctx, pid, ["border"])
    (s,) = out["suggestions"]
    assert s["kind"] == "border" and s["angle"] == 0.0
    assert s["reason"] == "Finds the print and squares it" and out["notes"] == []
    assert s["crop"]["corners"] == s["print_corners"]      # turned: squared by a perspective crop (CC-049)
    # the print's corners, as fractions of the photo: it was pasted 1200 by 850 turned 3 degrees, at the middle
    xs, ys = [p[0] * 1600 for p in s["print_corners"]], [p[1] * 1200 for p in s["print_corners"]]
    assert sum(xs) / 4 == pytest.approx(820, abs=6) and sum(ys) / 4 == pytest.approx(590, abs=6)
    assert edits.add_edit(ctx, [pid], {"kind": "crop", "params": s["crop"]})["changed"] == 1
    plain = archive("plain.jpg", textured(1600, 1200))
    out = edits.find_crop_suggestions(ctx, plain, ["border"])
    assert out["suggestions"] == [] and out["notes"] == ["No print with clear edges was found."]


def test_desk_photos_through_the_service_say_what_cannot_be_done(archive, ctx):
    img, _ = desk("wood_mid", 7, keystone=(13, 15), tilt=(2, 6))
    out = edits.find_crop_suggestions(ctx, archive("angled.jpg", img), ["border"])
    assert [s["kind"] for s in out["suggestions"]] == ["border"]
    (s,) = out["suggestions"]       # CC-049: a print seen at an angle is squared by a perspective, no note
    assert out["notes"] == [] and s["reason"] == "Finds the print and squares it"
    assert s["crop"]["corners"] == s["print_corners"] and s["angle"] == 0.0
    img, quads = desk("wood_light", 12, n=2, tilt=(0, 10))
    out = edits.find_crop_suggestions(ctx, archive("three.jpg", img), ["border"])
    (s,) = out["suggestions"]
    w, h = img.size
    assert max(iou([(x * w, y * h) for x, y in s["print_corners"]], q) for q in quads) >= 0.92   # one of them
    assert len(quads) == 2
    assert "2 prints were found; splitting them into separate photos is not available yet" in out["notes"]


# -- framing -----------------------------------------------------------------

@pytest.mark.parametrize("cx,cy,r", [(450, 500, 90), (800, 600, 250), (1200, 300, 60), (300, 900, 30)])
def test_framing_keeps_the_bright_subject(cx, cy, r):
    img = scene(1600, 1200, cx, cy, r)
    small = img.copy()
    small.thumbnail((640, 640))
    found, note = _framing.suggest(small, (0, 0, small.width, small.height))
    assert note is None and found
    k = small.width / img.width
    tiny = np.pi * r * r < _framing.TINY * img.width * img.height
    for f in found:
        left, top, right, bottom = (v / k for v in f.box)
        assert left <= cx - r and right >= cx + r and top <= cy - r and bottom >= cy + r, f
        assert (right - left) * (bottom - top) >= (0.44 if tiny else 0.66) * img.width * img.height
        assert "the main subject" in f.reason
    shapes = [f.shape for f in found]
    assert len(set(shapes)) == len(shapes) and set(shapes) <= {"as_taken", "4:3", "3:2", "16:9", "square"}
    assert "4:3" not in shapes            # the photo's own shape is offered as 'as taken'


def test_framing_off_centre_subject_goes_on_a_third():
    img = scene(1600, 1200, 450, 500, 90)
    found, _ = _framing.suggest(img, (0, 0, 1600, 1200))
    own = next(f for f in found if f.shape == "as_taken")
    x = (450 - own.box[0]) / (own.box[2] - own.box[0])
    assert x == pytest.approx(1 / 3, abs=0.05) and "left" in own.reason


def test_nothing_stands_out_gives_no_framing():
    rng = np.random.default_rng(5)
    flat = Image.fromarray(rng.integers(100, 140, (480, 640, 3)).astype(np.uint8))
    assert _framing.suggest(flat, (0, 0, 640, 480)) == ([], "No clear subject was found to frame.")


def test_faces_are_kept_whole_on_the_upper_third(monkeypatch):
    """The face rules, with the faces given (a drawn face does not fool a real face detector)."""
    faces = [(700.0, 500.0, 820.0, 640.0), (900.0, 520.0, 1010.0, 650.0)]
    monkeypatch.setattr(_framing, "find_faces", lambda img: faces)
    found, note = _framing.suggest(coloured(1600, 1200), (0, 0, 1600, 1200))
    assert note is None and found
    for f in found:
        for fx0, fy0, fx1, fy1 in faces:
            m = _framing.FACE_MARGIN * 120 - 1
            assert f.box[0] <= fx0 - m and f.box[2] >= fx1 + m and f.box[1] <= fy0 - m and f.box[3] >= fy1 + m
        assert (f.box[2] - f.box[0]) * (f.box[3] - f.box[1]) >= 0.66 * 1600 * 1200
        assert "the two faces" in f.reason
    own = next(f for f in found if f.shape == "16:9")
    eye = (sum(f[1] * 0.6 + f[3] * 0.4 for f in faces) / 2 - own.box[1]) / (own.box[3] - own.box[1])
    assert eye < 0.5 and "upper" in own.reason


def test_a_face_never_cut(monkeypatch):
    """A face at the very edge: shapes that would cut it are left out rather than cut it."""
    face = (1450.0, 100.0, 1590.0, 260.0)
    monkeypatch.setattr(_framing, "find_faces", lambda img: [face])
    found, _ = _framing.suggest(coloured(1600, 1200), (0, 0, 1600, 1200))
    for f in found:
        assert f.box[2] >= face[2] and f.box[0] <= face[0] and f.box[1] <= face[1] and f.box[3] >= face[3]


def test_the_face_detector_ships_with_opencv_and_runs_offline():
    assert _framing.find_faces(coloured(640, 480)) == []
    assert not _framing._faces_detector().empty()


def test_framing_through_the_service(archive, ctx):
    pid = archive("ball.jpg", scene(1600, 1200, 450, 500, 90))
    out = edits.find_crop_suggestions(ctx, pid, ["framing"])
    assert out["suggestions"] and all(s["kind"] == "framing" for s in out["suggestions"])
    for s in out["suggestions"]:
        c = s["crop"]
        assert c["left"] * 1600 <= 360 and c["right"] * 1600 >= 540 and c["top"] * 1200 <= 410
        assert edits.add_edit(ctx, [pid], {"kind": "crop", "params": c})["changed"] == 1


# -- read only and timing -------------------------------------------------------

def test_never_writes_the_file(archive, ctx):
    pid = archive("scan_002.jpg", scan(2.0, (250, 250, 250)))
    path = archive.root / "scan_002.jpg"  # type: ignore[attr-defined]
    edits.add_edit(ctx, [pid], {"kind": "straighten", "params": {"angle": 4}})
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    listed = edits.get_edits(ctx, pid)
    edits.find_crop_suggestions(ctx, pid)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert edits.get_edits(ctx, pid) == listed


def test_timing_at_preview_size(archive, ctx):
    pid = archive("big.jpg", scene(4000, 3000, 1200, 1300, 220))
    edits.add_edit(ctx, [pid], {"kind": "straighten", "params": {"angle": 5}})
    edits.find_crop_suggestions(ctx, pid)                 # the base copy decoded, the detector loaded
    t = time.perf_counter()
    edits.find_crop_suggestions(ctx, pid, ["corners"])
    assert time.perf_counter() - t < 0.3
    t = time.perf_counter()
    out = edits.find_crop_suggestions(ctx, pid, ["corners", "framing"])
    assert time.perf_counter() - t < 0.6
    assert {s["kind"] for s in out["suggestions"]} == {"corners", "framing"}
    t = time.perf_counter()
    out = edits.find_crop_suggestions(ctx, pid)                   # with the print finder
    assert time.perf_counter() - t < 3.0
    assert {s["kind"] for s in out["suggestions"]} == {"corners", "framing"}
