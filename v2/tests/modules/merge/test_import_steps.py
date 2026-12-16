"""Import steps 6 and 7 on real files read by ExifTool."""
from __future__ import annotations

import json

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.merge import service as merge
from tests.modules.merge import _data
from tests.photo_factory import make_photo, make_sidecar


def _resolutions(pid: int) -> dict[str, dict]:
    return {r["field"]: dict(r) for r in _data.rows("SELECT * FROM MetadataResolutions WHERE photo_id = ?", (pid,))}


def _staging(sid: int):
    return _data.rows("SELECT * FROM ImportStaging WHERE id = ?", (sid,))[0]


def test_the_copy_with_the_better_date_is_kept(engine, ctx, tmp_path):
    s = _data.session()
    pid = _data.photo_id("h1")
    undated = _data.copy(s, make_photo(tmp_path / "a/IMG_1.jpg", seed="x", taken=None), pid=pid, group="g1", score=30)
    dated = _data.copy(s, make_photo(tmp_path / "b/IMG_1.jpg", seed="x"), pid=pid, group="g1", score=95)
    alone = _data.copy(s, make_photo(tmp_path / "c/IMG_2.jpg"), pid=_data.photo_id("h2"), group="g2", score=80)
    out = merge.run_choose_step(ctx, s, 100)
    assert out == {"done": 3, "remaining": 0, "failed": []}
    assert (_staging(dated)["is_kept"], _staging(dated)["keep_reason"], _staging(dated)["step"]) == (1, "best_own_date", "chosen")
    assert (_staging(undated)["is_kept"], _staging(undated)["status"]) == (0, "NotKept")
    assert _staging(alone)["keep_reason"] == "only_copy"


def test_a_tie_keeps_the_copy_with_most_metadata_and_an_operator_choice_stays(engine, ctx, tmp_path):
    s = _data.session()
    pid = _data.photo_id("h1")
    bare = _data.copy(s, make_photo(tmp_path / "a/1.jpg", seed="x", camera=None), pid=pid, group="g1", score=90)
    rich = _data.copy(s, make_photo(tmp_path / "b/1.jpg", seed="x", tags=["Trips|Italy"], title="Siena"),
                      pid=pid, group="g1", score=90)
    pid2 = _data.photo_id("h2")
    mine = _data.copy(s, make_photo(tmp_path / "c/2.jpg", seed="y"), pid=pid2, group="g2", score=10, kept=True,
                      reason="operator")
    _data.copy(s, make_photo(tmp_path / "d/2.jpg", seed="y"), pid=pid2, group="g2", score=99)
    merge.run_choose_step(ctx, s, 100)
    assert _staging(rich)["keep_reason"] == "most_metadata" and not _staging(bare)["is_kept"]
    assert _staging(mine)["keep_reason"] == "operator"


def test_steps_work_in_batches_and_check_the_session(engine, ctx, tmp_path):
    s = _data.session()
    for i in range(3):
        _data.copy(s, make_photo(tmp_path / f"{i}.jpg"), pid=_data.photo_id(f"h{i}"), group=f"g{i}", score=90)
    assert merge.run_choose_step(ctx, s, 2)["remaining"] == 1
    assert merge.run_choose_step(ctx, s, 2) == {"done": 1, "remaining": 0, "failed": []}
    with pytest.raises(ServiceError) as e:
        merge.run_merge_step(ctx, "no-such-session", 10)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_gaps_fill_from_every_copy_and_say_where_from(engine, ctx, tmp_path):
    s = _data.session()
    pid = _data.photo_id("h1")
    kept = _data.copy(s, make_photo(tmp_path / "card/1.jpg", seed="x", tags=["Trips|Italy"]), pid=pid, group="g",
                      score=95)
    with_caption = _data.copy(s, make_photo(tmp_path / "laptop/1.jpg", seed="x", tags=["Italy", "Boats"],
                                            extra={"XMP-dc:Description": "Grand Canal"}), pid=pid, group="g", score=50)
    with_gps = _data.copy(s, make_photo(tmp_path / "phone/1.jpg", seed="x", gps=(45.4371, 12.3326)),
                          pid=pid, group="g", score=40)
    merge.run_choose_step(ctx, s, 100)
    assert merge.run_merge_step(ctx, s, 100) == {"done": 3, "remaining": 0, "failed": []}
    res = _resolutions(pid)
    assert json.loads(res["caption"]["value_taken"]) == "Grand Canal"
    assert res["caption"]["source_staging_id"] == with_caption and res["caption"]["rule"] == "fill_blank"
    place = json.loads(res["place"]["value_taken"])
    assert res["place"]["source_staging_id"] == with_gps and abs(place["lat"] - 45.4371) < 1e-6
    assert json.loads(res["tags"]["value_taken"]) == ["Boats", "Trips|Italy"]     # Italy is the same tag as Trips|Italy
    assert res["tags"]["rule"] == "larger_set"
    assert {r["step"] for r in _data.rows("SELECT step FROM ImportStaging")} == {"merged"}
    assert _data.rows("SELECT * FROM PhotoIssues") == [] and _staging(kept)["is_kept"] == 1
    page = merge.list_metadata_resolutions(ctx, pid)["items"]
    caption = next(r for r in page if r["field"] == "caption")
    assert caption["source_label"] == f"Copy from {str(tmp_path / 'laptop')}" and caption["value"] == "Grand Canal"


def test_conflicting_captions_are_flagged_and_never_chosen(engine, ctx, tmp_path):
    s = _data.session()
    pid = _data.photo_id("h1")
    _data.copy(s, make_photo(tmp_path / "a/1.jpg", seed="x", extra={"XMP-dc:Description": "Siena"}), pid=pid,
               group="g", score=95)
    _data.copy(s, make_photo(tmp_path / "b/1.jpg", seed="x", extra={"XMP-dc:Description": "Florence"}), pid=pid,
               group="g", score=50)
    _data.copy(s, make_photo(tmp_path / "c/1.jpg", seed="x", extra={"XMP-dc:Description": "SIENA  "}), pid=pid,
               group="g", score=40)
    merge.run_choose_step(ctx, s, 100)
    merge.run_merge_step(ctx, s, 100)
    assert "caption" not in _resolutions(pid)
    [issue] = _data.rows("SELECT * FROM PhotoIssues WHERE photo_id = ?", (pid,))
    assert issue["issue"] == "metadata_conflict" and json.loads(issue["detail"]) == {"fields": ["caption"]}


def test_a_shortened_caption_takes_the_longer(engine, ctx, tmp_path):
    s = _data.session()
    pid = _data.photo_id("h1")
    _data.copy(s, make_photo(tmp_path / "a/1.jpg", seed="x", extra={"XMP-dc:Description": "Siena from the"}),
               pid=pid, group="g", score=95)
    _data.copy(s, make_photo(tmp_path / "b/1.jpg", seed="x", extra={"XMP-dc:Description": "Siena from the tower"}),
               pid=pid, group="g", score=50)
    merge.run_choose_step(ctx, s, 100)
    merge.run_merge_step(ctx, s, 100)
    res = _resolutions(pid)["caption"]
    assert json.loads(res["value_taken"]) == "Siena from the tower" and res["rule"] == "longer_text"


def test_file_and_sidecar_that_disagree_set_one_flag(engine, ctx, tmp_path):
    s = _data.session()
    pid = _data.photo_id("h1")
    photo = make_photo(tmp_path / "a/1.jpg", extra={"XMP-dc:Description": "Rialto"})
    side = make_sidecar(photo, "xmp", **{"XMP-dc:Description": "Ponte di Rialto bridge", "XMP-dc:Title": "Rialto"})
    kept = _data.copy(s, photo, pid=pid, group="g", score=95, sidecar=side)
    merge.run_choose_step(ctx, s, 100)
    merge.run_merge_step(ctx, s, 100)
    assert _staging(kept)["sidecar_conflict"] == 1
    [issue] = _data.rows("SELECT * FROM PhotoIssues WHERE photo_id = ?", (pid,))
    assert issue["issue"] == "sidecar_conflict" and json.loads(issue["detail"]) == {"fields": ["caption"]}
    res = _resolutions(pid)
    assert "caption" not in res and json.loads(res["title"]["value_taken"]) == "Rialto"
    assert res["title"]["source_kind"] == "sidecar" and res["title"]["sidecar_id"] is not None


def test_a_new_copy_of_an_archived_photo_fills_its_gaps(engine, ctx, tmp_path):
    archive, _ = _data.roots(tmp_path)
    pid = _data.archived(tmp_path, archive, "IMG_1.jpg")
    s = _data.session()
    incoming = _data.copy(s, make_photo(tmp_path / "old/IMG_1.jpg", extra={"XMP-dc:Description": "Lake"}),
                          pid=pid, group="g", score=50)
    merge.run_choose_step(ctx, s, 100)
    assert _staging(incoming)["status"] == "NotKept" and _staging(incoming)["keep_reason"] is None
    merge.run_merge_step(ctx, s, 100)
    assert _data.rows("SELECT caption FROM PhotoFields WHERE photo_id = ?", (pid,))[0][0] == "Lake"
    folders = [r[0] for r in _data.rows("SELECT folder_path FROM PhotoFolders WHERE photo_id = ? AND is_original = 0",
                                        (pid,))]
    assert folders == [str(tmp_path / "old")]
    assert _data.rows("SELECT COUNT(*) FROM ChangeLog WHERE target_id = ? AND field = 'caption'", (str(pid),))[0][0] == 1
