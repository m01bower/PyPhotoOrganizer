"""Album tags, the audit route, history and Undo, on the real albums module."""
from __future__ import annotations

import json

import pytest

from core.albums import service as albums
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.filters import service as filters
from core.shared import fakes, runtime


def code_of(call):
    with pytest.raises(ServiceError) as e:
        call()
    return e.value.code


def album_tags(photo_id, active=True):
    sql = "SELECT tag_path FROM PhotoTags WHERE photo_id = ? AND origin = 'album'"
    sql += " AND removed_timestamp IS NULL" if active else " AND removed_timestamp IS NOT NULL"
    return sorted(r[0] for r in runtime.db().query(sql, (photo_id,)))


def test_summaries_match_the_sample_library(impl, ctx):
    got = {p["photo_id"]: p for p in albums.list_album_photos(ctx, 2)["items"]}
    for pid, mine in got.items():
        want = fakes.summary(fakes.library().photos[pid])
        for key in ("photo_id", "file_name", "media_kind", "rating", "colour_label", "favourite", "red_x",
                    "review_status", "date_level", "stage", "thumbnail_version"):
            assert mine[key] == want[key], (pid, key)
        assert mine["taken"]["value"] == want["taken"]["value"]


def test_hand_picked_albums_write_their_path(impl, ctx):
    albums.add_to_album(ctx, 2, [7])
    assert album_tags(7) == ["Albums|Trips|Tuscany 2019"]
    pending = runtime.db().query_one("SELECT written_to_file, album_id FROM PhotoTags WHERE photo_id = 7 "
                                     "AND origin = 'album'")
    assert pending["written_to_file"] == 0 and pending["album_id"] == 2
    albums.update_album(ctx, 1, {"name": "Journeys"})             # renaming a parent retags the branch
    assert album_tags(7) == ["Albums|Journeys|Tuscany 2019"]
    assert album_tags(7, active=False) == ["Albums|Trips|Tuscany 2019"]
    albums.update_album(ctx, 2, {"tag_mode": "custom", "tag_path": "Selects|Tuscany best"})
    assert album_tags(7) == ["Selects|Tuscany best"]
    albums.remove_from_album(ctx, 2, [7])
    assert album_tags(7) == []


def test_changes_go_through_the_audit_route(impl, ctx):
    albums.add_to_album(ctx, 2, [7, 8])
    albums.update_album(ctx, 2, {"name": "Tuscany"})
    rows = runtime.db().query("SELECT field, old_value, new_value FROM ChangeLog WHERE request_id = ? "
                              "ORDER BY id", (ctx.request_id,))
    fields = [r["field"] for r in rows]
    assert "photos" in fields and "album_name" in fields and "tags" in fields and "history" in fields
    name = next(r for r in rows if r["field"] == "album_name")
    assert json.loads(name["old_value"]) == "Tuscany 2019" and json.loads(name["new_value"]) == "Tuscany"
    before = runtime.db().query_one("SELECT COUNT(*) FROM ChangeLog")[0]
    albums.update_album(ctx, 2, {"name": "Tuscany"})               # the same value is not a change
    albums.add_to_album(ctx, 2, [7])
    assert runtime.db().query_one("SELECT COUNT(*) FROM ChangeLog")[0] == before


def test_write_as_tags_filter_album_with_grouping(impl, ctx):
    albums.update_album(ctx, 4, {"write_tags": True, "group_by": ["city"]})
    # four stars and up: photos 3, 4, 9, 10, 15, 16 (Tuscany: Siena, Florence, Pienza by i % 3)
    assert album_tags(3) == ["Albums|Best of|Pienza"] and album_tags(4) == ["Albums|Best of|Siena"]
    tagged = runtime.db().query_one("SELECT COUNT(DISTINCT photo_id) FROM PhotoTags WHERE album_id = 4 "
                                    "AND removed_timestamp IS NULL")[0]
    assert tagged == 6
    albums.update_album(ctx, 4, {"write_tags": False})
    assert album_tags(3) == []


def test_check_filter_albums_for_changed_photos(impl, ctx):
    from core.ratings import service as ratings
    albums.update_album(ctx, 4, {"write_tags": True})
    ratings.set_rating(ctx, [1], 5)
    assert album_tags(1) == []
    result = albums.check_filter_albums_for_photos(ctx, [1])
    assert result["photos_checked"] == 1 and result["joined"] == 1 and result["albums_changed"] >= 1
    assert album_tags(1) == ["Albums|Best of"]
    assert code_of(lambda: albums.check_filter_albums_for_photos(ctx, [])) is ErrorCode.INVALID_INPUT


def test_delete_preview_and_tags(impl, ctx):
    albums.add_to_album(ctx, 2, [7])
    preview = albums.preview_delete_album(ctx, 2)
    assert preview["albums"] == 1 and preview["photos_losing_tags"] == 7
    assert preview["keywords_kept"] >= 1                 # "Trips" stays: the photos' own tag Trips|Italy has it
    result = albums.delete_album(ctx, 2)
    assert result == {"albums_deleted": 1, "photos_losing_tags": 1}
    assert album_tags(7) == [] and album_tags(7, active=False) == ["Albums|Trips|Tuscany 2019"]
    history = albums.list_album_history(ctx, 2)["items"]
    assert history[0]["action"] == "delete" and history[0]["description"] == "deleted; it was under Trips"


def test_undo_rename_convert_and_merge(impl, ctx):
    albums.update_album(ctx, 2, {"name": "Tuscany"})
    assert albums.list_album_history(ctx, 2)["items"][0]["description"] == \
        "previously the album Tuscany 2019 under Trips"
    albums.undo_album_change(ctx)
    assert albums.get_album(ctx, 2)["name"] == "Tuscany 2019"

    none_found = {"version": 1, "include_in_review": False, "root": {"type": "group", "negate": False, "items": [
        {"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": [0]}}]}}
    albums.set_album_membership(ctx, 2, "filter", none_found)
    assert albums.get_album(ctx, 2)["photo_count"] == 0
    albums.undo_album_change(ctx)
    restored = albums.get_album(ctx, 2)
    assert restored["membership"] == "hand_picked" and restored["photo_count"] == 6

    extra = albums.create_album(ctx, {"name": "Extra", "parent_id": 1})["album_id"]
    sub = albums.create_album(ctx, {"name": "Extra sub", "parent_id": extra})["album_id"]
    albums.add_to_album(ctx, extra, [7, 1])
    albums.delete_album_by_merging(ctx, extra, 2)
    assert albums.get_album(ctx, 2)["photo_count"] == 7 and albums.get_album(ctx, sub)["parent_id"] == 2
    undone = albums.undo_album_change(ctx)
    assert undone["action"] == "merge"
    assert albums.get_album(ctx, 2)["photo_count"] == 6 and albums.get_album(ctx, sub)["parent_id"] == extra
    assert sorted(p["photo_id"] for p in albums.list_album_photos(ctx, extra)["items"]) == [1, 7]
    albums.undo_album_change(ctx)                        # the create of Extra sub
    assert code_of(lambda: albums.get_album(ctx, sub)) is ErrorCode.NOT_FOUND


def test_undo_refused_when_the_name_is_taken(impl, ctx):
    albums.update_album(ctx, 2, {"name": "Tuscany"})
    someone_else = RequestContext.new("test", user_id=2)
    albums.create_album(someone_else, {"name": "tuscany 2019"})
    assert code_of(lambda: albums.undo_album_change(ctx)) is ErrorCode.CONFLICT
    assert albums.get_album(ctx, 2)["name"] == "Tuscany"


def test_export_switch_moves_rows(impl, ctx):
    db = runtime.db()
    albums.update_album(ctx, 2, {"export_enabled": False})
    assert db.query_one("SELECT COUNT(*) FROM AlbumMembers WHERE album_id = 2")[0] == 6
    assert albums.get_album(ctx, 2)["photo_count"] == 6
    copies = db.query_one("SELECT COUNT(*) FROM AlbumPhotos WHERE album_id = 2")[0]
    assert copies == db.query_one("SELECT COUNT(*) FROM AlbumPhotos WHERE album_id = 2 "
                                  "AND relative_album_path IS NOT NULL")[0]
    albums.update_album(ctx, 2, {"export_enabled": True})
    assert db.query_one("SELECT COUNT(*) FROM AlbumMembers WHERE album_id = 2")[0] == 0
    assert [p["photo_id"] for p in albums.list_album_photos(ctx, 2)["items"]] == [1, 2, 3, 4, 5, 6]
    assert code_of(lambda: albums.update_album(ctx, 4, {"target_type": "meural"})) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.update_album(ctx, 2, {"export_root_id": 999})) is ErrorCode.NOT_FOUND


def test_within_parent_rule_and_move_preview(impl, ctx):
    within_trips = {"version": 1, "include_in_review": False, "root": {"type": "group", "negate": False, "items": [
        {"join": "and", "node": {"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]}},
        {"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": [1], "include_sub_albums": True}}]}}
    best = albums.create_album(ctx, {"name": "Tuscany best", "parent_id": 1, "membership": "filter",
                                     "rules": within_trips})
    assert best["photo_count"] == 2                      # photos 3 and 4 of Tuscany 2019
    impact = albums.preview_album_move(ctx, 2, None)
    effect = {e["album_id"]: e for e in impact["effects"]}
    assert effect[best["album_id"]]["leave"] == 2 and effect[best["album_id"]]["after"] == 0
    assert impact["become_empty"] == 1
    assert albums.get_album(ctx, 2)["parent_id"] == 1    # nothing moved
    albums.set_album_parent(ctx, 2, None)
    assert albums.get_album(ctx, best["album_id"])["photo_count"] == 0
    moved = albums.set_album_parent(ctx, best["album_id"], None)     # its rules still name Trips: allowed
    assert moved["parent_id"] is None and moved["rules"] == within_trips


def test_self_reference_through_a_chain(impl, ctx):
    def in_album(*ids):
        return {"version": filters.FILTER_VERSION, "include_in_review": False,
                "root": {"type": "group", "negate": False, "items": [
                    {"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": list(ids)}}]}}
    a = albums.create_album_from_filter(ctx, "Chain A", in_album(4), None)
    b = albums.create_album_from_filter(ctx, "Chain B", in_album(a["album_id"]), None)
    assert b["photo_count"] == 6
    assert code_of(lambda: albums.update_album(ctx, a["album_id"], {"rules": in_album(b["album_id"])})) \
        is ErrorCode.CONFLICT
