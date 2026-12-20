"""Contract tests for C11 Review. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.review import service as review
from core.shared import runtime

# Sample library: scans 33-38 are dated August 1987 (Level 2), 39-42 only 1987 (Level 3; 42 is
# suggested 1898, before 1900); 43-47 have no date (Level 5, folder F:/Old laptop/Pictures);
# photo 20 has a conflict (Level 4); photos 5 and 25 are in the spot-check; photo 19 is a Venice
# photo at time precision that needs no review.


def _err(fn, *args, **kw) -> ErrorCode:
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def test_counts_per_queue(impl, ctx):
    c = review.get_review_counts(ctx)
    assert c["quick_review"] >= 1 and c["needs_review"] >= 1 and c["no_idea"] >= 1
    assert c["problems"] >= 1 and c["before_1900"] >= 1 and c["spot_check"] >= 1
    assert c["total"] <= sum(v for k, v in c.items() if k != "total")


def test_groups_by_folder_and_their_photos(impl, ctx):
    groups = review.list_review_groups(ctx, group_by="folder")["items"]
    assert groups and all(g["photo_count"] >= 1 and g["question"] for g in groups)
    scores = [g["lowest_score"] for g in groups]
    assert scores == sorted(scores, key=lambda s: -1 if s is None else s)       # lowest score first
    g = groups[0]
    photos = review.list_review_photos(ctx, group_id=g["group_id"])
    assert len(photos["items"]) == g["photo_count"]
    assert {"photo", "current", "will_get", "date_score", "date_level", "flags"} <= set(photos["items"][0])


def test_filters_and_bad_inputs(impl, ctx):
    lvl5 = review.list_review_photos(ctx, filter={"queue": "no_idea"})["items"]
    assert lvl5 and all(r["date_level"] == 5 for r in lvl5)
    assert _err(review.list_review_groups, ctx, filter={"colour": "Red"}) is ErrorCode.INVALID_INPUT
    assert _err(review.list_review_groups, ctx, group_by="weekday") is ErrorCode.INVALID_INPUT
    assert _err(review.list_review_photos, ctx, group_id="not-a-group") is ErrorCode.INVALID_INPUT


def test_date_review_asks_in_plain_words(impl, ctx):
    r = review.get_date_review(ctx, 20)
    assert r["issue"] == "dates_disagree" and r["question"] == "Which date is right?"
    assert r["evidence"]["photo_id"] == 20
    assert review.get_date_review(ctx, 42)["issue"] == "before_1900"
    assert _err(review.get_date_review, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_set_taken_date_month_precision_and_unchanged(impl, ctx):
    r = review.set_taken_date(ctx, [33, 34, 999_999], date={"value": "1987-07", "precision": "month"})
    assert r["changed"] == 2 and [f["code"] for f in r["failed"]] == ["NOT_FOUND"]
    d = review.get_date_review(ctx, 33)
    assert d["date_score"] == 89 and d["date_level"] == 2 and d["review_status"] == "Corrected"   # D-29: never 100
    assert d["photo"]["taken"]["precision"] == "month"
    again = review.set_taken_date(ctx, [33, 34], date={"value": "1987-07", "precision": "month"})
    assert again == {"changed": 0, "failed": []}


def test_set_taken_date_input_rules(impl, ctx):
    for kw in ({}, {"date": {"value": "1987", "precision": "year"}, "use_suggestion": True},
               {"date": {"value": "1987-13", "precision": "month"}},
               {"date": {"value": "2999-01-01", "precision": "day"}},
               {"date": {"value": "1987-08-14T10:00:00", "precision": "time"}}):
        assert _err(review.set_taken_date, ctx, [33], **kw) is ErrorCode.INVALID_INPUT
    assert _err(review.set_taken_date, ctx, [33, 34], evidence_id=1) is ErrorCode.INVALID_INPUT


def test_use_suggestion_refuses_limits_per_photo(impl, ctx):
    r = review.set_taken_date(ctx, [35, 43], use_suggestion=True)
    assert r["changed"] == 1 and [(f["id"], f["code"]) for f in r["failed"]] == [(43, "CONFLICT")]
    assert review.get_date_review(ctx, 35)["review_status"] == "Approved"


def test_pick_an_evidence_row(impl, ctx):
    answer = next(a for a in review.get_date_review(ctx, 20)["answers"] if a["evidence_id"] is not None)
    assert review.set_taken_date(ctx, [20], evidence_id=answer["evidence_id"])["changed"] == 1
    assert review.get_date_review(ctx, 20)["review_status"] == "Approved"
    assert _err(review.set_taken_date, ctx, [20], evidence_id=-5) is ErrorCode.NOT_FOUND


def test_no_date_and_undo(impl, ctx):
    before = review.get_review_counts(ctx)["no_idea"]
    assert review.set_no_date(ctx, [44])["changed"] == 1
    assert review.get_date_review(ctx, 44)["review_status"] == "NoDate"
    assert review.get_review_counts(ctx)["no_idea"] == before - 1
    assert review.set_no_date(ctx, [44]) == {"changed": 0, "failed": []}
    assert _err(review.undo_last_decision, ctx, [45]) is ErrorCode.CONFLICT       # another photo's: nothing changed
    assert review.get_date_review(ctx, 44)["review_status"] == "NoDate"
    assert review.undo_last_decision(ctx, [44])["changed"] == 1
    assert review.get_review_counts(ctx)["no_idea"] == before


def test_no_date_refuses_a_confirmed_date(impl, ctx):
    review.set_taken_date(ctx, [36], date={"value": "1987-08-02", "precision": "day"})
    r = review.set_no_date(ctx, [36])
    assert r["changed"] == 0 and [f["code"] for f in r["failed"]] == ["CONFLICT"]


def test_undo_with_nothing_to_undo(impl, ctx):
    assert _err(review.undo_last_decision, ctx) is ErrorCode.CONFLICT


def test_time_shift_preview_and_job(impl, ctx):
    p = review.preview_time_shift(ctx, [19, 33, 43], {"hours": 3})
    assert p["count"] == 1
    row = p["rows"]["items"][0]
    assert row["photo_id"] == 19 and row["new"]["value"] != row["old"]["value"]
    assert row["new"]["value"][14:] == row["old"]["value"][14:]           # own minutes and seconds kept
    assert sorted(f["code"] for f in p["failed"]) == ["CONFLICT", "CONFLICT"]   # month-only, no date
    assert _err(review.preview_time_shift, ctx, [19], {}) is ErrorCode.INVALID_INPUT
    assert _err(review.start_time_shift, ctx, [19], {"weeks": 1}) is ErrorCode.INVALID_INPUT
    job_id = review.start_time_shift(ctx, [19, 999_999], {"years": -1})
    assert runtime.jobs().wait(job_id) == "succeeded"
    job = jobs.get_job(ctx, job_id)
    assert job["type"] == "time_shift" and job["result"]["changed"] == 1
    assert review.get_date_review(ctx, 19)["photo"]["taken"]["value"].startswith("2021-")


def test_related_photos_are_offered_not_applied(impl, ctx):
    assert _err(review.find_related_photos, ctx, 43) is ErrorCode.CONFLICT
    review.set_taken_date(ctx, [43], date={"value": "2008", "precision": "year"})
    groups = review.find_related_photos(ctx, 43)["items"]
    same = next(g for g in groups if g["kind"] == "same_original_folder")
    assert set(same["photo_ids"]) >= {44, 45} and same["date"] == {"value": "2008", "precision": "year"}
    assert review.get_date_review(ctx, 44)["review_status"] == "Pending"


def test_date_clues_are_evidence(impl, ctx):
    clues = review.find_date_clues(ctx, 33, "folder")["items"]
    assert clues and all(c["kind"] == "folder" for c in clues)
    assert review.get_date_review(ctx, 33)["review_status"] == "Pending"
    assert _err(review.find_date_clues, ctx, 33, "horoscope") is ErrorCode.INVALID_INPUT


def test_spot_check(impl, ctx):
    assert review.get_spot_check_rate(ctx) == 200
    assert review.set_spot_check_rate(ctx, 0) == 0
    assert _err(review.set_spot_check_rate, ctx, -1) is ErrorCode.INVALID_INPUT
    n = review.get_review_counts(ctx)["spot_check"]
    r = review.remove_from_spot_check(ctx, [5, 1, 999_999])
    assert r["changed"] == 1 and [f["code"] for f in r["failed"]] == ["NOT_FOUND"]
    assert review.remove_from_spot_check(ctx)["changed"] == n - 1
    assert review.get_review_counts(ctx)["spot_check"] == 0


def test_review_status_only_closes_decided_reviews(impl, ctx):
    review.set_taken_date(ctx, [37], use_suggestion=True)
    r = review.run_set_review_status(ctx, [37, 38], "Archived")
    assert r["changed"] == 1 and [(f["id"], f["code"]) for f in r["failed"]] == [(38, "CONFLICT")]
    assert _err(review.run_set_review_status, ctx, [37], "Pending") is ErrorCode.INVALID_INPUT


def test_one_definition_of_a_date_to_check(impl, ctx):
    """CC-068: the sidebar's Needs review lines count what the Needs review window counts; Needs a date is
    No idea (nothing usable says when), never a month-only date; a settled photo has no date question."""
    from core.filters import service as filters
    c = review.get_review_counts(ctx)
    lines = {n["label"]: n["count"] for n in filters.list_tree_nodes(ctx, "needs_review", None, page_size=100)["items"]}
    assert (lines["Level 2 dates"], lines["Level 3 dates"], lines["Level 4 dates"], lines["Level 5 dates"]) == \
        (c["quick_review"], c["needs_review"], c["problems"], c["no_idea"])
    assert lines["Needs a date"] == c["no_idea"]
    settled = filters.get_photo(ctx, 19)                  # a camera date accepted at import
    assert not set(settled["issues"]) & {"no_date", "partial_date", "dates_disagree", "midnight", "lone_date",
                                         "batch_stamped_time", "impossible_date", "outlier"}
    assert review.get_date_review(ctx, 19)["issue"] == "none"


def _waiting_photo(ctx, photo_id):  # type: ignore[no-untyped-def]
    from core.archive import service as archive
    rows = archive.list_waiting_photos(ctx, "2024-07-01_090000")["items"]
    return next((r for r in rows if r["photo"]["photo_id"] == photo_id), None)


def test_decisions_about_a_waiting_photo(impl, ctx):    # CC-088
    from core.archive import service as archive
    before = _waiting_photo(ctx, 9106)
    assert review.set_taken_date(ctx, [9106], date={"value": "1968-07", "precision": "month"}) == {"changed": 1, "failed": []}
    row = _waiting_photo(ctx, 9106)
    assert row["photo"]["taken"]["value"] == "1968-07" and row["date_folder"] == "1968/07/00" and row["reason"] is None
    assert review.undo_last_decision(ctx)["changed"] == 1
    assert _waiting_photo(ctx, 9106) == before
    assert review.set_date_unknown(ctx, [9106], "before_1950")["changed"] == 1
    row = _waiting_photo(ctx, 9106)
    assert row["photo"]["date_unknown"] == "before_1950" and row["reason"] is None
    r = review.set_no_date(ctx, [9106])
    assert r["changed"] == 0 and [f["code"] for f in r["failed"]] == ["CONFLICT"]
    assert review.undo_last_decision(ctx)["changed"] == 1
    assert _waiting_photo(ctx, 9106) == before
    # Once it is approved, Undo no longer reaches what was decided while it waited.
    review.set_taken_date(ctx, [9106], date={"value": "1968-07-02", "precision": "day"})
    assert runtime.jobs().wait(archive.approve_waiting_photos(ctx, [9106])) == "succeeded"
    assert _err(review.undo_last_decision, ctx) is ErrorCode.CONFLICT


def test_photos_made_old_by_the_app_are_listed(impl, ctx):    # CC-091
    for p in review.list_made_old(ctx):
        assert p["photo_id"] and p["when"]
    assert review.run_find_made_old(ctx) == review.list_made_old(ctx)
