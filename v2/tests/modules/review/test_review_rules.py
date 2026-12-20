"""C11 rules on the sample library: what a decision writes, the spot-check, time shifts, Undo,
grouping and filters, related photos and clues (Spec 3, Step 9; D-02, D-29)."""
from __future__ import annotations

import json

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.review import service as review
from core.shared import runtime, storage


@pytest.fixture
def ctx():
    return RequestContext.new("test")


def _err(fn, *args, **kw) -> ErrorCode:
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def _photo(pid):
    db = runtime.db()
    u = db.query_one("SELECT * FROM UniquePhotos WHERE photo_id = ? AND NOT EXISTS (SELECT 1 FROM UniquePhotos n "
                     "WHERE n.revised_photo = UniquePhotos.file_hash)", (pid,))
    f = db.query_one("SELECT taken_local, taken_utc_offset FROM PhotoFields WHERE photo_id = ?", (pid,))
    ud = db.query_one("SELECT * FROM UnreliableDates WHERE photo_id = ? ORDER BY id DESC LIMIT 1", (pid,))
    return u, f, ud


def _decisions(request_id):
    return runtime.db().query("SELECT * FROM ChangeLog WHERE request_id = ? AND field = 'date_decision'",
                              (request_id,))


def test_typed_day_writes_every_date_column_refiles_and_queues_the_write(lib, ctx):
    u0, _, _ = _photo(33)
    old_path = storage.resolve(runtime.db(), 1, u0["relative_path"])
    r = review.set_taken_date(ctx, [33], date={"value": "1987-07-04", "precision": "day"})
    assert r == {"changed": 1, "failed": []}
    u, f, ud = _photo(33)
    assert (u["create_datetime"], u["create_year"], u["create_month"], u["create_day"]) == \
        ("1987-07-04", "1987", "07", "04")
    assert (u["date_score"], u["date_level"], u["date_precision"], u["date_source"]) == (100, 1, "day", "operator")
    assert f["taken_local"] == "1987-07-04"
    assert (ud["review_status"], ud["corrected_date"]) == ("Corrected", "1987-07-04") and ud["correction_timestamp"]
    assert ud["date_score"] == 72 and ud["date_level"] == 2          # the scorer's values stay (C3's columns)
    assert u["relative_path"].startswith("1987/07/04/") and not old_path.exists()
    assert storage.resolve(runtime.db(), 1, u["relative_path"]).is_file()
    assert lib == [([33], ["date"])]
    rows = _decisions(ctx.request_id)
    assert len(rows) == 1 and json.loads(rows[0]["new_value"])["kind"] == "date"
    assert json.loads(rows[0]["old_value"])["taken"] == "1987-08"
    d = review.get_date_review(ctx, 33)
    assert d["issue"] == "none" and d["last_decision"]["kind"] == "date"
    assert "August 1987" in d["last_decision"]["replaced"]


def test_confirmed_year_scores_89_level_2_and_stays_in_its_00_folder(lib, ctx):
    r = review.set_taken_date(ctx, [39], use_suggestion=True)       # suggestion: 1987, year only
    assert r["changed"] == 1
    u, _, ud = _photo(39)
    assert (u["date_score"], u["date_level"], u["date_precision"]) == (89, 2, "year")
    assert ud["review_status"] == "Approved" and ud["corrected_date"] is None
    assert u["relative_path"].startswith("1987/00/00/")
    assert review.get_review_counts(ctx)["needs_review"] == 3      # 40, 41, 42 still wait


def test_waiting_photos_take_the_date_and_missing_ones_fail_one_by_one(lib, ctx):
    r = review.set_taken_date(ctx, [9101, 999_999, 35], date={"value": "2001", "precision": "year"})
    assert r["changed"] == 2                         # a waiting photo is decided where it waits (CC-088)
    assert [(f["id"], f["code"]) for f in r["failed"]] == [(999_999, "NOT_FOUND")]


def test_no_date_moves_a_weak_date_to_0000_and_undo_puts_it_back(lib, ctx):
    before, _, _ = _photo(40)
    assert review.set_no_date(ctx, [40])["changed"] == 1
    u, f, ud = _photo(40)
    assert u["create_datetime"] is None and f["taken_local"] is None and ud["review_status"] == "NoDate"
    assert u["relative_path"].startswith("0000/00/00/")
    assert lib == []                                              # nothing to write for no date
    assert review.undo_last_decision(RequestContext.new("test"))["changed"] == 1
    u, f, ud = _photo(40)
    assert (u["create_datetime"], f["taken_local"], ud["review_status"]) == ("1987", "1987", "Pending")
    assert u["relative_path"].startswith("1987/00/00/")
    undo = runtime.db().query("SELECT * FROM ChangeLog WHERE field = 'date_decision' AND undoes_change_id IS NOT NULL")
    assert len(undo) == 1


def test_undo_refuses_when_a_later_change_touched_the_date(lib, ctx):
    review.set_taken_date(ctx, [35], date={"value": "1987-08-01", "precision": "day"})
    runtime.db().write(lambda c: c.execute("UPDATE PhotoFields SET taken_local = '1990-01-01' WHERE photo_id = 35"))
    assert _err(review.undo_last_decision, RequestContext.new("test")) is ErrorCode.CONFLICT


def test_undo_steps_back_through_decisions_on_one_photo(lib):
    first, second = RequestContext.new("test"), RequestContext.new("test")
    review.set_taken_date(first, [36], date={"value": "1987-08-01", "precision": "day"})
    review.set_taken_date(second, [36], date={"value": "1987-08-02", "precision": "day"})
    assert review.undo_last_decision(second)["changed"] == 1
    assert _photo(36)[1]["taken_local"] == "1987-08-01"
    assert review.undo_last_decision(first)["changed"] == 1
    assert _photo(36)[1]["taken_local"] == "1987-08"
    assert _err(review.undo_last_decision, first) is ErrorCode.CONFLICT


def test_spot_check_queue_decisions_and_dismissal(lib, ctx):
    assert review.get_review_counts(ctx)["spot_check"] == 2
    d = review.get_date_review(ctx, 5)
    assert d["issue"] == "spot_check" and d["in_spot_check"]
    assert review.set_taken_date(ctx, [5], use_suggestion=True)["changed"] == 1   # confirmed: leaves the queue
    assert not review.get_date_review(ctx, 5)["in_spot_check"]
    assert review.remove_from_spot_check(ctx)["changed"] == 1                     # photo 25
    assert review.get_review_counts(ctx)["spot_check"] == 0
    _, _, ud = _photo(25)
    assert ud["flag_reason"] == "spot_check"            # kept for C3's review accuracy
    assert review.undo_last_decision(ctx)["changed"] == 2                         # same request: both undone
    assert review.get_review_counts(ctx)["spot_check"] == 2


def test_spot_check_rate_is_a_recorded_setting(lib, ctx):
    assert review.set_spot_check_rate(ctx, 50) == 50
    assert review.get_spot_check_rate(ctx) == 50
    rows = runtime.db().query("SELECT old_value, new_value FROM ChangeLog WHERE field = 'spot_check_rate'")
    assert [(r[0], r[1]) for r in rows] == [("200", "50")]
    assert _err(review.set_spot_check_rate, ctx, 100_001) is ErrorCode.INVALID_INPUT
    assert _err(review.set_spot_check_rate, ctx, True) is ErrorCode.INVALID_INPUT


def test_time_shift_keeps_offset_and_time_and_is_one_undo(lib, ctx):
    runtime.db().write(lambda c: c.execute("UPDATE PhotoFields SET taken_utc_offset = '+02:00' WHERE photo_id = 20"))
    job = review.start_time_shift(ctx, [19, 20, 43], {"hours": 3, "minutes": -1})
    assert runtime.jobs().wait(job) == "succeeded"
    result = json.loads(runtime.db().query_one("SELECT result FROM Jobs WHERE id = ?", (job,))[0])
    assert result["changed"] == 2 and [(f["id"], f["code"]) for f in result["failed"]] == [(43, "CONFLICT")]
    u, f, ud = _photo(19)
    assert f["taken_local"] == "2022-05-02T11:59:00" and u["date_source"] == "operator" and u["date_score"] == 100
    _, f20, ud20 = _photo(20)
    assert f20["taken_utc_offset"] == "+02:00" and ud20["review_status"] == "Corrected"
    groups = review.find_related_photos(ctx, 19)["items"]
    same_day = next(g for g in groups if g["kind"] == "same_camera_same_day")
    assert 20 not in same_day["photo_ids"] and set(same_day["photo_ids"]) >= {21, 22}
    assert same_day["shift"] == {"hours": 3, "minutes": -1}
    assert review.undo_last_decision(ctx)["changed"] == 2
    assert _photo(19)[1]["taken_local"] == "2022-05-02T09:00:00"


def test_preview_pages_and_refuses_bad_shifts(lib, ctx):
    p = review.preview_time_shift(ctx, list(range(1, 19)), {"days": 1}, page_size=5)
    assert p["count"] == 18 and len(p["rows"]["items"]) == 5 and p["rows"]["next_cursor"]
    nxt = review.preview_time_shift(ctx, list(range(1, 19)), {"days": 1}, cursor=p["rows"]["next_cursor"],
                                    page_size=5)
    assert nxt["rows"]["items"][0]["photo_id"] == 6
    assert _err(review.preview_time_shift, ctx, [1], {"hours": 1.5}) is ErrorCode.INVALID_INPUT
    assert _err(review.preview_time_shift, ctx, [], {"hours": 1}) is ErrorCode.INVALID_INPUT
    far = review.preview_time_shift(ctx, [1], {"years": 50})
    assert far["count"] == 0 and far["failed"][0]["code"] == "CONFLICT"          # into the future


@pytest.mark.parametrize("group_by", ["folder", "camera_batch", "tag_or_album", "import_session",
                                      "duplicate_group", "time"])
def test_every_grouping_covers_every_waiting_photo(lib, ctx, group_by):
    groups = review.list_review_groups(ctx, group_by=group_by, sort="most_reliable_folder")["items"]
    photos = review.list_review_photos(ctx)["items"]
    assert sum(g["photo_count"] for g in groups) == len(photos) > 0
    for g in groups:
        assert len(review.list_review_photos(ctx, group_id=g["group_id"])["items"]) == g["photo_count"]


def test_folder_groups_ask_in_plain_words_and_page(lib, ctx):
    first = review.list_review_groups(ctx, page_size=1)
    assert len(first["items"]) == 1 and first["next_cursor"] and first["total"] == 3
    rest = review.list_review_groups(ctx, cursor=first["next_cursor"], page_size=5)
    headings = [first["items"][0]["heading"]] + [g["heading"] for g in rest["items"]]
    assert sorted(headings) == ["100APPLE", "Lake house 1987", "Pictures"] and not rest["next_cursor"]
    lake = next(g for g in [first["items"][0], *rest["items"]] if g["heading"] == "Lake house 1987")
    assert lake["question"] == "Is August 1987 right?" and lake["folder_reliability"] == 0.75


def test_filters(lib, ctx):
    def ids(**f):
        return {r["photo"]["photo_id"] for r in review.list_review_photos(ctx, filter=f)["items"]}
    assert ids(queue="before_1900") == {42}
    assert ids(queue="problems") == {20}
    assert ids(levels=[2], score_min=70) == {33, 34, 35, 36, 37, 38}
    assert ids(score_max=20) == {43, 44, 45, 46, 47}
    assert ids(conflict=True) == {20}
    assert 20 not in ids(conflict=False)
    assert ids(flags=["lone_date"]) == {43}
    assert ids(folder_reliability_min=0.7) == {20, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42}
    assert ids(review_statuses=["Approved"]) == {5, 25}
    assert ids(status_keywords=["family"]) == set(range(33, 43))
    assert ids(camera="iPhone 13") == {20}
    assert ids(related_min=1000) == set()
    for bad in ({"levels": [6]}, {"flags": ["sunny"]}, {"score_min": 101}, {"conflict": "yes"},
                {"review_statuses": ["Lost"]}, {"folder_reliability_min": 2}):
        assert _err(review.list_review_photos, ctx, filter=bad) is ErrorCode.INVALID_INPUT


def test_date_review_questions(lib, ctx):
    assert review.get_date_review(ctx, 43)["issue"] == "clues_only"
    assert review.get_date_review(ctx, 44)["issue"] in ("nothing_says_when", "clues_only")
    q = review.get_date_review(ctx, 35)
    assert q["issue"] == "quick_look" and q["question"] == "Is August 1987 right?" and q["suggested"]
    assert review.get_date_review(ctx, 1)["review_status"] is None and review.get_date_review(ctx, 1)["issue"] == "none"


def test_set_review_status_closes_and_records(lib, ctx):
    review.set_taken_date(ctx, [37], use_suggestion=True)
    assert review.run_set_review_status(ctx, [37], "Reorganized")["changed"] == 1
    assert review.run_set_review_status(ctx, [37], "Reorganized") == {"changed": 0, "failed": []}
    r = review.run_set_review_status(ctx, [1, 999_999], "Archived")
    assert sorted(f["code"] for f in r["failed"]) == ["CONFLICT", "NOT_FOUND"]


def test_clues(lib, ctx):
    tag = review.find_date_clues(ctx, 39, "tag_or_album")["items"]
    assert tag and tag[0]["label"] == "Tagged Family" and tag[0]["warning"] is None
    near = review.find_date_clues(ctx, 19, "gps_nearby")["items"]
    assert len(near) == 13 and near[0]["label"] == "Same place, 0 m away" and near[0]["date"]["precision"] == "time"
    assert review.find_date_clues(ctx, 1, "gps_nearby")["items"] == []        # 1.4 km to the next photo
    assert review.find_date_clues(ctx, 33, "prior_revision")["items"] == []
    review.find_date_clues(ctx, 33, "copies")
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = '[]'"))
    assert _err(review.find_date_clues, ctx, 1, "gps_nearby") is ErrorCode.NOT_AVAILABLE
    assert _err(review.find_date_clues, ctx, 999_999, "folder") is ErrorCode.NOT_FOUND
