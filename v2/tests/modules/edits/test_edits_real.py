"""C12 real code: instructions, Undo and Redo, turns, previews and the pixel analysers on real files."""
from __future__ import annotations

import hashlib
import io
import json

import numpy as np
import pytest
from PIL import Image, ImageDraw

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.db.connection import utc_now
from core.edits import _analyse, _draw, _store
from core.edits import service as edits
from core.images import service as images
from core.shared import fakes, runtime, storage
from tests.photo_factory import make_photo

BRIGHT = {"kind": "brightness", "params": {"amount": 20}}


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def archive(tmp_path):
    """A real engine with one archive root; returns a helper that files a photo (or a given picture)."""
    fakes.reset()
    _draw.forget()
    db = create_database(tmp_path / "real.db")
    runtime.start_engine(db, standins=set())
    # no write job starting at once: queued writes stay in PendingFileWrites for the tests to see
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

    def add(name: str, *, picture: Image.Image | None = None, orientation: int = 1, media_kind: str = "photo",
            **kw) -> int:  # type: ignore[no-untyped-def]
        path = root / name
        if media_kind == "video":
            path.write_bytes(b"\x00\x00\x00\x18ftypmp42 not a real movie")
        elif picture is not None:
            picture.save(path, "JPEG", quality=95)
        else:
            make_photo(path, **kw)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()

        def write(c):  # type: ignore[no-untyped-def]
            pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)", (digest, now)).lastrowid
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, root_id) "
                      "VALUES (?,?,?,?,?,?)", (digest, path.stat().st_size, name, name, pid, root_id))
            c.execute("INSERT INTO PhotoFields (photo_id, media_kind, orientation) VALUES (?,?,?)",
                      (pid, media_kind, orientation))
            return pid
        return int(db.write(write))

    add.db = db  # type: ignore[attr-defined]
    yield add
    runtime.stop_engine()


def _rows(db, sql, *args):  # type: ignore[no-untyped-def]
    return [tuple(r) for r in db.query(sql, args)]


def _pixels(img) -> np.ndarray:  # type: ignore[no-untyped-def]
    return np.asarray(Image.open(io.BytesIO(img["data"])).convert("RGB"), dtype=np.float32)


# -- instructions and Undo -------------------------------------------------

def test_changes_are_audited_queued_and_raise_the_thumbnail_version(archive, ctx):
    pid = archive("a.jpg", size=(400, 300))
    db = archive.db
    images.get_thumbnail(ctx, pid, "small")
    version = db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,))[0]
    assert edits.add_edit(ctx, [pid], BRIGHT)["changed"] == 1
    assert db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,))[0] == version + 1
    assert ("edits",) in _rows(db, "SELECT field FROM PendingFileWrites WHERE photo_id = ?", pid)
    old, new = db.query_one("SELECT old_value, new_value FROM ChangeLog WHERE field = 'edits'")
    assert json.loads(old) == [] and [e["kind"] for e in json.loads(new)] == ["brightness"]
    edits.update_orientation(ctx, [pid], 1)
    assert ("orientation",) in _rows(db, "SELECT field FROM PendingFileWrites WHERE photo_id = ?", pid)
    assert db.query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (pid,))[0] == 6


def test_setting_the_same_value_changes_nothing(archive, ctx):
    pid = archive("a.jpg", size=(200, 150))
    edits.add_edit(ctx, [pid], BRIGHT)
    e = edits.get_edits(ctx, pid)["edits"][0]
    before = archive.db.query_one("SELECT COUNT(*) FROM ChangeLog")[0]
    edits.update_edit(ctx, pid, e["edit_id"], {"amount": 20})
    assert archive.db.query_one("SELECT COUNT(*) FROM ChangeLog")[0] == before


def test_undo_marks_undone_and_a_new_change_drops_it(archive, ctx):
    pid = archive("a.jpg", size=(200, 150))
    db = archive.db
    edits.add_edit(ctx, [pid], BRIGHT)
    edits.undo_edit(ctx, pid)
    assert _rows(db, "SELECT state FROM PhotoEdits WHERE photo_id = ?", pid) == [("undone",)]
    edits.restore_edit(ctx, pid)
    assert _rows(db, "SELECT state FROM PhotoEdits WHERE photo_id = ?", pid) == [("active",)]
    edits.undo_edit(ctx, pid)
    edits.add_edit(ctx, [pid], {"kind": "quick_fix", "params": {}})
    assert _rows(db, "SELECT kind, state FROM PhotoEdits WHERE photo_id = ?", pid) == [("quick_fix", "active")]
    assert not edits.get_edits(ctx, pid)["can_redo"]


def test_update_remove_and_back_to_original_undo_exactly(archive, ctx):
    pid = archive("a.jpg", size=(200, 150))
    edits.add_edit(ctx, [pid], BRIGHT)
    edits.add_edit(ctx, [pid], {"kind": "crop", "params": {"shape": "4:3", "left": 0.1, "top": 0.1,
                                                          "right": 0.9, "bottom": 0.7}})
    edits.update_orientation(ctx, [pid], 3)
    first = edits.get_edits(ctx, pid)
    bright, crop = first["edits"]
    assert crop["name"] == "Crop 4:3 tall" and bright["name"] == "Brightness +20"
    edits.update_edit(ctx, pid, bright["edit_id"], {"amount": -5})
    edits.remove_edit(ctx, pid, crop["edit_id"])
    edits.delete_edits(ctx, [pid])
    gone = edits.get_edits(ctx, pid)
    assert gone["edits"] == [] and gone["quarter_turns"] == 0
    edits.undo_edit(ctx, pid)                                    # Back to the original
    assert [e["params"] for e in edits.get_edits(ctx, pid)["edits"]] == [{"amount": -5}]
    assert edits.get_edits(ctx, pid)["quarter_turns"] == 3
    edits.undo_edit(ctx, pid)                                    # remove
    edits.undo_edit(ctx, pid)                                    # update
    assert edits.get_edits(ctx, pid)["edits"] == first["edits"]  # same IDs, settings and order
    edits.undo_edit(ctx, pid)                                    # turn
    assert edits.get_edits(ctx, pid)["quarter_turns"] == 0
    for _ in range(4):
        edits.restore_edit(ctx, pid)
    again = edits.get_edits(ctx, pid)
    assert again["edits"] == [] and again["quarter_turns"] == 0 and not again["can_redo"]


def test_redo_skips_photos_changed_again_after_undo(archive, ctx):
    a, b = archive("a.jpg", size=(200, 150)), archive("b.jpg", size=(200, 150))
    edits.add_edit(ctx, [a, b], BRIGHT)
    assert edits.undo_edit(ctx, a)["changed"] == 2
    edits.add_edit(ctx, [a], {"kind": "quick_fix", "params": {}})
    assert edits.restore_edit(ctx, b)["changed"] == 1
    assert [e["kind"] for e in edits.get_edits(ctx, a)["edits"]] == ["quick_fix"]
    assert [e["kind"] for e in edits.get_edits(ctx, b)["edits"]] == ["brightness"]


def test_underwater_instruction_cannot_be_changed_here(archive, ctx):
    pid = archive("a.jpg", size=(200, 150))
    archive.db.write(lambda c: c.execute(
        "INSERT INTO PhotoEdits (photo_id, position, kind, params, request_id, created_timestamp) "
        "VALUES (?, 1, 'underwater', '{}', 'r', ?)", (pid, utc_now())))
    e = edits.get_edits(ctx, pid)["edits"][0]
    assert e["name"] == "Underwater fix"
    with pytest.raises(ServiceError) as err:
        edits.update_edit(ctx, pid, e["edit_id"], {})
    assert err.value.code is ErrorCode.CONFLICT


def test_quarter_turns_follow_the_flag_as_imported():
    assert [_store.turn(1, k) for k in range(4)] == [1, 6, 3, 8]
    assert _store.turn(6, 1) == 3 and _store.turn(2, 2) == 4
    assert _store.turns_between(6, 1) == 3 and _store.turns_between(8, 8) == 0


def test_a_photo_imported_turned_counts_turns_from_there(archive, ctx):
    pid = archive("a.jpg", size=(200, 150), orientation=6)
    assert edits.get_edits(ctx, pid)["quarter_turns"] == 0
    edits.update_orientation(ctx, [pid], 1)
    assert edits.get_edits(ctx, pid)["quarter_turns"] == 1
    edits.delete_edits(ctx, [pid])
    assert archive.db.query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (pid,))[0] == 6


# -- pictures --------------------------------------------------------------

SLIDER = [{"kind": "straighten", "params": {"angle": 2.0}}, {"kind": "quick_fix", "params": {}},
          {"kind": "contrast", "params": {"amount": 15}}, {"kind": "saturation", "params": {"amount": 10}}]


def test_preview_is_turned_sized_and_drawn_from_its_base_copy(archive, ctx, monkeypatch):
    pid = archive("big.jpg", size=(4000, 3000))
    first = edits.preview_edit(ctx, pid, [])
    assert (first["width"], first["height"]) == (1600, 1200)
    edits.update_orientation(ctx, [pid], 1)
    turned = edits.preview_edit(ctx, pid, [], "medium")
    assert (turned["width"], turned["height"]) == (300, 400)
    edits.preview_edit(ctx, pid, [BRIGHT])                       # base copy decoded and kept
    # A slider move draws on the kept screen-size copy and never decodes the file again. The work is
    # counted, not timed, so a busy machine cannot fail it; the 0.2 s limit is in tests/perf (PYPHOTO_PERF=1).
    decodes: list[object] = []
    real = _draw._decode
    monkeypatch.setattr(_draw, "_decode", lambda *a: decodes.append(a) or real(*a))
    for amount in (10, 20, 30):
        moved = edits.preview_edit(ctx, pid, [*SLIDER, {"kind": "brightness", "params": {"amount": amount}}])
        assert max(moved["width"], moved["height"]) <= _draw.BASE_SIDE
    assert decodes == []
    assert max(_draw.base(pid).size) == _draw.BASE_SIDE


def test_preview_checks_its_input(archive, ctx):
    pid = archive("a.jpg", size=(200, 150))
    vid = archive("v.mp4", media_kind="video")
    for args in ((pid, [{"kind": "sharpen", "params": {}}]), (pid, [], "phone"), (vid, [])):
        with pytest.raises(ServiceError) as e:
            edits.preview_edit(ctx, *args)
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_brightness_preview_is_brighter(archive, ctx):
    pid = archive("a.jpg", size=(400, 300))
    plain = _pixels(edits.preview_edit(ctx, pid, []))
    bright = _pixels(edits.preview_edit(ctx, pid, [{"kind": "brightness", "params": {"amount": 40}}]))
    assert bright.mean() > plain.mean() * 1.2


def test_quick_fix_and_auto_enhance_widen_a_dull_photo():
    rng = np.random.default_rng(1)
    dull = Image.fromarray((100 + rng.random((300, 400, 3)) * 40).astype(np.uint8), "RGB")
    fixed = np.asarray(_draw.apply(dull, [("quick_fix", {})]), dtype=np.float32)
    assert fixed.std() > np.asarray(dull, dtype=np.float32).std() * 2
    dark = Image.fromarray((20 + rng.random((300, 400, 3)) * 40).astype(np.uint8), "RGB")
    assert np.asarray(_draw.apply(dark, [("auto_enhance", {})])).mean() > np.asarray(dark).mean() * 1.3


def _face(red: bool = True) -> Image.Image:
    img = Image.new("RGB", (800, 600), (205, 160, 130))           # skin
    d = ImageDraw.Draw(img)
    for cx in (330, 470):
        d.ellipse((cx - 30, 270, cx + 30, 310), fill=(245, 245, 240))   # white of the eye
        d.ellipse((cx - 14, 276, cx + 14, 304), fill=(80, 60, 40))      # iris
        d.ellipse((cx - 8, 282, cx + 8, 298), fill=(200, 30, 35) if red else (15, 10, 10))
    return img


def test_red_eyes_are_found_in_pairs_and_fixed(archive, ctx):
    pid = archive("flash.jpg", picture=_face())
    found = edits.find_red_eyes(ctx, pid)
    assert found["total"] == 2
    xs = sorted(e["x"] for e in found["items"])
    assert abs(xs[0] - 330 / 800) < 0.01 and abs(xs[1] - 470 / 800) < 0.01
    assert all(e["confidence"] >= 0.8 for e in found["items"])
    assert edits.find_red_eyes(ctx, archive("plain.jpg", picture=_face(red=False)))["total"] == 0
    page = edits.find_red_eyes(ctx, pid, page_size=1)
    assert len(page["items"]) == 1 and page["next_cursor"]
    eyes = [{k: e[k] for k in ("x", "y", "radius")} for e in found["items"]]
    fixed = np.asarray(_draw.apply(_face(), [("red_eye", {"eyes": eyes})]), dtype=np.float32)
    pupil = fixed[285:295, 325:335]
    assert pupil[..., 0].mean() < 80
    assert np.abs(fixed[100:150, 100:150] - np.asarray(_face(), dtype=np.float32)[100:150, 100:150]).max() == 0


def _horizon(tilt: float) -> Image.Image:
    img = Image.new("RGB", (1200, 900), (120, 170, 230))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 450, 1200, 900), fill=(40, 90, 60))
    for y in (600, 700, 800):
        d.line((0, y, 1200, y), fill=(200, 200, 160), width=3)
    img = img.rotate(tilt, resample=Image.Resampling.BICUBIC)   # counter-clockwise
    return img.crop((200, 150, 1000, 750))


@pytest.mark.parametrize("tilt", [-6.0, -2.5, 3.0, 8.0])
def test_auto_straighten_finds_the_tilt(tilt):
    found = _analyse.straighten_angle(_horizon(tilt))
    assert found["confident"] and abs(found["angle"] - tilt) < 0.5


def test_level_and_featureless_photos(archive, ctx):
    assert _analyse.straighten_angle(_horizon(0.0)) == {"angle": 0.0, "confident": True}
    assert _analyse.straighten_angle(Image.new("RGB", (400, 300), (90, 90, 90)))["confident"] is False
    pid = archive("tilted.jpg", picture=_horizon(4.0))
    assert abs(edits.get_straighten_angle(ctx, pid)["angle"] - 4.0) < 0.5


# -- Apply rotations -------------------------------------------------------

def _prior_root(db, tmp_path):  # type: ignore[no-untyped-def]
    (tmp_path / "prior").mkdir()

    def add(c):  # type: ignore[no-untyped-def]
        rid = c.execute("INSERT INTO StorageRoots (kind, name, created_timestamp) VALUES ('prior_revision', 'Prior', ?)",
                        (utc_now(),)).lastrowid
        c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                  (rid, storage.machine_id(), str(tmp_path / "prior")))
    db.write(add)


def _current(db, pid):  # type: ignore[no-untyped-def]
    return db.query_one("SELECT * FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS "
                        "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash)", (pid,))


def test_apply_rotations_turns_and_straightens_the_pixels_of_a_new_revision(archive, ctx, tmp_path):
    a, b, c = (archive(f"{n}.jpg", size=(200, 150)) for n in "abc")
    _prior_root(archive.db, tmp_path)
    edits.update_orientation(ctx, [a], 1)
    edits.add_edit(ctx, [b], {"kind": "straighten", "params": {"angle": 1.5}})
    edits.add_edit(ctx, [b], BRIGHT)
    p = edits.preview_apply_rotations(ctx, ["quarter_turns", "straighten"])
    assert (p["files"], p["quarter_turns"], p["straightens"]) == (2, 1, 1)
    assert [s["file_name"] for s in p["sample"]] == ["a.jpg", "b.jpg"]
    assert edits.preview_apply_rotations(ctx, ["straighten"], [a, c])["files"] == 0
    old_a, old_b = _current(archive.db, a), _current(archive.db, b)
    job = edits.start_apply_rotations(ctx, ["quarter_turns", "straighten"])
    assert runtime.jobs().wait(job) == "succeeded"
    assert runtime.jobs().get_job(ctx, job)["result"] == {"changed": 2, "failed": []}
    new_a, new_b = _current(archive.db, a), _current(archive.db, b)
    assert (new_a["revised_photo"], new_a["revision_reason"]) == (old_a["file_hash"], "apply_rotations")
    assert new_b["revised_photo"] == old_b["file_hash"]
    with Image.open(tmp_path / "archive" / "a.jpg") as img:
        assert img.size == (150, 200) and int(img.getexif().get(0x0112) or 1) == 1      # pixels turned for real
    with Image.open(tmp_path / "archive" / "b.jpg") as img:
        assert img.size[0] < 200                                                    # straightened (edges cut)
    assert (tmp_path / "prior" / "a.jpg").is_file()                                # the old file is kept
    assert not (tmp_path / "archive" / "_Work").exists()                          # no work file left
    assert _rows(archive.db, "SELECT orientation FROM PhotoFields WHERE photo_id IN (?, ?) ORDER BY photo_id", a, b) \
        == [(1,), (1,)]
    assert [e["kind"] for e in edits.get_edits(ctx, b)["edits"]] == ["brightness"]
    assert edits.preview_apply_rotations(ctx, ["quarter_turns", "straighten"])["files"] == 0
    edits.update_orientation(ctx, [a], 1)                                    # a new turn after the Apply counts
    assert edits.preview_apply_rotations(ctx, ["quarter_turns"])["files"] == 1


def test_apply_rotations_with_only_straighten_keeps_the_turn_as_a_flag(archive, ctx, tmp_path):
    pid = archive("a.jpg", size=(200, 150))
    _prior_root(archive.db, tmp_path)
    edits.update_orientation(ctx, [pid], 1)
    edits.add_edit(ctx, [pid], {"kind": "straighten", "params": {"angle": 2}})
    job = edits.start_apply_rotations(ctx, ["straighten"])
    assert runtime.jobs().wait(job) == "succeeded"
    with Image.open(tmp_path / "archive" / "a.jpg") as img:
        assert img.size[0] > img.size[1]                                     # still lying down
    assert _rows(archive.db, "SELECT orientation FROM PhotoFields WHERE photo_id = ?", pid) == [(6,)]


def test_apply_rotations_with_an_unreachable_prior_archive_fails_and_keeps_everything(archive, ctx, tmp_path):
    """CC-026: a prior revisions root this computer does not know the place of is never replaced silently."""
    _prior_root(archive.db, tmp_path)
    archive.db.write(lambda c: c.execute("DELETE FROM RootLocations WHERE root_id IN "
                                         "(SELECT id FROM StorageRoots WHERE kind = 'prior_revision')"))
    pid = archive("a.jpg", size=(200, 150))
    edits.update_orientation(ctx, [pid], 1)
    before = (tmp_path / "archive" / "a.jpg").read_bytes()
    job = edits.start_apply_rotations(ctx, ["quarter_turns"])
    assert runtime.jobs().wait(job) == "succeeded"
    result = runtime.jobs().get_job(ctx, job)["result"]
    assert [(f["id"], f["code"]) for f in result["failed"]] == [(pid, "PRECONDITION_FAILED")]
    assert (tmp_path / "archive" / "a.jpg").read_bytes() == before
    assert _rows(archive.db, "SELECT orientation FROM PhotoFields WHERE photo_id = ?", pid) == [(6,)]


def test_run_set_underwater_keeps_the_instruction_with_the_others(archive, ctx):
    """CC-004 item 18: one 'underwater' row, after the operator's own instructions; Undo takes it back."""
    a, video = archive("a.jpg"), archive("v.mp4", media_kind="video")
    edits.add_edit(ctx, [a], {"kind": "auto_enhance", "params": {}})
    fix = {"water_type": "blue_ocean", "strength": 60}
    r = edits.run_set_underwater(RequestContext.new("job"), [a, video], fix)
    assert r["changed"] == 1 and [(f["id"], f["code"]) for f in r["failed"]] == [(video, "INVALID_INPUT")]
    listed = edits.get_edits(ctx, a)["edits"]
    assert [(e["kind"], e["params"]) for e in listed] == [("auto_enhance", {}), ("underwater", fix)]
    version = archive.db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (a,))[0]
    assert edits.run_set_underwater(ctx, [a], {**fix, "strength": 70})["changed"] == 1
    assert archive.db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (a,))[0] > version
    assert edits.get_edits(ctx, a)["edits"][1]["position"] == 2
    assert edits.run_set_underwater(ctx, [a], None)["changed"] == 1
    assert [e["kind"] for e in edits.get_edits(ctx, a)["edits"]] == ["auto_enhance"]
    assert edits.undo_edit(ctx, a)["changed"] == 1                                  # the removal undone
    assert edits.get_edits(ctx, a)["edits"][1]["params"]["strength"] == 70
    with pytest.raises(ServiceError) as e:
        edits.run_set_underwater(ctx, [a], ["not", "an", "object"])  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT
