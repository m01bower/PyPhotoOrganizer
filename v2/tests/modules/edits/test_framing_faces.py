"""C12 Crop for me, framing: faces are claimed only where there are faces. Generated pictures only.

The operator was told "Puts the two faces on the lower third" of a print on brown wood with no faces
(2026-12-17): the Haar cascade alone fired on 8 of 712 generated pictures with no faces. The fast
tests run the pictures that fooled it (and the one that fooled YuNet at a lower score) plus drawn
faces; the slow test runs 712 held-out pictures with no faces and wants none. Run it with
    PYPHOTO_SLOW=1 ../.venv/bin/python -m pytest -p no:cacheprovider tests/modules/edits/test_framing_faces.py
Drawn faces are not real faces: how many real faces are found is not measured.
"""
from __future__ import annotations

import multiprocessing
import os
import re
from concurrent.futures import ProcessPoolExecutor

import pytest
from PIL import Image

from core.edits import _framing
from tests.modules.edits import face_bench
from tests.modules.edits.print_finder_bench import generate

# Dev cases on which the old detector (Haar alt2, minNeighbors 5) found a face, and wood_dark_45, on
# which YuNet scored 0.87 (below SURE, and the Haar cascade does not agree)
FOOLED = ("wood_light_29", "wood_mid_41", "wood_dark_16", "carpet_14", "fabric_02", "fabric_08", "wood_dark_45")
NO_FACE_WORDS = re.compile(r"^(Centres the main subject|Puts the main subject on the (upper |lower )?(left |right )?third)$")


def _face_words(img: Image.Image) -> list[str]:
    found, _ = _framing.suggest(img, (0, 0, img.width, img.height))
    return [f.reason for f in found if "face" in f.reason]


@pytest.fixture(scope="module")
def fooled() -> list[tuple[str, Image.Image]]:
    by_name = {c.name: c for c in generate.cases("dev")}
    return [(n, face_bench.small(by_name[n].image())) for n in FOOLED]


def test_pictures_that_fooled_the_old_detector_have_no_faces(fooled):
    assert [n for n, img in fooled if _framing.find_faces(img)] == []
    assert [n for n, img in fooled if _face_words(img)] == []


def test_textures_have_no_faces():
    pics = [face_bench.texture(i) for i in range(16)]       # two of each texture
    assert [n for n, img in pics if _framing.find_faces(img)] == []


def test_no_faces_means_the_main_subject(monkeypatch):
    """With no face the reason names the main subject, in the same words wherever it is put."""
    monkeypatch.setattr(_framing, "find_faces", lambda img: [])
    img, _ = face_bench.face_picture(0)
    found, note = _framing.suggest(img, (0, 0, img.width, img.height))
    assert note is None and found
    for f in found:
        assert NO_FACE_WORDS.match(f.reason), f.reason
        assert "face" not in f.reason


@pytest.mark.parametrize("faces,words", [(1, "the face"), (2, "the two faces"), (3, "the three faces"),
                                         (4, "the 4 faces")])
def test_face_words_only_name_faces_that_were_found(monkeypatch, faces, words):
    boxes = [(100.0 + 110 * i, 150.0, 180.0 + 110 * i, 250.0) for i in range(faces)]
    monkeypatch.setattr(_framing, "find_faces", lambda img: boxes)
    img = Image.new("RGB", (640, 480), (120, 120, 120))
    found, _ = _framing.suggest(img, (0, 0, 640, 480))
    assert found and all(words in f.reason for f in found)


def test_drawn_faces_are_found():
    got = total = extra = 0
    for img, truth in face_bench.faces(15):
        boxes = _framing.find_faces(img)
        total += len(truth)
        got += sum(any(face_bench.found(b, t) for b in boxes) for t in truth)
        extra += sum(not any(face_bench.found(b, t) for t in truth) for b in boxes)
    assert extra == 0
    assert got >= 0.8 * total, (got, total)        # 178 of 188 on 100 pictures when written


@pytest.mark.parametrize("look", ["grey", "sepia"])
def test_drawn_faces_in_old_prints_are_found(look):
    """No skin-colour rule: faces in black-and-white and sepia prints count too."""
    got = total = 0
    for img, truth in face_bench.faces(10, look):
        boxes = _framing.find_faces(img)
        total += len(truth)
        got += sum(any(face_bench.found(b, t) for b in boxes) for t in truth)
    assert got >= 0.7 * total, (got, total)        # grey 173, sepia 167 of 188 on 100 pictures when written


def test_a_likely_face_needs_the_cascade_to_agree(monkeypatch):
    plain = Image.new("RGB", (640, 480), (150, 100, 62))
    box = (200.0, 150.0, 300.0, 280.0)
    monkeypatch.setattr(_framing, "_yunet_faces", lambda bgr: [(box, 0.85)])
    assert _framing.find_faces(plain) == []                 # the cascade sees nothing on a plain colour
    monkeypatch.setattr(_framing, "_yunet_faces", lambda bgr: [(box, 0.95)])
    assert _framing.find_faces(plain) == [box]
    monkeypatch.setattr(_framing, "_yunet_faces", lambda bgr: [((200.0, 150.0, 220.0, 170.0), 0.99)])
    assert _framing.find_faces(plain) == []                 # under MIN_FACE of the short side


def test_without_the_model_no_face_is_claimed(monkeypatch, tmp_path):
    monkeypatch.setattr(_framing, "FACE_MODEL", tmp_path / "missing.onnx")
    monkeypatch.setattr(_framing, "_yunet", None)
    img, _ = face_bench.face_picture(0)
    assert _framing.find_faces(img) == []


def test_the_face_model_ships_beside_its_licence():
    assert _framing.FACE_MODEL.is_file()
    assert "MIT License" in _framing.FACE_MODEL.with_suffix(".LICENSE.txt").read_text()


def _count(item: tuple[str, Image.Image]) -> tuple[str, int]:
    return item[0], len(_framing.find_faces(item[1]))


def _named(i: int) -> tuple[str, Image.Image]:
    cases = generate.cases("holdout")
    if i < len(cases):
        return cases[i].name, face_bench.small(cases[i].image())
    return face_bench.texture(i - len(cases), 60_000)


def _one(i: int) -> tuple[str, int]:
    return _count(_named(i))


@pytest.mark.slow
@pytest.mark.skipif(os.environ.get("PYPHOTO_SLOW") != "1", reason="712 generated pictures: set PYPHOTO_SLOW=1")
def test_no_false_faces_on_the_held_out_pictures():
    n = len(generate.cases("holdout")) + 300
    # spawn, not fork: a forked child of a process that has used OpenCV's threads can hang
    with ProcessPoolExecutor(os.cpu_count() or 1, mp_context=multiprocessing.get_context("spawn")) as pool:
        results = list(pool.map(_one, range(n), chunksize=4))
    assert n >= 700
    assert [name for name, k in results if k] == []
