"""Contract tests for C4 Copy choice and metadata merge. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.merge import service as merge
from core.shared import runtime

# Sample groups: duplicate 1 = photos 7 (larger) and 8, nothing to choose; duplicate 2 = photos 21
# and 22, stars differ (needs the operator); duplicate 3 = photos 24 and 25 (re-saved copy, Normal);
# duplicate 4 = photos 27 and 28 (a crop, Loose only); similar group 10 = photos 1, 2, 3;
# photo 26 has a sidecar conflict on its caption.


def _err(fn, *args, **kw) -> ErrorCode:
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def _groups(ctx, kind=None) -> dict[int, dict]:
    return {g["group_id"]: g for g in merge.list_duplicate_groups(ctx, kind)["items"]}


def test_duplicates_list_splits_in_two(impl, ctx):
    easy = merge.list_duplicate_groups(ctx, "nothing_to_choose")["items"]
    hard = merge.list_duplicate_groups(ctx, "needs_operator")["items"]
    assert {g["group_id"] for g in easy} == {1, 3} and {g["group_id"] for g in hard} == {2}
    g1 = next(g for g in easy if g["group_id"] == 1)
    assert g1["kept_photo_id"] == 7 and g1["keep_rule"] == "largest" and g1["to_vault"] == [8]
    assert next(g for g in hard if g["group_id"] == 2)["differences"] == ["Stars"]
    assert _err(merge.list_duplicate_groups, ctx, "all") is ErrorCode.INVALID_INPUT


def test_rules_change_the_counts_at_once(impl, ctx):
    rules = merge.get_duplicate_rules(ctx)
    assert rules["same_picture"] == "normal" and rules["stars"] == "ask"
    saved = merge.set_duplicate_rules(ctx, {**rules, "stars": "keep_highest"})
    assert saved["nothing_to_choose"] == 3 and saved["needs_operator"] == 0
    loose = merge.set_duplicate_rules(ctx, {**rules, "same_picture": "loose"})
    assert 4 in _groups(ctx, "needs_operator")            # loose matches always need the operator
    exact = merge.set_duplicate_rules(ctx, {**rules, "same_picture": "exact"})
    assert exact["nothing_to_choose"] == 1 and loose["needs_operator"] == 2
    back = merge.restore_standard_duplicate_rules(ctx)
    assert back["rules"] == rules


def test_rules_validation(impl, ctx):
    rules = merge.get_duplicate_rules(ctx)
    for bad in ({**rules, "same_picture": "fuzzy"}, {**rules, "tie_order": ["best_quality"]},
                {**rules, "similar_seconds": 5}, {**rules, "preferred_folder": "C:/Nowhere"},
                {k: v for k, v in rules.items() if k != "stars"}):
        assert _err(merge.set_duplicate_rules, ctx, bad) is ErrorCode.INVALID_INPUT


def test_merge_view_fills_blanks_and_adds_folders(impl, ctx):
    plain = merge.get_merge_view(ctx, "duplicate_group", 1)
    assert [c["letter"] for c in plain["columns"]] == ["A", "B"] and plain["kept_photo_ids"] == []
    assert plain["suggestion"] == "photo:7" and not plain["can_finish"]
    v = merge.get_merge_view(ctx, "duplicate_group", 1, [7])
    assert v["to_vault"] == [8] and v["differences"] == [] and v["can_finish"]
    assert any(f["field"] == "copyright" for f in v["filled_in"])
    assert v["came_from"]["added_folders"] == ["F:/Old laptop/Pictures/Italy"]
    assert [r["field"] for r in v["rows"]][:3] == ["taken", "place", "rating"]
    small = merge.get_merge_view(ctx, "duplicate_group", 1, [8])
    assert small["poorer_picture"] == {"kept_photo_id": 8, "better_photo_id": 7, "reason": "smaller"}


def test_differences_are_never_preselected(impl, ctx):
    v = merge.get_merge_view(ctx, "duplicate_group", 2, [22])
    assert [d["field"] for d in v["differences"]] == ["rating"]
    assert v["differences"][0]["chosen"] is None and v["choices_needed"] == 1 and not v["can_finish"]
    assert _err(merge.approve_merge, ctx, "duplicate_group", 2, [22], {}) is ErrorCode.PRECONDITION_FAILED
    p = merge.preview_merge(ctx, "duplicate_group", 2, [22], {"rating": "photo:21"})
    assert p["can_finish"] and p["differences"][0]["chosen"] == "photo:21"
    assert _err(merge.preview_merge, ctx, "duplicate_group", 2, [22], {"rating": "photo:7"}) is ErrorCode.INVALID_INPUT
    assert _err(merge.preview_merge, ctx, "duplicate_group", 2, [22], {"caption": "photo:21"}) is \
        ErrorCode.INVALID_INPUT


def test_approve_and_undo_merge(impl, ctx):
    r = merge.approve_merge(ctx, "duplicate_group", 2, [22], {"rating": "photo:21"})
    assert r["kept_photo_ids"] == [22] and r["sent_to_vault"] == [21]
    assert _err(merge.get_merge_view, ctx, "duplicate_group", 2) is ErrorCode.CONFLICT
    res = merge.list_metadata_resolutions(ctx, 22)["items"]
    assert res[0]["field"] == "rating" and res[0]["rule"] == "operator" and res[0]["value"] == "3"
    assert merge.undo_merge(ctx, r["merge_id"])["changed"] >= 2
    assert 2 in _groups(ctx)
    assert _err(merge.undo_merge, ctx, r["merge_id"]) is ErrorCode.CONFLICT
    assert _err(merge.undo_merge, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_merge_targets_and_inputs(impl, ctx):
    assert _err(merge.get_merge_view, ctx, "duplicate_group", 999_999) is ErrorCode.NOT_FOUND
    assert _err(merge.get_merge_view, ctx, "duplicate_group", 1, [21]) is ErrorCode.INVALID_INPUT
    assert _err(merge.approve_merge, ctx, "duplicate_group", 1, [], {}) is ErrorCode.INVALID_INPUT
    assert _err(merge.approve_merge, ctx, "duplicate_group", 1, [7], {}, link_as_edit=True) is \
        ErrorCode.INVALID_INPUT


def test_keep_all_changes_nothing_and_closes_the_group(impl, ctx):
    r = merge.approve_merge(ctx, "duplicate_group", 3, [24, 25], {})
    assert r["sent_to_vault"] == [] and r["folders_added"] == 0
    assert 3 not in _groups(ctx)


def test_similar_group_keeps_own_date(impl, ctx):
    v = merge.get_merge_view(ctx, "similar_group", 10, [2])
    assert v["suggestion"] == "photo:2"
    assert "taken" not in [d["field"] for d in v["differences"]]
    assert v["came_from"]["added_folders"] == []


def test_a_settled_similar_stack_opens_again_on_the_photos_kept(impl, ctx):
    """CC-046: after keeping two of three, compare opens on the two kept, and a second decision works."""
    def choose(kept):
        v = merge.get_merge_view(ctx, "similar_group", 10, kept)
        return {d["field"]: d["options"][0]["source"] for d in v["differences"]}

    r = merge.approve_merge(ctx, "similar_group", 10, [1, 2], choose([1, 2]))
    assert r["sent_to_vault"] == [3]
    again = merge.get_merge_view(ctx, "similar_group", 10)
    assert [c["photo"]["photo_id"] for c in again["columns"]] == [1, 2]
    merge.approve_merge(ctx, "similar_group", 10, [2], choose([2]))
    assert _err(merge.get_merge_view, ctx, "similar_group", 10) is ErrorCode.CONFLICT   # one left: nothing to compare


def test_sidecar_conflict(impl, ctx):
    v = merge.get_merge_view(ctx, "sidecar_conflict", 26)
    assert v["kept_photo_ids"] == [26] and v["to_vault"] == [] and v["columns"][1]["photo"] is None
    diff = next(d for d in v["differences"] if d["field"] == "caption")
    side = next(o["source"] for o in diff["options"] if o["source"].startswith("sidecar:"))
    merge.approve_merge(ctx, "sidecar_conflict", 26, [26], {"caption": side})
    assert _err(merge.get_merge_view, ctx, "sidecar_conflict", 26) is ErrorCode.CONFLICT


def test_settle_duplicates_preview_job_and_one_undo(impl, ctx):
    p = merge.preview_settle_duplicates(ctx, [1, 2, 3, 10, 999_999])
    assert sorted(g["group_id"] for g in p["groups"]) == [1, 3]
    assert p["photos_kept"] == 2 and p["copies_deleted"] == 2 and p["folders_added"] == 2
    assert sorted((f["id"], f["code"]) for f in p["failed"]) == [(2, "CONFLICT"), (10, "INVALID_INPUT"),
                                                                 (999_999, "NOT_FOUND")]
    assert _err(merge.start_settle_duplicates, ctx, []) is ErrorCode.INVALID_INPUT
    job_id = merge.start_settle_duplicates(ctx, [1, 3, 10])
    assert runtime.jobs().wait(job_id) == "succeeded"
    res = jobs.get_job(ctx, job_id)["result"]
    assert res["changed"] == 2 and res["copies_deleted"] == 2 and len(res["failed"]) == 1
    assert set(_groups(ctx)) == {2}
    assert merge.undo_merge(ctx, res["merge_id"])["changed"] >= 4
    assert set(_groups(ctx)) == {1, 2, 3}


def test_copies_and_kept_copy(impl, ctx):
    copies = merge.list_copies(ctx, 1)
    assert copies[0]["kept"] and sum(c["kept"] for c in copies) == 1
    other = next(c for c in copies if not c["kept"] and c["available"])
    after = merge.set_kept_copy(ctx, 1, other["copy_id"])
    assert after[0]["copy_id"] == other["copy_id"] and after[0]["keep_reason"] == "operator"
    assert merge.set_kept_copy(ctx, 1, other["copy_id"]) == after
    gone = next((c for c in copies if not c["available"]), None)
    if gone:
        assert _err(merge.set_kept_copy, ctx, 1, gone["copy_id"]) is ErrorCode.CONFLICT
    assert _err(merge.set_kept_copy, ctx, 1, 999_999) is ErrorCode.NOT_FOUND
    assert _err(merge.list_copies, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_metadata_upgrades(impl, ctx):
    cands = merge.list_upgrade_candidates(ctx)["items"]
    assert cands
    ids = [c["candidate_id"] for c in cands]
    assert _err(merge.start_metadata_upgrades, ctx, []) is ErrorCode.INVALID_INPUT
    job_id = merge.start_metadata_upgrades(ctx, ids + [999_999])
    assert runtime.jobs().wait(job_id) == "succeeded"
    res = jobs.get_job(ctx, job_id)["result"]
    assert res["changed"] == len(ids) and [f["code"] for f in res["failed"]] == ["NOT_FOUND"]
    assert merge.list_upgrade_candidates(ctx)["items"] == []


def test_sidecar_conflict_says_what_differs_and_settles_detail_by_detail(impl, ctx):
    """CC-074: the Issues box shows each detail on which the photo and its notes file disagree, with both
    values; each is settled on its own (the photo's or the notes file's), one Undo takes a step back."""
    c = merge.get_sidecar_conflict(ctx, 26)
    assert c["photo_id"] == 26 and c["notes_file"].endswith(".xmp") and "/" not in c["notes_file"]
    rows = {r["field"]: r for r in c["fields"]}
    assert rows["caption"]["label"] == "Caption"
    assert rows["caption"]["photo_value"] == "Rialto" and rows["caption"]["notes_value"] == "Ponte di Rialto"
    assert _err(merge.set_sidecar_choice, ctx, 26, {"caption": "both"}) is ErrorCode.INVALID_INPUT
    assert _err(merge.set_sidecar_choice, ctx, 26, {"size": "photo"}) is ErrorCode.INVALID_INPUT
    assert _err(merge.set_sidecar_choice, ctx, 26, {}) is ErrorCode.INVALID_INPUT
    r = merge.set_sidecar_choice(ctx, 26, {"caption": "notes_file"})
    assert r["settled"] == ["caption"] and "caption" not in r["left"]
    if not r["left"]:
        assert _err(merge.get_sidecar_conflict, ctx, 26) is ErrorCode.CONFLICT
    merge.undo_merge(ctx, r["merge_id"])
    again = {x["field"]: x for x in merge.get_sidecar_conflict(ctx, 26)["fields"]}
    assert again["caption"]["photo_value"] == "Rialto"
    keep_all = {f: "photo" for f in again}
    done = merge.set_sidecar_choice(ctx, 26, keep_all)
    assert done["left"] == []
    assert _err(merge.get_sidecar_conflict, ctx, 26) is ErrorCode.CONFLICT
    assert _err(merge.get_sidecar_conflict, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_lost_marks_is_a_list_that_changes_nothing(impl, ctx):
    """CC-089: the sample library never lost a star to an earlier version's write."""
    assert merge.list_lost_marks(ctx) == []
