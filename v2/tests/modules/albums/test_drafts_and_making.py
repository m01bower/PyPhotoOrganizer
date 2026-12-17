"""Drafts, albums made from tags, groups and folder trees, and the reading calls, on the real albums module."""
from __future__ import annotations

import pytest

from core.albums import service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.shared import runtime

CARD = "2019-06-20T09:15:00-card"


def code_of(call):
    with pytest.raises(ServiceError) as e:
        call()
    return e.value.code


def change(kind, ref, **payload):
    return {"change_type": kind, "album_ref": ref, "payload": payload}


def rules(*nodes):
    return {"version": 1, "include_in_review": False,
            "root": {"type": "group", "negate": False, "items": [{"join": "and", "node": n} for n in nodes]}}


FOUR_UP = {"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]}


def within(album_id):
    """What "looks in its parent" was before CC-018: In album, with what is inside it."""
    return {"type": "rule", "kind": "in_album", "album_ids": [album_id], "include_sub_albums": True}


def test_draft_preview_shows_knock_on_effects_and_changes_nothing(impl, ctx):
    best = albums.create_album(ctx, {"name": "Tuscany best", "parent_id": 1, "membership": "filter",
                                     "rules": rules(FOUR_UP, within(1))})["album_id"]
    d = albums.create_album_draft(ctx)["draft_id"]
    albums.add_album_draft_change(ctx, d, change("move", "2", parent_ref=None))
    albums.add_album_draft_change(ctx, d, change("rename", "2", name="Tuscany"))
    preview = albums.preview_album_draft(ctx, d, "2")
    first = preview["changes"][0]
    assert first["description"] == "Move Tuscany 2019 to the top level" and first["problem"] is None
    assert [(k["album_id"], k["before"], k["after"]) for k in first["knock_on"]] == [(best, 2, 0)]
    assert preview["can_write"] and preview["photo_count"] == 6 and preview["photo_ids"] == [1, 2, 3, 4, 5, 6]
    assert albums.get_album(ctx, 2)["parent_id"] == 1 and albums.get_album(ctx, best)["photo_count"] == 2
    assert [x["draft_id"] for x in albums.list_album_drafts(ctx)["items"]] == [d]
    written = albums.update_albums_from_draft(ctx, d)
    assert written["albums_changed"] == 1 and written["job_id"] is not None   # the smart album it affects
    assert runtime.jobs().wait(written["job_id"]) == "succeeded"
    assert albums.get_album(ctx, best)["photo_count"] == 0
    assert albums.get_album(ctx, 2)["name"] == "Tuscany" and albums.get_album(ctx, 2)["parent_id"] is None
    history = [h["action"] for h in albums.list_album_history(ctx, 2)["items"]]
    assert history[:2] == ["rename", "move"]
    albums.undo_album_change(ctx)                        # one change at a time: the rename only
    assert albums.get_album(ctx, 2)["name"] == "Tuscany 2019" and albums.get_album(ctx, 2)["parent_id"] is None


def test_draft_new_filter_album_inside_a_protected_album(impl, ctx):
    """The album editor makes a new album again when its kind changes: a create inside a protected
    album is written, a convert of that new album would be refused."""
    albums.set_album_protected(ctx, 2, True)
    d = albums.create_album_draft(ctx)["draft_id"]
    albums.add_album_draft_change(ctx, d, change("create", None, name="Stars", parent_ref="2", membership="filter",
                                                 rules=rules(FOUR_UP, within(2))))
    assert albums.preview_album_draft(ctx, d)["can_write"]
    made = albums.update_albums_from_draft(ctx, d)["created"]
    album = albums.get_album(ctx, next(iter(made.values())))
    assert (album["name"], album["parent_id"], album["membership"]) == ("Stars", 2, "filter")
    assert album["rules"] == rules(FOUR_UP, within(2)) and album["photo_count"] == 2
    d = albums.create_album_draft(ctx)["draft_id"]
    albums.add_album_draft_change(ctx, d, change("create", None, name="Hand", parent_ref="2"))
    albums.add_album_draft_change(ctx, d, change("convert", "new:1", membership="filter", rules=rules(FOUR_UP)))
    assert code_of(lambda: albums.update_albums_from_draft(ctx, d)) is ErrorCode.CONFLICT


def test_draft_smart_album_needs_its_rules(impl, ctx):
    d = albums.create_album_draft(ctx)["draft_id"]
    albums.add_album_draft_change(ctx, d, change("create", None, name="Stars", membership="filter"))
    assert not albums.preview_album_draft(ctx, d)["can_write"]
    with pytest.raises(ServiceError) as e:
        albums.update_albums_from_draft(ctx, d)
    assert e.value.code is ErrorCode.INVALID_INPUT and e.value.details.get("field") == "rules"
    assert albums.get_album_draft(ctx, d)["changes"]          # the draft is kept
    assert code_of(lambda: albums.add_album_draft_change(ctx, d, change("explode", "2"))) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.add_album_draft_change(ctx, d, change("rename", "2"))) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.add_album_draft_change(ctx, d, change("delete", "new:9"))) is ErrorCode.NOT_FOUND


def test_draft_write_refreshes_filter_albums(impl, ctx):
    d = albums.create_album_draft(ctx)["draft_id"]
    albums.add_album_draft_change(ctx, d, change("set_settings", "4", write_tags=True))
    written = albums.update_albums_from_draft(ctx, d)
    assert written["job_id"] is not None
    assert runtime.jobs().wait(written["job_id"]) == "succeeded"
    tagged = runtime.db().query_one("SELECT COUNT(*) FROM PhotoTags WHERE album_id = 4 AND removed_timestamp IS NULL")
    assert tagged[0] == 6
    assert albums.get_album(ctx, 4)["last_refresh"] is not None
    assert jobs.get_job(ctx, written["job_id"])["result"]["changed"] == 1


def test_generated_sub_albums_two_levels(impl, ctx):
    venice = albums.get_album(ctx, 3)["photo_count"]         # the Venice photos not in review
    albums.update_album(ctx, 3, {"group_by": ["year", "month"]})
    years = albums.list_generated_sub_albums(ctx, 3)["items"]
    assert [(g["keys"], g["count"], g["has_children"]) for g in years] == [(["2022"], venice, True)]
    months = albums.list_generated_sub_albums(ctx, 3, ["2022"])["items"]
    assert len(months) == 1 and months[0]["count"] == venice and not months[0]["has_children"]
    assert code_of(lambda: albums.list_generated_sub_albums(ctx, 3, ["2022", months[0]["keys"][1]])) \
        is ErrorCode.INVALID_INPUT
    made = albums.create_album_from_generated(ctx, 3, ["2022"], "Venice 2022 again")
    assert made["parent_id"] == 1 and made["membership"] == "filter" and made["group_by"] == ["month"]
    assert made["rules"]["root"]["items"][0]["node"] == albums.get_album(ctx, 3)["rules"]["root"]
    assert made["photo_count"] == venice


def test_albums_from_a_tag(impl, ctx):
    preview = albums.preview_albums_from_tag(ctx, "Trips", True)
    assert preview == {"albums_to_create": 3, "names": ["Trips", "Trips > Italy", "Trips > Italy > Venice"]}
    made = albums.create_albums_from_tag(ctx, "Trips", "hand_picked", None, True)
    assert made["updated"] == [1] and len(made["created"]) == 2 and made["photos_added"] == 32
    italy = albums.get_album(ctx, made["created"][0])
    assert italy["path"] == ["Trips", "Italy"] and italy["photo_count"] == 18
    family = albums.create_albums_from_tag(ctx, "Family", "filter", None, False)
    album = albums.get_album(ctx, family["created"][0])
    assert album["membership"] == "filter" and album["rules"]["root"]["items"][0]["node"]["kind"] == "tag"
    assert code_of(lambda: albums.preview_albums_from_tag(ctx, "Nope", False)) is ErrorCode.NOT_FOUND
    assert code_of(lambda: albums.create_albums_from_tag(ctx, "Family", "hand_picked", 3, False)) \
        is ErrorCode.CONFLICT


def test_folder_tree_album(impl, ctx):
    tree = albums.create_folder_tree_album(ctx, CARD, "D:/Cards/2019 Tuscany")
    assert tree["name"] == "2019 Tuscany" and tree["is_folder_tree"] and tree["write_tags"]
    assert tree["group_by"] == ["original_folder"] and tree["photo_count"] == 19
    assert tree["rules"]["root"]["items"][0]["node"]["kind"] == "original_folder"
    again = albums.create_folder_tree_album(ctx, CARD, "D:/Cards/2019 Tuscany/")
    assert again["album_id"] == tree["album_id"]
    tagged = runtime.db().query_one("SELECT COUNT(DISTINCT photo_id) FROM PhotoTags WHERE album_id = ? "
                                    "AND removed_timestamp IS NULL", (tree["album_id"],))[0]
    assert tagged == 19
    assert code_of(lambda: albums.create_folder_tree_album(ctx, "nope", "D:/x")) is ErrorCode.NOT_FOUND
    assert code_of(lambda: albums.create_folder_tree_album(ctx, CARD, "E:/Elsewhere")) is ErrorCode.NOT_FOUND


def test_reading_calls(impl, ctx):
    assert [a["name"] for a in albums.find_albums(ctx, "an")["items"]] == ["Tuscany 2019"]
    assert [a["name"] for a in albums.find_albums(ctx, "t", include_filter_albums=False)["items"]] == \
        ["Trips", "Tuscany 2019"]
    assert code_of(lambda: albums.find_albums(ctx, " ")) is ErrorCode.INVALID_INPUT
    sub = albums.create_album(ctx, {"name": "Siena days", "parent_id": 2, "position": 0})["album_id"]
    albums.add_to_album(ctx, sub, [7, 1])
    both = [p["photo_id"] for p in albums.list_album_photos(ctx, 2, include_sub_albums=True)["items"]]
    assert both == [1, 2, 3, 4, 5, 6, 7]
    by_name = albums.list_album_photos(ctx, 2, sort=[{"field": "file_name", "descending": True}])["items"]
    assert [p["photo_id"] for p in by_name] == [6, 5, 4, 3, 2, 1]
    page = albums.list_album_photos(ctx, 2, page_size=4)
    assert len(page["items"]) == 4 and page["next_cursor"]
    rest = albums.list_album_photos(ctx, 2, page_size=4, cursor=page["next_cursor"])
    assert [p["photo_id"] for p in rest["items"]] == [5, 6] and rest["next_cursor"] == ""
    assert albums.get_album(ctx, 2)["photo_count_with_sub_albums"] == 7
    in_photo = albums.list_photo_albums(ctx, 1)
    assert [p["path"] for p in in_photo] == [["Trips", "Tuscany 2019"], ["Trips", "Tuscany 2019", "Siena days"]]
    albums.set_album_parent(ctx, 3, 1, 0)                 # reorder only
    assert [a["name"] for a in albums.list_albums(ctx, 1)["items"]] == ["Venice 2022", "Tuscany 2019"]
    assert albums.list_album_history(ctx, 3)["items"] == []
