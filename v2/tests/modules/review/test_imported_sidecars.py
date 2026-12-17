"""An imported photo's sidecars show in its details. Import records a sidecar against the staged
file (the photo is not known yet when it is found), so review finds it through the kept copy.
A real import of made-up files, every module real."""
from __future__ import annotations

import pytest

import core.review.service as review
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo, make_sidecar

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")


@pytest.fixture
def db(tmp_path):
    yield real_import.start(tmp_path)
    runtime.stop_engine()


def test_an_imported_photos_sidecar_is_listed(db, ctx, tmp_path):
    card = tmp_path / "card"
    make_sidecar(make_photo(card / "IMG_0001.jpg"), "xmp", **{"xmp:Rating": 4})
    make_photo(card / "IMG_0002.jpg", seed="b", taken="2019-06-14 11:00:00")
    ids = real_import.run(ctx, card)
    assert db.query_one("SELECT COUNT(*) FROM Sidecars WHERE photo_id IS NOT NULL")[0] == 0    # as import leaves it
    assert review.get_date_review(ctx, ids["IMG_0001.jpg"])["sidecars"] == \
        [{"file_name": "IMG_0001.xmp", "kind": "xmp", "strength": "locked", "stale": False}]
    assert review.get_date_review(ctx, ids["IMG_0002.jpg"])["sidecars"] == []
