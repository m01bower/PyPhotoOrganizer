"""core.shared.edit_maths: the preview (C12) and the thumbnails (C7) draw edits with the same maths."""
from __future__ import annotations

import io

import numpy as np
from PIL import Image

from core.edits import _draw
from core.images import _render
from core.shared import edit_maths
from tests.photo_factory import make_photo

EDITS = [("straighten", {"angle": 3.0}), ("crop", {"left": 0.1, "top": 0.1, "right": 0.9, "bottom": 0.9}),
         ("brightness", {"amount": 20}), ("quick_fix", {}), ("auto_enhance", {}),
         ("red_eye", {"eyes": [{"x": 0.5, "y": 0.5, "radius": 0.05}]}),
         ("underwater", {"water_type": "blue_ocean", "depth": 60, "strength": 80, "warmth": 10, "tint": 0,
                         "brightness": 0, "contrast": 0, "saturation": 0})]


def _pixels(data: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB"), dtype=np.float32)


def test_both_modules_draw_through_the_shared_maths():
    assert _draw.apply is edit_maths.apply
    assert not hasattr(_render, "apply_edits")


def test_thumbnail_matches_the_preview(tmp_path):
    path = make_photo(tmp_path / "p.jpg", size=(360, 240), colour=(40, 110, 160))
    # the preview: the screen-size base copy (no shrinking at this size), drawn and encoded
    drawn = edit_maths.apply(_draw._decode(path, 1), EDITS)
    buf = io.BytesIO()
    drawn.save(buf, "JPEG", quality=_draw.QUALITY)
    thumb = _render.render(path, ["medium"], video=False, orientation=1, edits=EDITS)["medium"]
    a, b = _pixels(buf.getvalue()), _pixels(thumb.data)
    assert a.shape == b.shape
    assert float(np.abs(a - b).mean()) < 2.0                 # JPEG noise only


def test_every_instruction_changes_the_picture():
    noise = np.random.default_rng(3).integers(0, 60, (60, 80, 3))
    img = Image.fromarray((noise + [120, 30, 30]).astype(np.uint8), "RGB")      # dim and red
    for kind, p in EDITS:
        assert edit_maths.apply(img, [(kind, p)]).tobytes() != img.tobytes(), kind
    assert edit_maths.apply(img, [("unknown", {})]) is img
