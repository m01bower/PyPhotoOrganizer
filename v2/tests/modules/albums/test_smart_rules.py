"""Smart albums own their rules (CC-018), on the real albums module: stored per album, checked
like a filter, never shared through a saved filter, and the self-reference rule (an album may
name an album above it with what is inside it; naming itself, an album inside it, or reaching
itself through other smart albums' rules is refused), on create, change, convert and move."""
from __future__ import annotations

import json

import pytest

from core.albums import service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import runtime

# The sample tree: 1 Trips (hand-picked) > 2 Tuscany 2019 (hand-picked, photos 1-6),
# 3 Venice 2022 (smart, city Venice); 4 Best of (top level, smart, four stars and up).


def code_of(call):
    with pytest.raises(ServiceError) as e:
        call()
    return e.value.code


def rules(*nodes):
    return {"version": 1, "include_in_review": False,
            "root": {"type": "group", "negate": False, "items": [{"join": "and", "node": n} for n in nodes]}}


def in_album(*ids, below=False):
    return {"type": "rule", "kind": "in_album", "album_ids": list(ids), "include_sub_albums": below}


FOUR_UP = {"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]}
FAVOURITE = {"type": "rule", "kind": "favourite"}


def smart(ctx, name, f, parent=None):
    return albums.create_album(ctx, {"name": name, "parent_id": parent, "membership": "filter", "rules": f})


def test_rules_are_stored_per_album_and_saved_filters_untouched(impl, ctx):
    saved_before = runtime.db().query_one("SELECT COUNT(*) FROM SavedQueries")[0]
    a = smart(ctx, "Stars A", rules(FOUR_UP))
    b = albums.create_album_from_filter(ctx, "Stars B", rules(FOUR_UP), None)
    assert runtime.db().query_one("SELECT COUNT(*) FROM SavedQueries")[0] == saved_before
    stored = runtime.db().query_one("SELECT rules_json FROM Albums WHERE id = ?", (a["album_id"],))[0]
    assert json.loads(stored)["root"] == rules(FOUR_UP)["root"]
    albums.update_album(ctx, a["album_id"], {"rules": rules(FAVOURITE)})
    assert albums.get_album(ctx, a["album_id"])["rules"]["root"] == rules(FAVOURITE)["root"]
    assert albums.get_album(ctx, b["album_id"])["rules"]["root"] == rules(FOUR_UP)["root"]   # B keeps its own
    assert albums.get_album(ctx, b["album_id"])["photo_count"] == 6
    assert albums.get_album(ctx, a["album_id"])["photo_count"] == 2


def test_rules_are_checked_like_a_filter(impl, ctx):
    bad = rules({"type": "rule", "kind": "weather"})
    assert code_of(lambda: smart(ctx, "Bad", bad)) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: smart(ctx, "Bad", None)) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.update_album(ctx, 4, {"rules": bad})) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.update_album(ctx, 2, {"rules": rules(FOUR_UP)})) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.create_album(ctx, {"name": "X", "rules": rules(FOUR_UP)})) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.set_album_membership(ctx, 2, "filter")) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.set_album_membership(ctx, 4, "hand_picked", rules(FOUR_UP))) \
        is ErrorCode.INVALID_INPUT


def test_convert_both_ways(impl, ctx):
    picked = albums.set_album_membership(ctx, 4, "hand_picked")
    assert picked["membership"] == "hand_picked" and picked["rules"] is None and picked["photo_count"] == 6
    assert runtime.db().query_one("SELECT rules_json FROM Albums WHERE id = 4")[0] is None
    back = albums.set_album_membership(ctx, 4, "filter", rules(FAVOURITE))
    assert back["membership"] == "filter" and back["rules"]["root"] == rules(FAVOURITE)["root"]
    assert back["photo_count"] == 2


def test_naming_itself_or_inside_it_is_refused(impl, ctx):
    assert code_of(lambda: albums.update_album(ctx, 4, {"rules": rules(in_album(4))})) is ErrorCode.CONFLICT
    child = smart(ctx, "Best child", rules(FAVOURITE), parent=4)
    assert code_of(lambda: albums.update_album(ctx, 4, {"rules": rules(in_album(child["album_id"]))})) \
        is ErrorCode.CONFLICT
    assert code_of(lambda: albums.update_album(ctx, 4, {"rules": rules(in_album(4, below=True))})) \
        is ErrorCode.CONFLICT
    assert code_of(lambda: albums.set_album_membership(ctx, 2, "filter", rules(in_album(2)))) is ErrorCode.CONFLICT


def test_naming_an_album_above_is_allowed(impl, ctx):
    within = smart(ctx, "Within Trips", rules(FOUR_UP, in_album(1, below=True)), parent=1)
    assert within["photo_count"] == 2                        # four stars and up in Trips: photos 3 and 4
    sibling = smart(ctx, "Also within Trips", rules(FAVOURITE, in_album(1, below=True)), parent=1)
    assert sibling["photo_count"] >= 1                       # two siblings both naming Trips: no loop
    plain = smart(ctx, "Trips alone", rules(in_album(1)), parent=1)
    assert plain["photo_count"] == 0                         # Trips holds no photos of its own


def test_reaching_itself_through_other_smart_albums_is_refused(impl, ctx):
    a = smart(ctx, "Chain A", rules(in_album(4)))
    b = smart(ctx, "Chain B", rules(in_album(a["album_id"])))
    c = smart(ctx, "Chain C", rules(in_album(b["album_id"])))
    assert c["photo_count"] == 6
    assert code_of(lambda: albums.update_album(ctx, 4, {"rules": rules(in_album(c["album_id"]))})) \
        is ErrorCode.CONFLICT
    assert albums.get_album(ctx, 4)["rules"]["root"] == rules(FOUR_UP)["root"]   # nothing changed


def test_a_move_that_would_close_a_loop_is_refused(impl, ctx):
    holder = albums.create_album(ctx, {"name": "Holder"})["album_id"]
    albums.add_to_album(ctx, holder, [1, 2])
    s = smart(ctx, "Reads holder", rules(in_album(holder, below=True)))
    t = smart(ctx, "Reads S", rules(in_album(s["album_id"])))
    assert t["photo_count"] == 2
    # Under Holder, T's photos would be part of what S reads, and S's are T's.
    assert code_of(lambda: albums.set_album_parent(ctx, t["album_id"], holder)) is ErrorCode.CONFLICT
    assert albums.get_album(ctx, t["album_id"])["parent_id"] is None
    # Moving S itself under Holder is fine: Holder is then above it.
    assert albums.set_album_parent(ctx, s["album_id"], holder)["parent_id"] == holder


def test_names_are_unique_ignoring_case(impl, ctx):
    assert code_of(lambda: smart(ctx, "best OF", rules(FOUR_UP))) is ErrorCode.CONFLICT
    assert code_of(lambda: albums.create_album_from_filter(ctx, "VENICE 2022", rules(FOUR_UP), 1)) \
        is ErrorCode.CONFLICT
