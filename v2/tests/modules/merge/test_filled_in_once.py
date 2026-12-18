"""Compare's "missing these, they will be filled in" list says each detail once (CC-053): with two photos kept,
the plan fills each of them on its own, and the list showed every line again for the second one."""
from __future__ import annotations

from core.merge import service as merge
from tests.modules.merge import _data


def test_two_kept_photos_list_each_filled_detail_once(engine, ctx, tmp_path):
    archive, _ = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg", taken="2019-06-14T10:00:00")
    b = _data.archived(tmp_path, archive, "B.jpg", taken="2019-06-14T10:00:02", size=(1000, 750))
    c = _data.archived(tmp_path, archive, "C.jpg", taken="2019-06-14T10:00:04", size=(800, 600), caption="Lake")
    gid = _data.duplicate_group([a, b, c], bits=9, kind="similar")
    v = merge.get_merge_view(ctx, "similar_group", gid, [a, b])
    assert [(f["field"], f["value"], f["source"]) for f in v["filled_in"]] == [("caption", "Lake", f"photo:{c}")]
    one = merge.get_merge_view(ctx, "similar_group", gid, [a])
    assert [f["field"] for f in one["filled_in"]] == ["caption"]
