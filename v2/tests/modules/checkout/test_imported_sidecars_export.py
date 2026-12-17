"""An imported photo's own sidecar goes out with it on export. Import records the sidecar against
the staged file, so export finds it through the kept copy. A real import of made-up files, every
module real."""
from __future__ import annotations

import pytest

import core.checkout.service as checkout
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo, make_sidecar

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")


@pytest.fixture
def db(tmp_path):
    yield real_import.start(tmp_path)
    runtime.stop_engine()


def test_export_keeps_the_imported_sidecar(db, ctx, tmp_path):
    card = tmp_path / "card"
    make_sidecar(make_photo(card / "IMG_0001.jpg"), "xmp", **{"xmp:Rating": 4})
    pid = real_import.run(ctx, card)["IMG_0001.jpg"]
    out = tmp_path / "out"
    job = checkout.start_export(ctx, [pid], str(out), mode="original")
    assert runtime.jobs().wait(job, timeout=60) == "succeeded"
    sidecars = sorted(p.name for p in out.rglob("*.xmp"))
    assert len(sidecars) == 1
    assert "<xmp:Rating>4</xmp:Rating>" in next(out.rglob("*.xmp")).read_text(encoding="utf-8")
