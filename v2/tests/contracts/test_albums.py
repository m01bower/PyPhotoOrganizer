"""Contract tests for C9 Albums. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.albums import service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.filters import service as filters
from core.jobs import service as jobs
from core.ratings import service as ratings
from core.shared import runtime

# The sample tree: 1 Trips (hand-picked, no photos of its own) > 2 Tuscany 2019 (hand-picked:
# photos 1-6) and 3 Venice 2022 (smart: its own rule, city Venice, 13 photos); 4 Best of (top
# level, smart: its own rule, four stars and up: photos 3, 4, 9, 10, 15, 16). Only two kinds
# (CC-018); a smart album owns its rules (no saved filter).


def _rules(*nodes, join="and"):
    return {"version": filters.FILTER_VERSION, "include_in_review": False,
            "root": {"type": "group", "negate": False, "items": [{"join": join, "node": n} for n in nodes]}}


def _in_album(*ids, below=False):
    return {"type": "rule", "kind": "in_album", "album_ids": list(ids), "include_sub_albums": below}


FOUR_UP = {"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]}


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
    # CC-021: every listed album carries its count with what is inside it (distinct photos)
    assert top[0]["photo_count_with_sub_albums"] == 19 and top[1]["photo_count_with_sub_albums"] == top[1]["photo_count"]
    assert kids["Tuscany 2019"]["photo_count_with_sub_albums"] == 6
    picker = albums.list_albums(ctx, 1, include_filter_albums=False)["items"]
    assert [a["name"] for a in picker] == ["Tuscany 2019"]
    detail = albums.get_album(ctx, 1)
    assert detail["membership"] == "hand_picked" and detail["photo_count"] == 0
    assert detail["photo_count_with_sub_albums"] == 19 and detail["rules"] is None
    assert code_of(lambda: albums.get_album(ctx, 999)) is ErrorCode.NOT_FOUND


def test_names_unique_across_the_archive(impl, ctx):
    rome = albums.create_album(ctx, {"name": "Rome", "parent_id": 1})
    assert rome["membership"] == "hand_picked" and rome["write_tags"] and rome["path"] == ["Trips", "Rome"]
    assert code_of(lambda: albums.create_album(ctx, {"name": "rome", "parent_id": 1})) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.create_album(ctx, {"name": "ROME"})) is ErrorCode.CONFLICT   # anywhere (D-23)
    for bad in ("", "A|B", "x" * 101):
        assert code_of(lambda: albums.create_album(ctx, {"name": bad})) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.update_album(ctx, rome["album_id"], {"name": "Tuscany 2019"})) is ErrorCode.CONFLICT


def test_only_two_kinds(impl, ctx):
    assert code_of(lambda: albums.create_album(ctx, {"name": "Holder", "membership": "none"})) \
        is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.set_album_membership(ctx, 2, "none")) is ErrorCode.INVALID_INPUT
    kinds = {a["membership"] for a in albums.find_albums(ctx, "e")["items"]} | \
        {a["membership"] for a in albums.list_albums(ctx)["items"]}
    assert kinds <= {"hand_picked", "filter"}


def test_smart_album_owns_its_rules(impl, ctx):
    _no_stars_on_22(ctx)
    no_rules = {"name": "Stars", "parent_id": 1, "membership": "filter"}
    assert code_of(lambda: albums.create_album(ctx, no_rules)) is ErrorCode.INVALID_INPUT
    bad = {**no_rules, "rules": {"version": filters.FILTER_VERSION, "root": {"type": "rule"}}}
    assert code_of(lambda: albums.create_album(ctx, bad)) is ErrorCode.INVALID_INPUT
    picked_with_rules = {"name": "Picked", "rules": _rules(FOUR_UP)}
    assert code_of(lambda: albums.create_album(ctx, picked_with_rules)) is ErrorCode.INVALID_INPUT
    inside = {"name": "Picked", "parent_id": 3}
    assert code_of(lambda: albums.create_album(ctx, inside)) is ErrorCode.CONFLICT
    # "Within Trips" is now a rule of its own: In album Trips, with what is inside it.
    stars = albums.create_album(ctx, {**no_rules, "rules": _rules(FOUR_UP, _in_album(1, below=True))})
    assert stars["photo_count"] == 2              # four stars and up, within Trips: photos 3 and 4
    detail = albums.get_album(ctx, stars["album_id"])
    assert detail["rules"]["root"]["items"][0]["node"]["kind"] == "rating"
    before = [s["filter_id"] for s in filters.list_saved_filters(ctx, page_size=200)["items"]]
    albums.update_album(ctx, stars["album_id"], {"rules": _rules(FOUR_UP)})
    assert albums.get_album(ctx, stars["album_id"])["photo_count"] == 6
    assert albums.get_album(ctx, 4)["photo_count"] == 6            # another album's rules are its own
    assert [s["filter_id"] for s in filters.list_saved_filters(ctx, page_size=200)["items"]] == before
    assert code_of(lambda: albums.update_album(ctx, 2, {"rules": _rules(FOUR_UP)})) is ErrorCode.INVALID_INPUT


def test_set_album_shared_with(impl, ctx):
    assert albums.get_album(ctx, 2)["shared_with"] == []
    shared = albums.set_album_shared_with(ctx, 2, [2, 1, 2])         # the operator (1) and repeats drop out
    assert shared["shared_with"] == [2]
    assert [a["shared_with"] for a in albums.list_albums(ctx, 1)["items"] if a["album_id"] == 2] == [[2]]
    assert code_of(lambda: albums.set_album_shared_with(ctx, 2, [999])) is ErrorCode.NOT_FOUND
    assert code_of(lambda: albums.set_album_shared_with(ctx, 2, list(range(2, 2 + albums.MAX_SHARED_WITH + 1)))) \
        in (ErrorCode.INVALID_INPUT, ErrorCode.NOT_FOUND)
    assert code_of(lambda: albums.set_album_shared_with(ctx, 999, [])) is ErrorCode.NOT_FOUND
    albums.set_album_protected(ctx, 2, True)                         # allowed on a protected album
    assert albums.set_album_shared_with(ctx, 2, [])["shared_with"] == []


def test_add_and_remove_photos(impl, ctx):
    r = albums.add_to_album(ctx, 2, [5, 6, 7, 999_999])
    assert r["changed"] == 1 and [(f["id"], f["code"]) for f in r["failed"]] == [(999_999, "NOT_FOUND")]
    assert albums.add_to_album(ctx, 2, [7]) == {"changed": 0, "failed": []}
    assert [a["album_id"] for a in albums.list_recent_albums(ctx)["items"]][0] == 2
    assert code_of(lambda: albums.add_to_album(ctx, 3, [1])) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.add_to_album(ctx, 4, [1])) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.add_to_album(ctx, 2, [])) is ErrorCode.INVALID_INPUT
    assert albums.remove_from_album(ctx, 2, [7, 8])["changed"] == 1
    in_photo = {a["album_id"]: a for a in albums.list_photo_albums(ctx, 3)}
    assert in_photo[2]["membership"] == "hand_picked" and in_photo[4]["membership"] == "filter"
    assert "filter_id" not in in_photo[4] and "scope" not in in_photo[4]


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
    assert code_of(lambda: albums.undo_album_change(ctx, 1)) is ErrorCode.CONFLICT       # album 2's change (CC-090)
    assert albums.get_album(ctx, 2)["parent_id"] is None
    undone = albums.undo_album_change(ctx, 2)
    assert undone["action"] == "move" and albums.get_album(ctx, 2)["parent_id"] == 1
    albums.delete_album(ctx, 2)
    albums.undo_album_change(ctx)
    assert albums.get_album(ctx, 2)["photo_count"] == 6


def test_undo_with_nothing_to_undo(impl, ctx):
    assert code_of(lambda: albums.undo_album_change(ctx)) is ErrorCode.CONFLICT


def test_self_reference_through_in_album_is_refused(impl, ctx):
    _no_stars_on_22(ctx)
    assert code_of(lambda: albums.update_album(ctx, 3, {"rules": _rules(_in_album(3))})) is ErrorCode.CONFLICT
    other = albums.create_album(ctx, {"name": "Copy of Venice", "membership": "filter", "rules": _rules(_in_album(3))})
    assert other["photo_count"] == 13
    # Venice 2022 reaching itself through Copy of Venice
    assert code_of(lambda: albums.update_album(ctx, 3, {"rules": _rules(_in_album(other["album_id"]))})) \
        is ErrorCode.CONFLICT
    # naming the album above it, with what is inside, is allowed
    inside_trips = albums.update_album(ctx, 3, {"rules": _rules(FOUR_UP, _in_album(1, below=True))})
    assert inside_trips["photo_count"] == 2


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
    saved_before = filters.list_saved_filters(ctx, page_size=200)["items"]
    made = albums.create_album_from_filter(ctx, "Favourites", fav, None)
    assert made["membership"] == "filter" and made["photo_count"] == 2 and made["rules"] == fav
    assert filters.list_saved_filters(ctx, page_size=200)["items"] == saved_before   # no saved filter made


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
    four_up = filters.create_saved_filter(ctx, "Four stars and up", _rules(FOUR_UP))
    albums.update_album(ctx, 2, {"suggest_filter_id": four_up["filter_id"]})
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


def test_a_smart_album_with_no_rules_holds_every_photo(impl, ctx):
    # D-47: no rules means every photo, exactly Photos › All photos; one rule narrows it.
    empty = {"version": 1, "include_in_review": False, "root": {"type": "group", "negate": False, "items": []}}
    a = albums.create_album(ctx, {"name": "Everything", "parent_id": None, "membership": "filter", "rules": empty})
    every = filters.list_photos(ctx, filters.get_node_filter(ctx, "library:all"), page_size=1)["total"]
    assert a["photo_count"] == every > 0
    assert albums.list_album_photos(ctx, a["album_id"], page_size=1)["total"] == every
    four_up = {"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]}
    narrowed = albums.update_album(ctx, a["album_id"], {"rules": {**empty, "root": {**empty["root"], "items": [
        {"join": "and", "node": four_up}]}}})
    assert 0 < narrowed["photo_count"] < every


def test_album_cover_is_chosen_and_falls_back_to_the_first_photo(impl, ctx):  # CC-062
    first = albums.list_album_photos(ctx, 2, page_size=1)["items"][0]["photo_id"]
    assert albums.get_album_cover(ctx, 2)["photo_id"] == first           # nothing chosen: the first photo
    assert albums.set_album_cover(ctx, 2, 4)["photo_id"] == 4
    assert albums.get_album_cover(ctx, 2)["photo_id"] == 4
    # the cover leaves the album: the first photo again
    albums.remove_from_album(ctx, 2, [4])
    assert albums.get_album_cover(ctx, 2)["photo_id"] == first
    albums.add_to_album(ctx, 2, [4])
    assert albums.get_album_cover(ctx, 2)["photo_id"] == 4                # back in: the choice is kept
    assert albums.set_album_cover(ctx, 2, None)["photo_id"] == first     # cleared
    # smart albums too; an album holding only albums takes a photo of an album inside it
    assert albums.set_album_cover(ctx, 4, 10)["photo_id"] == 10
    assert albums.get_album_cover(ctx, 1) is not None
    assert albums.set_album_cover(ctx, 1, 5)["photo_id"] == 5
    assert code_of(lambda: albums.set_album_cover(ctx, 2, 9)) is ErrorCode.INVALID_INPUT    # not in the album
    assert code_of(lambda: albums.set_album_cover(ctx, 2, "4")) is ErrorCode.INVALID_INPUT  # type: ignore[arg-type]
    assert code_of(lambda: albums.set_album_cover(ctx, 999, 1)) is ErrorCode.NOT_FOUND
    assert code_of(lambda: albums.get_album_cover(ctx, 999)) is ErrorCode.NOT_FOUND


def test_a_folder_tree_albums_own_folders(impl, ctx):
    """CC-067: New folder, Move to folder (the album only), the album_folder rule and the album's folder
    headings, Rename, Remove empty folder and Undo, on the sample's 2019 Tuscany folder."""
    card = "2019-06-20T18:00:00_card" if impl == "standin" else runtime.db().query_one(
        "SELECT DISTINCT import_session_id FROM PhotoFolders WHERE folder_path = 'D:/Cards/2019 Tuscany'")[0]
    tree = albums.create_folder_tree_album(ctx, card, "D:/Cards/2019 Tuscany", "Tuscany trip")
    aid = tree["album_id"]
    folders = albums.list_album_folders(ctx, aid)
    assert [(f["folder"], f["name"], f["depth"]) for f in folders] == [("", "Tuscany trip", 0)]
    every = folders[0]["total_count"]
    assert every >= 3 and folders[0]["photo_count"] == every
    ids = albums.list_album_folder_photos(ctx, aid, "", page_size=500)["items"]
    assert len(ids) == every

    made = albums.create_album_folder(ctx, aid, "", "Siena")
    assert made == {**made, "folder": "Siena", "name": "Siena", "depth": 1, "photo_count": 0, "made_here": True}
    assert code_of(lambda: albums.create_album_folder(ctx, aid, "", "siena")) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.create_album_folder(ctx, aid, "Nowhere", "x")) is ErrorCode.NOT_FOUND
    moved = albums.set_album_folder(ctx, aid, ids[:2], "Siena")
    assert moved["changed"] == 2 and moved["folder"] == "Siena" and moved["name"] == "Siena"
    assert sorted(albums.list_album_folder_photos(ctx, aid, "siena")["items"]) == sorted(ids[:2])
    assert albums.set_album_folder(ctx, aid, ids[:1], "Siena")["changed"] == 0
    assert albums.set_album_folder(ctx, aid, [99_999], "Siena")["failed"][0]["code"] == "NOT_FOUND"

    rule = {"type": "rule", "kind": "album_folder", "album_ids": [aid], "folder": "Siena"}
    found = filters.list_photos(ctx, _rules(rule) | {"include_in_review": True}, page_size=100)["items"]
    assert sorted(p["photo_id"] for p in found) == sorted(ids[:2])
    whole = _rules({**rule, "folder": "", "include_below": True}) | {"include_in_review": True}
    heads = filters.list_photo_groups(ctx, whole, ["folder"], page_size=50)["groups"]["items"]
    assert [(g["keys"], g["label"], g["level"], g["count"]) for g in heads] == [
        (["/"], "Tuscany trip", 1, every - 2), (["/Siena"], "Siena", 1, 2)]

    renamed = albums.update_album_folder(ctx, aid, "Siena", "Siena day")
    assert renamed["folder"] == "Siena day" and renamed["photo_count"] == 2
    assert code_of(lambda: albums.delete_album_folder(ctx, aid, "Siena day")) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.update_album_folder(ctx, aid, "", "Top")) is ErrorCode.INVALID_INPUT
    entry = albums.undo_album_change(ctx)
    assert entry["action"] == "folders"
    assert [f["folder"] for f in albums.list_album_folders(ctx, aid)] == ["", "Siena"]
    albums.set_album_folder(ctx, aid, ids[:2], "")
    albums.delete_album_folder(ctx, aid, "Siena")
    assert [f["folder"] for f in albums.list_album_folders(ctx, aid)] == [""]
    assert code_of(lambda: albums.list_album_folders(ctx, 2)) is ErrorCode.INVALID_INPUT


def test_photos_go_into_every_kind_of_album(impl, ctx):
    """CC-069: Add to album lists every album with how it takes photos; a photo from elsewhere goes into a
    folder of a folder-tree album (a member there, counted and shown alike, taken out again); a smart album
    whose rules look for a tag takes photos by giving them that tag; one whose rules can't be met says why."""
    card = "2019-06-20T18:00:00_card" if impl == "standin" else runtime.db().query_one(
        "SELECT DISTINCT import_session_id FROM PhotoFolders WHERE folder_path = 'D:/Cards/2019 Tuscany'")[0]
    aid = albums.create_folder_tree_album(ctx, card, "D:/Cards/2019 Tuscany", "Tuscany trip")["album_id"]
    tagged = albums.create_album(ctx, {"name": "Family", "membership": "filter", "rules": _rules(
        {"type": "rule", "kind": "tag", "tag_paths": ["Family|Anna"], "include_below": True}) | {"include_in_review": True}})
    targets = {t["name"]: t for t in albums.list_album_targets(ctx)}
    assert targets["Trips"]["add_by"] == "photos" and targets["Tuscany 2019"]["depth"] == 1
    assert targets["Tuscany 2019"]["path"] == ["Trips", "Tuscany 2019"]
    assert targets["Tuscany trip"]["add_by"] == "folder"
    assert targets["Family"]["add_by"] == "tags" and targets["Family"]["tags"] == ["Family|Anna"]
    assert targets["Best of"]["add_by"] == "none" and targets["Best of"]["reason"]
    assert [t["name"] for t in albums.list_album_targets(ctx)][:3] == ["Trips", "Tuscany 2019", "Venice 2022"]

    inside = set(albums.list_album_folder_photos(ctx, aid, "", page_size=500)["items"])
    outsider = next(p["photo_id"] for p in filters.list_photos(ctx, None, page_size=200)["items"] if p["photo_id"] not in inside)
    before = albums.get_album(ctx, aid)["photo_count"]
    albums.create_album_folder(ctx, aid, "", "Siena")
    put = albums.set_album_folder(ctx, aid, [outsider], "Siena")
    assert put["changed"] == 1 and put["added"] == 1 and put["failed"] == []
    siena = next(f for f in albums.list_album_folders(ctx, aid) if f["folder"] == "Siena")
    assert siena["photo_count"] == 1 and albums.get_album(ctx, aid)["photo_count"] == before + 1
    rule = {"type": "rule", "kind": "album_folder", "album_ids": [aid], "folder": "Siena"}
    shown = filters.list_photos(ctx, _rules(rule) | {"include_in_review": True}, page_size=10)["items"]
    assert [p["photo_id"] for p in shown] == [outsider]
    # taken out again: only a photo put in by hand; one that came from the folder stays
    out = albums.remove_from_album(ctx, aid, [outsider, min(inside)])
    assert out["changed"] == 1 and [f["code"] for f in out["failed"]] == ["CONFLICT"]
    assert albums.get_album(ctx, aid)["photo_count"] == before
    albums.undo_album_change(ctx)
    assert albums.get_album(ctx, aid)["photo_count"] == before + 1
    # Add to album on a folder-tree album: its top folder, photos already in stay where they are
    assert albums.add_to_album(ctx, aid, [outsider])["changed"] == 0

    added = albums.add_to_album(ctx, tagged["album_id"], [outsider])
    assert added == {"changed": 1, "failed": []}
    assert outsider in {p["photo_id"] for p in albums.list_album_photos(ctx, tagged["album_id"], page_size=50)["items"]}
    assert code_of(lambda: albums.add_to_album(ctx, 4, [outsider])) is ErrorCode.CONFLICT
