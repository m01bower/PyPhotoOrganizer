"""Time limits for the editor's slider and for saving an edit (opt-in: PYPHOTO_PERF=1, see __init__).

What each limit protects is also checked by work counted in the default suite:
tests/modules/edits/test_edits_real.py (the slider never decodes the file again) and
tests/modules/images/test_edited_copy.py (a reduced decode; a HEIC's working copy reused)."""
from __future__ import annotations

import io
import time

from PIL import Image

from core.edits import service as edits
from core.images import service as images
from tests.modules.edits import test_edits_real as edits_tests
from tests.modules.images import test_edited_copy as copy_tests
from tests.modules.images import test_images_real as images_tests
from tests.perf import perf_only

pytestmark = perf_only

edits_archive = edits_tests.archive
images_archive = images_tests.archive
ctx = images_tests.ctx


def test_a_slider_move_draws_in_under_a_fifth_of_a_second(edits_archive, ctx):
    pid = edits_archive("big.jpg", size=(4000, 3000))
    edits.preview_edit(ctx, pid, [edits_tests.BRIGHT])                # base copy decoded and kept
    start = time.perf_counter()
    for amount in (10, 20, 30):
        edits.preview_edit(ctx, pid, [*edits_tests.SLIDER, {"kind": "brightness", "params": {"amount": amount}}])
    assert (time.perf_counter() - start) / 3 < 0.2


def test_saving_an_edit_on_a_48_mp_jpeg_draws_thumbnails_in_under_half_a_second(images_archive, ctx):
    pid, _ = copy_tests.big_jpeg(images_archive)
    images.get_thumbnail(ctx, pid, "small")                           # the grid showed it before the edit
    seconds = copy_tests.save_time(ctx, images_archive.db, pid)
    assert seconds < 0.5, seconds


def test_saving_an_edit_on_a_heic_draws_thumbnails_in_under_half_a_second(images_archive, ctx):
    pid, _ = copy_tests.big_heic(images_archive)
    images.get_image(ctx, pid, "screen")                              # open in the large view before editing
    seconds = copy_tests.save_time(ctx, images_archive.db, pid)
    assert seconds < 0.5, seconds
    with Image.open(io.BytesIO(images.get_thumbnail(ctx, pid, "large")["data"])) as t:
        assert max(t.size) == 800
