"""CC-093: the owner's corrections to similar groups are written down with their numbers for 4.0."""
from __future__ import annotations

import json

from core.merge import service as merge
from core.shared import runtime
from tests.modules.merge import _data


def _made_with(gid: int) -> None:
    runtime.db().write(lambda c: c.execute(
        "UPDATE SimilarGroups SET made_with = '{\"threshold_bits\": 10, \"time_window_seconds\": 10}' WHERE id = ?", (gid,)))


def test_keep_all_logs_seconds_hash_place_camera_and_settings(engine, ctx, tmp_path):
    archive, _ = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg", taken="2019-06-14T10:00:00")
    b = _data.archived(tmp_path, archive, "B.jpg", taken="2019-06-14T10:00:04")

    def facts(c):
        c.execute("UPDATE UniquePhotos SET perceptual_hash = CASE photo_id WHEN ? THEN 0 ELSE 7 END", (a,))
        c.execute("UPDATE PhotoFields SET camera_make = 'Apple', camera_model = 'iPhone 12'")
        for pid, lat in ((a, 36.7465), (b, 36.7474)):     # about 100 m apart
            c.execute("INSERT INTO PhotoGPS (photo_id, latitude, longitude, precision, status, method, created_timestamp) "
                      "VALUES (?, ?, -3.8791, 'exact', 'approved', 'camera', 'now')", (pid, lat))
    runtime.db().write(facts)
    gid = _data.duplicate_group([a, b], bits=3, kind="similar")
    _made_with(gid)
    merge.approve_merge(ctx, "similar_group", gid, [a, b], {})
    [r] = _data.rows("SELECT * FROM SimilarCorrections")
    assert (r["action"], r["photo_id"], r["other_photo_id"], r["group_kind"]) == ("keep_all", b, a, "similar")
    assert r["seconds_apart"] == 4 and r["phash_distance"] == 3 and 90 < r["metres_apart"] < 110
    assert (r["same_camera"], r["camera"], r["media_kind"]) == (1, "Apple iPhone 12", "photo")
    assert json.loads(r["made_with"]) == {"threshold_bits": 10, "time_window_seconds": 10}
    assert set(json.loads(r["settings_now"])) == {"threshold_bits", "time_window_seconds"}
    assert r["request_id"] == ctx.request_id


def test_changed_pick_is_logged(engine, ctx, tmp_path):
    archive, _ = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg", taken="2019-06-14T10:00:00")
    b = _data.archived(tmp_path, archive, "B.jpg", taken="2019-06-14T10:00:02")
    gid = _data.duplicate_group([a, b], bits=2, kind="similar")       # the app suggested A
    merge.approve_merge(ctx, "similar_group", gid, [b], {})
    rows = [(r["action"], r["photo_id"], r["other_photo_id"], r["seconds_apart"])
            for r in _data.rows("SELECT * FROM SimilarCorrections")]
    assert rows == [("pick_change", b, a, 2)]
    assert _data.rows("SELECT made_with FROM SimilarCorrections")[0][0] is None   # made before it was written down


def test_agreeing_with_the_suggestion_logs_nothing(engine, ctx, tmp_path):
    archive, _ = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg")
    b = _data.archived(tmp_path, archive, "B.jpg")
    gid = _data.duplicate_group([a, b], kind="similar")
    merge.approve_merge(ctx, "similar_group", gid, [a], {})
    assert _data.rows("SELECT COUNT(*) FROM SimilarCorrections")[0][0] == 0
