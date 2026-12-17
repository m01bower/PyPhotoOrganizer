"""Photo Review's sidebar right after a first import, every module real (CC-015): an import whose
photos include some with weak dates (a date only in the file name) shows all of them under Recent
imports and under its session, the same number All photos shows, while the weak ones also wait in
Needs review."""
from __future__ import annotations

import pytest

from core.filters import service as filters
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")


def _count(ctx, node_ref: str) -> int:
    return filters.list_photos(ctx, filters.get_node_filter(ctx, node_ref), page_size=1)["total"]


def test_recent_imports_show_every_photo_of_the_first_import(tmp_path, ctx):
    real_import.start(tmp_path / "real")
    try:
        card = tmp_path / "card"
        for i in range(4):
            make_photo(card / f"IMG_{i:04d}.JPG", taken=f"2019-0{i + 1}-10 10:00:00", seed=f"cam{i}")
        make_photo(card / "20210714_183022.jpg", taken=None, seed="weak1", size=(1600, 1200))
        ids = real_import.run(ctx, card)
        assert len(ids) == 5

        waiting = {n["label"]: n["count"] for n in filters.list_tree_nodes(ctx, "needs_review")["items"]}
        assert sum(waiting.values()) >= 1          # the photo dated by its file name waits in Needs review

        library = {n["node_ref"]: n["count"] for n in filters.list_tree_nodes(ctx, "library")["items"]}
        assert library["library:all"] == library["library:recent"] == 5
        assert _count(ctx, "library:recent") == 5
        sessions = filters.list_tree_nodes(ctx, "library", "library:recent")["items"]
        assert [s["count"] for s in sessions] == [5]
        assert _count(ctx, sessions[0]["node_ref"]) == 5
    finally:
        runtime.stop_engine()
