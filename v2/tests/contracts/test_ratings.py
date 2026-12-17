"""Contract tests for C10 Ratings, tags and flags. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.ratings import service as ratings

# Photos 1-18 are the Tuscany trip in the sample library; photo 1 starts with no stars.
# Real-module runs build their own photos in the same shape (see tests/contracts/sample_library.py).


def test_set_rating_counts_only_real_changes(impl, ctx):
    r = ratings.set_rating(ctx, [1, 2], 4)
    assert r["failed"] == []
    first = r["changed"]
    again = ratings.set_rating(ctx, [1, 2], 4)
    assert again == {"changed": 0, "failed": []}
    assert first >= 1


def test_set_rating_rejects_out_of_range(impl, ctx):
    for bad in (-1, 6, 2.5, True):
        with pytest.raises(ServiceError) as e:
            ratings.set_rating(ctx, [1], bad)
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_batch_reports_unknown_photos_and_keeps_going(impl, ctx):
    r = ratings.set_rating(ctx, [1, 999_999], 2)
    assert r["changed"] == 1
    assert [(f["id"], f["code"]) for f in r["failed"]] == [(999_999, "NOT_FOUND")]


def test_empty_selection_is_invalid(impl, ctx):
    with pytest.raises(ServiceError) as e:
        ratings.toggle_favourite(ctx, [])
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_toggle_rule_adds_to_all_unless_all_have_it(impl, ctx):
    ratings.toggle_favourite(ctx, [1])                      # one of two has it
    r = ratings.toggle_favourite(ctx, [1, 2])
    assert r["action"] == "added" and r["changed"] == 1     # only photo 2 changed
    r = ratings.toggle_favourite(ctx, [1, 2])
    assert r["action"] == "removed" and r["changed"] == 2


def test_colour_label_values(impl, ctx):
    assert ratings.set_colour_label(ctx, [1], "Red")["changed"] == 1
    assert ratings.set_colour_label(ctx, [1], None)["changed"] == 1
    with pytest.raises(ServiceError) as e:
        ratings.set_colour_label(ctx, [1], "Orange")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_tags_add_list_remove(impl, ctx):
    ratings.add_tags(ctx, [1, 2], ["People|Anna"])
    tags = {t["tag_path"] for t in ratings.list_photo_tags(ctx, 1)}
    assert "People|Anna" in tags
    top = {t["tag_path"]: t for t in ratings.list_tags(ctx)["items"]}
    assert top["People"]["has_children"] and top["People"]["count"] >= 2
    found = ratings.find_tags(ctx, "ann")["items"]
    assert any(t["tag_path"] == "People|Anna" for t in found)
    assert ratings.remove_tags(ctx, [1], ["People|Anna"])["changed"] == 1
    assert "People|Anna" not in {t["tag_path"] for t in ratings.list_photo_tags(ctx, 1)}


def test_tag_rules(impl, ctx):
    for bad in ("", "Family||Anna", "Albums|Trips"):
        with pytest.raises(ServiceError) as e:
            ratings.add_tags(ctx, [1], [bad])
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_undo_last_apply(impl, ctx):
    ratings.set_rating(ctx, [1], 5)
    ratings.set_rating(ctx, [1], 2)
    assert ratings.undo_last_apply(ctx)["changed"] == 1
    # the 5 is back: setting 5 again changes nothing
    assert ratings.set_rating(ctx, [1], 5)["changed"] == 0


def test_delete_marked_only_takes_photos_with_red_x(impl, ctx):
    ratings.toggle_red_x(ctx, [1])
    listed = ratings.list_red_x_photos(ctx)
    assert 1 in [p["photo_id"] for p in listed["photos"]["items"]] and listed["count"] >= 1
    r = ratings.delete_red_x_photos(ctx, [1, 2])
    assert r["changed"] == 1 and [f["code"] for f in r["failed"]] == ["CONFLICT"]
    with pytest.raises(ServiceError) as e:
        ratings.list_photo_tags(ctx, 1)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_red_x_list_says_why_each_photo_is_marked(impl, ctx):
    ratings.toggle_red_x(ctx, [1])
    listed = ratings.list_red_x_photos(ctx)
    ids = [p["photo_id"] for p in listed["photos"]["items"]]
    assert [r["photo_id"] for r in listed["reasons"]] == ids
    one = next(r for r in listed["reasons"] if r["photo_id"] == 1)
    assert one["reason"] in ("similar", "copy", "marked")
    assert (one["kept_photo_id"] is None) == (one["reason"] == "marked")


def test_set_photo_text(impl, ctx):
    from core.filters import service as filters
    r = ratings.set_photo_text(ctx, [5, 6, 999_999], title=" Siena ", caption="From the tower")
    assert r["changed"] == 2 and [f["id"] for f in r["failed"]] == [999_999]
    detail = filters.get_photo(ctx, 5)
    assert detail["title"] == "Siena" and detail["caption"] == "From the tower"
    assert ratings.set_photo_text(ctx, [5], title="Siena")["changed"] == 0          # already so
    assert ratings.set_photo_text(ctx, [5], caption="")["changed"] == 1             # "" clears
    assert filters.get_photo(ctx, 5)["caption"] is None and filters.get_photo(ctx, 5)["title"] == "Siena"


@pytest.mark.parametrize("kw", [{}, {"title": "x" * 201}, {"caption": "x" * 2001}])
def test_set_photo_text_checks_its_input(impl, ctx, kw):
    with pytest.raises(ServiceError) as e:
        ratings.set_photo_text(ctx, [5], **kw)
    assert e.value.code is ErrorCode.INVALID_INPUT
