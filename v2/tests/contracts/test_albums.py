"""Contract tests for C9 Albums. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.albums import service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.filters import service as filters
from core.jobs import service as jobs
from core.ratings import service as ratings
from core.shared import runtime

# The sample tree: 1 Trips (none) > 2 Tuscany 2019 (hand-picked: photos 1-6) and 3 Venice 2022
# (filter: saved filter 2, Venice, 13 photos); 4 Best of (top level, filter: saved filter 3, four
# stars and up: photos 3, 4, 9, 10, 15, 16).


def code_of(call):
    with pytest.raises(ServiceError) as e:
        call()
    return e.value.code


def test_tree_levels_and_counts(impl, ctx):
    top = albums.list_albums(ctx)["items"]
    assert [a["name"] for a in top] == ["Trips", "Best of"] and top[0]["has_children"]
    kids = {a["name"]: a for a in albums.list_albums(ctx, 1)["items"]}
    assert kids["Tuscany 2019"]["photo_count"] == 6 and kids["Venice 2022"]["photo_count"] == 13
    assert kids["Venice 2022"]["path"] == ["Trips", "Venice 2022"]
    picker = albums.list_albums(ctx, 1, include_filter_albums=False)["items"]
    assert [a["name"] for a in picker] == ["Tuscany 2019"]
    detail = albums.get_album(ctx, 1)
    assert detail["membership"] == "none" and detail["photo_count_with_sub_albums"] == 19
    assert code_of(lambda: albums.get_album(ctx, 999)) is ErrorCode.NOT_FOUND


def test_names_unique_across_the_archive(impl, ctx):
    rome = albums.create_album(ctx, {"name": "Rome", "parent_id": 1})
    assert rome["membership"] == "hand_picked" and rome["write_tags"] and rome["path"] == ["Trips", "Rome"]
    assert code_of(lambda: albums.create_album(ctx, {"name": "rome", "parent_id": 1})) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.create_album(ctx, {"name": "ROME"})) is ErrorCode.CONFLICT   # anywhere (D-23)
    for bad in ("", "A|B", "x" * 101):
        assert code_of(lambda: albums.create_album(ctx, {"name": bad})) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.update_album(ctx, rome["album_id"], {"name": "Tuscany 2019"})) is ErrorCode.CONFLICT


def test_filter_album_rules(impl, ctx):
    no_scope = {"name": "Stars", "parent_id": 1, "membership": "filter", "filter_id": 3}
    assert code_of(lambda: albums.create_album(ctx, no_scope)) is ErrorCode.INVALID_INPUT
    top_parent = {"name": "Stars", "membership": "filter", "filter_id": 3, "scope": "parent"}
    assert code_of(lambda: albums.create_album(ctx, top_parent)) is ErrorCode.INVALID_INPUT
    inside = {"name": "Picked", "parent_id": 3}
    assert code_of(lambda: albums.create_album(ctx, inside)) is ErrorCode.CONFLICT
    stars = albums.create_album(ctx, {**no_scope, "scope": "parent"})
    assert stars["photo_count"] == 2              # four stars and up, within Trips: photos 3 and 4
    assert code_of(lambda: albums.create_album(ctx, {**no_scope, "name": "X", "scope": "archive", "filter_id": 999})) \
        is ErrorCode.NOT_FOUND


def test_add_and_remove_photos(impl, ctx):
    r = albums.add_to_album(ctx, 2, [5, 6, 7, 999_999])
    assert r["changed"] == 1 and [(f["id"], f["code"]) for f in r["failed"]] == [(999_999, "NOT_FOUND")]
    assert albums.add_to_album(ctx, 2, [7]) == {"changed": 0, "failed": []}
    assert [a["album_id"] for a in albums.list_recent_albums(ctx)["items"]][0] == 2
    assert code_of(lambda: albums.add_to_album(ctx, 3, [1])) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.add_to_album(ctx, 1, [1])) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.add_to_album(ctx, 2, [])) is ErrorCode.INVALID_INPUT
    assert albums.remove_from_album(ctx, 2, [7, 8])["changed"] == 1
    in_photo = {a["album_id"]: a for a in albums.list_photo_albums(ctx, 3)}
    assert in_photo[2]["membership"] == "hand_picked" and in_photo[4]["filter_id"] == 3


def test_manual_order(impl, ctx):
    r = albums.set_album_order(ctx, 2, [6, 5, 42])
    assert [f["id"] for f in r["failed"]] == [42] and r["changed"] >= 2
    order = [p["photo_id"] for p in albums.list_album_photos(ctx, 2)["items"]]
    assert order == [6, 5, 1, 2, 3, 4]
    assert code_of(lambda: albums.set_album_order(ctx, 3, [19])) is ErrorCode.CONFLICT


def test_protect_blocks_delete_change_and_removal(impl, ctx):
    albums.set_album_protected(ctx, 1, True)
    assert code_of(lambda: albums.delete_album(ctx, 2)) is ErrorCode.CONFLICT     # inside a protected album
    assert code_of(lambda: albums.remove_from_album(ctx, 2, [1])) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.update_album(ctx, 2, {"name": "Tuscany"})) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.set_album_parent(ctx, 2, None)) is ErrorCode.CONFLICT
    assert albums.add_to_album(ctx, 2, [7])["changed"] == 1                       # adding is allowed
    assert albums.set_album_pinned(ctx, 1, True)["is_pinned"]
    assert [a["album_id"] for a in albums.list_pinned_albums(ctx)["items"]] == [1]
    albums.set_album_protected(ctx, 1, False)
    preview = albums.preview_delete_album(ctx, 1)
    assert preview["albums"] == 3
    assert albums.delete_album(ctx, 1)["albums_deleted"] == 3
    assert [a["name"] for a in albums.list_albums(ctx)["items"]] == ["Best of"]


def test_move_history_and_undo(impl, ctx):
    assert code_of(lambda: albums.set_album_parent(ctx, 1, 2)) is ErrorCode.CONFLICT     # into its own branch
    assert code_of(lambda: albums.set_album_parent(ctx, 2, 3)) is ErrorCode.CONFLICT     # hand-picked into filter
    impact = albums.preview_album_move(ctx, 2, None)
    assert impact["albums_moved"] == 1
    moved = albums.set_album_parent(ctx, 2, None)
    assert moved["parent_id"] is None
    history = albums.list_album_history(ctx, 2)["items"]
    assert history[0]["action"] == "move" and history[0]["old_parent"] == 1
    undone = albums.undo_album_change(ctx)
    assert undone["action"] == "move" and albums.get_album(ctx, 2)["parent_id"] == 1
    albums.delete_album(ctx, 2)
    albums.undo_album_change(ctx)
    assert albums.get_album(ctx, 2)["photo_count"] == 6


def test_undo_with_nothing_to_undo(impl, ctx):
    assert code_of(lambda: albums.undo_album_change(ctx)) is ErrorCode.CONFLICT


def test_self_reference_through_in_album_is_refused(impl, ctx):
    f = {"version": filters.FILTER_VERSION, "include_in_review": False,
         "root": {"type": "group", "negate": False, "items": [
             {"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": [3]}}]}}
    saved = filters.create_saved_filter(ctx, "In Venice album", f)
    assert code_of(lambda: albums.update_album(ctx, 3, {"filter_id": saved["filter_id"]})) is ErrorCode.CONFLICT
    other = albums.create_album(ctx, {"name": "Copy of Venice", "membership": "filter",
                                      "filter_id": saved["filter_id"], "scope": "archive"})
    assert other["photo_count"] == 13


def test_convert_merge_and_save_as_album(impl, ctx):
    converted = albums.set_album_membership(ctx, 3, "hand_picked")
    assert converted["membership"] == "hand_picked" and converted["photo_count"] == 13
    extra = albums.create_album(ctx, {"name": "Tuscany extra", "parent_id": 1})
    albums.add_to_album(ctx, extra["album_id"], [6, 7, 8])
    assert albums.preview_album_merge(ctx, extra["album_id"], 2)["photos_added"] == 2
    assert code_of(lambda: albums.delete_album_by_merging(ctx, 4, 2)) is ErrorCode.CONFLICT
    merged = albums.delete_album_by_merging(ctx, extra["album_id"], 2)
    assert merged["photos_added"] == 2 and albums.get_album(ctx, 2)["photo_count"] == 8
    assert code_of(lambda: albums.get_album(ctx, extra["album_id"])) is ErrorCode.NOT_FOUND
    fav = {"version": filters.FILTER_VERSION, "include_in_review": False,
           "root": {"type": "group", "negate": False, "items": [
               {"join": "and", "node": {"type": "rule", "kind": "favourite"}}]}}
    assert code_of(lambda: albums.create_album_from_filter(ctx, "Favourites", fav, None, None)) is ErrorCode.INVALID_INPUT
    made = albums.create_album_from_filter(ctx, "Favourites", fav, None, "archive")
    assert made["membership"] == "filter" and made["photo_count"] == 2
    assert filters.get_saved_filter(ctx, made["filter_id"])["name"] == "Favourites"


def _no_stars_on_22(ctx):
    # The shared sample gives photo 22 five stars (merge stand-in meta, see NOT_STORED); fakes give it none.
    # Clear it so "Best of" holds the same photos on both runs.
    ratings.set_rating(ctx, [22], 0)


def test_generated_sub_albums(impl, ctx):
    _no_stars_on_22(ctx)
    assert code_of(lambda: albums.list_generated_sub_albums(ctx, 2)) is ErrorCode.CONFLICT
    albums.update_album(ctx, 4, {"group_by": ["city"]})
    cities = {g["label"]: g for g in albums.list_generated_sub_albums(ctx, 4)["items"]}
    assert set(cities) == {"Siena", "Pienza"} and sum(g["count"] for g in cities.values()) == 6
    siena = albums.create_album_from_generated(ctx, 4, cities["Siena"]["keys"])
    assert siena["name"] == "Best of, Siena" and siena["photo_count"] == cities["Siena"]["count"]


def test_albums_from_groups_rerun_adds_only_new(impl, ctx):
    made = albums.create_albums_from_groups(ctx, None, ["year"], [["2019"]], 1)
    assert len(made["created"]) == 1 and made["photos_added"] == 19
    again = albums.create_albums_from_groups(ctx, None, ["year"], [["2019"]], 1)
    assert again["created"] == [] and again["updated"] == made["created"] and again["photos_added"] == 0
    assert code_of(lambda: albums.create_albums_from_groups(ctx, None, ["year"], [["2019"]], 3)) is ErrorCode.CONFLICT


def test_suggestions_strip(impl, ctx):
    _no_stars_on_22(ctx)
    assert code_of(lambda: albums.list_album_suggestions(ctx, 2)) is ErrorCode.CONFLICT
    albums.update_album(ctx, 2, {"suggest_filter_id": 3})
    suggested = [p["photo_id"] for p in albums.list_album_suggestions(ctx, 2)["items"]]
    assert sorted(suggested) == [9, 10, 15, 16]          # four stars and up, not already in the album


def test_refresh_filter_album_job(impl, ctx):
    assert albums.preview_refresh_filter_album(ctx, 4)["join"] == 0
    ratings.set_rating(ctx, [1], 5)
    preview = albums.preview_refresh_filter_album(ctx, 4)
    assert preview["join"] == 1 and preview["after"] == preview["before"] + 1
    job_id = albums.start_refresh_filter_album(ctx, 4)
    runtime.jobs().wait(job_id)
    status = jobs.get_job(ctx, job_id)
    assert status["state"] == "succeeded" and status["result"]["joined"] == 1
    assert albums.preview_refresh_filter_album(ctx, 4)["join"] == 0
    assert code_of(lambda: albums.start_refresh_filter_album(ctx, 2)) is ErrorCode.CONFLICT


def test_refresh_every_filter_album(impl, ctx):
    assert albums.preview_refresh_filter_album(ctx, 4)["join"] == 0
    ratings.set_rating(ctx, [1], 5)                       # joins "Four stars and up" (album 4)
    job_id = albums.start_refresh_filter_albums(ctx)
    runtime.jobs().wait(job_id)
    status = jobs.get_job(ctx, job_id)
    assert status["state"] == "succeeded" and status["type"] == "refresh_album"
    assert status["result"]["joined"] >= 1
    assert albums.preview_refresh_filter_album(ctx, 4)["join"] == 0


def test_drafts_write_all_or_nothing(impl, ctx):
    d = albums.create_album_draft(ctx)
    d = albums.add_album_draft_change(ctx, d["draft_id"], {"change_type": "create", "album_ref": None,
                                                           "payload": {"name": "Rome", "parent_ref": "1"}})
    seq = d["changes"][0]["seq"]
    d = albums.add_album_draft_change(ctx, d["draft_id"], {"change_type": "add_photos", "album_ref": f"new:{seq}",
                                                           "payload": {"photo_ids": [1, 2, 3]}})
    preview = albums.preview_album_draft(ctx, d["draft_id"], f"new:{seq}")
    assert preview["can_write"] and preview["photo_count"] == 3 and "3 photos join" in preview["changes"][1]["effect"]
    assert [a["name"] for a in albums.list_albums(ctx, 1)["items"]] == ["Tuscany 2019", "Venice 2022"]  # nothing yet
    assert code_of(lambda: albums.remove_album_draft_change(ctx, d["draft_id"], seq)) is ErrorCode.CONFLICT
    written = albums.update_albums_from_draft(ctx, d["draft_id"])
    rome = written["created"][f"new:{seq}"]
    assert albums.get_album(ctx, rome)["photo_count"] == 3
    assert code_of(lambda: albums.get_album_draft(ctx, d["draft_id"])) is ErrorCode.NOT_FOUND

    bad = albums.create_album_draft(ctx)
    albums.add_album_draft_change(ctx, bad["draft_id"], {"change_type": "rename", "album_ref": "2",
                                                         "payload": {"name": "Tuscany"}})
    albums.add_album_draft_change(ctx, bad["draft_id"], {"change_type": "move", "album_ref": "1",
                                                         "payload": {"parent_ref": "2"}})
    assert not albums.preview_album_draft(ctx, bad["draft_id"])["can_write"]
    with pytest.raises(ServiceError) as e:
        albums.update_albums_from_draft(ctx, bad["draft_id"])
    assert e.value.code is ErrorCode.CONFLICT and e.value.details["seq"] == 2
    assert albums.get_album(ctx, 2)["name"] == "Tuscany 2019"                 # the rename was not kept
    albums.delete_album_draft(ctx, bad["draft_id"])
    assert albums.list_album_drafts(ctx)["items"] == []
    assert code_of(lambda: albums.add_album_draft_change(ctx, "nope", {"change_type": "delete", "album_ref": "2",
                                                                       "payload": {}})) is ErrorCode.NOT_FOUND
