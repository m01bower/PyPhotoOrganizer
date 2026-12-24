"""Contract tests for L8 Features page and settings. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.settings import service as settings
from core.shared import features, runtime


def test_features_list_every_switch_with_defaults(impl, ctx):
    fs = {f["feature"]: f for f in settings.get_features(ctx)}
    assert len(fs) == 10
    assert fs["similar_photos"]["on"] and not fs["review_before_archive"]["on"]
    assert not fs["google_photos_export"]["on"]
    assert all(isinstance(f["name"], str) and f["name"] for f in fs.values())
    assert fs["review_before_archive"]["name"] == "Wait for my approval"      # the one name on every screen (CC-085)


def test_switching_a_feature_off_reaches_every_module(impl, ctx):
    out = settings.set_feature(ctx, "map_places", False)
    assert {f["feature"]: f["on"] for f in out}["map_places"] is False
    with pytest.raises(ServiceError) as e:
        features.require_feature(runtime.db(), "map_places")
    assert e.value.code is ErrorCode.NOT_AVAILABLE
    with pytest.raises(ServiceError) as off:
        features.require_feature(runtime.db(), "review_before_archive")
    assert off.value.message == "Wait for my approval is off. Turn it on in Settings › Features"
    settings.set_feature(ctx, "map_places", True)
    assert features.is_on(runtime.db(), "map_places")


def test_review_before_archive_sets_auto_approve_level(impl, ctx):
    settings.set_feature(ctx, "review_before_archive", True)
    assert runtime.db().query_one("SELECT auto_approve_level FROM DatabaseMetadata")[0] == 0
    settings.set_feature(ctx, "review_before_archive", False)
    assert runtime.db().query_one("SELECT auto_approve_level FROM DatabaseMetadata")[0] == 5


@pytest.mark.parametrize("bad", ["nonsense", "albums", "metadata_merge"])
def test_unknown_or_core_features_cannot_be_switched(impl, ctx, bad):
    with pytest.raises(ServiceError) as e:
        settings.set_feature(ctx, bad, False)  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_archive_settings_defaults_and_partial_update(impl, ctx):
    s = settings.get_archive_settings(ctx)
    assert s["neighbour_window_minutes"] == 120 and s["neighbour_distance_m"] == 100
    assert s["map_download_detail"] is True and s["rotate_pixels"] is False
    assert s["album_copies_mode"] == "live" and s["new_album_export_default"] is False
    after = settings.update_archive_settings(ctx, {"rotate_pixels": True, "neighbour_distance_m": 250})
    assert after["rotate_pixels"] is True and after["neighbour_distance_m"] == 250
    assert after["map_online_detail"] is True        # untouched keys keep their value
    assert settings.update_archive_settings(ctx, {}) == after


@pytest.mark.parametrize("change", [
    {"neighbour_window_minutes": 30}, {"neighbour_distance_m": 5000}, {"rotate_pixels": 1},
    {"album_copies_mode": "mirror"}, {"theme": "dark"}, {"organization_template": "{MM}/{DD}"},
    {"organization_template": "{YYYY}/{nonsense}"}, {"organization_template": "../{YYYY}"},
])
def test_archive_settings_are_checked(impl, ctx, change):
    with pytest.raises(ServiceError) as e:
        settings.update_archive_settings(ctx, change)  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


# --- People (CC-004) ---------------------------------------------------------------------------

def test_people_start_with_the_operator(impl, ctx):
    people = settings.list_people(ctx)
    assert [(p["person_id"], p["name"], p["is_operator"]) for p in people] == [(1, "Me", True), (2, "Anna", False)]


def test_add_and_rename_a_person(impl, ctx):
    ben = settings.add_person(ctx, "  Ben ")
    assert ben["name"] == "Ben" and not ben["is_operator"] and ben["person_id"] > 2
    assert [p["name"] for p in settings.list_people(ctx)] == ["Me", "Anna", "Ben"]
    assert settings.update_person(ctx, ben["person_id"], "Benjamin")["name"] == "Benjamin"
    assert settings.update_person(ctx, 1, "Michael")["is_operator"] is True


@pytest.mark.parametrize("name, code", [("", ErrorCode.INVALID_INPUT), ("x" * 101, ErrorCode.INVALID_INPUT),
                                        ("anna", ErrorCode.CONFLICT)])
def test_person_names_are_checked(impl, ctx, name, code):
    with pytest.raises(ServiceError) as e:
        settings.add_person(ctx, name)
    assert e.value.code is code


def test_renaming_checks_the_person_and_the_name(impl, ctx):
    with pytest.raises(ServiceError) as e:
        settings.update_person(ctx, 999, "Nobody")
    assert e.value.code is ErrorCode.NOT_FOUND
    with pytest.raises(ServiceError) as e:
        settings.update_person(ctx, 2, "ME")
    assert e.value.code is ErrorCode.CONFLICT
    assert settings.update_person(ctx, 2, "Anna")["name"] == "Anna"     # her own name again is fine


def test_key_bindings_replace_the_changed_keys(impl, ctx):
    assert settings.get_key_bindings(ctx) == {}
    assert settings.set_key_bindings(ctx, {"red_x": " X ", "favourite": "G"}) == {"red_x": "X", "favourite": "G"}
    assert settings.get_key_bindings(ctx) == {"red_x": "X", "favourite": "G"}
    assert settings.set_key_bindings(ctx, {}) == {}


@pytest.mark.parametrize("bad", [[], {"red_x": ""}, {"": "X"}, {"red_x": "X", "favourite": "x"}, {"a": 3}])
def test_key_bindings_refuse_bad_maps(impl, ctx, bad):
    with pytest.raises(ServiceError) as e:
        settings.set_key_bindings(ctx, bad)  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


# --- What this computer's screens keep (CC-087) --------------------------------------------------

def test_screen_choices_are_kept_one_by_one(impl, ctx):
    assert settings.get_screen_choices(ctx) == {}
    settings.update_screen_choices(ctx, {"pyphoto.theme": "dark", "pyphoto.groupsOpen.album.4": "collapsed"})
    assert settings.update_screen_choices(ctx, {"pyphoto.textSize": "large"}) == {
        "pyphoto.theme": "dark", "pyphoto.groupsOpen.album.4": "collapsed", "pyphoto.textSize": "large"}
    settings.update_screen_choices(ctx, {"pyphoto.groupsOpen.album.4": None})
    assert settings.get_screen_choices(ctx) == {"pyphoto.theme": "dark", "pyphoto.textSize": "large"}


@pytest.mark.parametrize("bad", [[], {"theme": "dark"}, {"pyphoto.": "x"}, {"pyphoto.../x": "x"},
                                 {"pyphoto.theme": 3}, {"pyphoto.theme": "x" * 20_001}])
def test_screen_choices_are_checked(impl, ctx, bad):
    with pytest.raises(ServiceError) as e:
        settings.update_screen_choices(ctx, bad)  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT
    assert settings.get_screen_choices(ctx) == {}


def test_screen_choices_are_each_devices_own_on_a_server(impl, ctx):
    from core.contracts.context import RequestContext
    with pytest.raises(ServiceError) as e:
        settings.update_screen_choices(RequestContext.new("web"), {"pyphoto.theme": "dark"})
    assert e.value.code is ErrorCode.NOT_AVAILABLE


# --- Removing someone (CC-097) ------------------------------------------------------------------

def test_removing_someone_gives_their_photos_to_the_library_owner_and_undo_puts_them_back(impl, ctx):
    use = settings.get_person_use(ctx, 2)
    assert use["person_id"] == 2 and use["photos"] >= 0
    out = settings.remove_person(ctx, 2)
    assert out["person"]["name"] == "Anna" and out["photos_to"] == 1 and out["photos_moved"] == use["photos"]
    assert [p["name"] for p in settings.list_people(ctx)] == ["Me"]
    assert settings.get_person_use(ctx, 1)["photos"] >= use["photos"]
    back = settings.restore_person(ctx, 2)
    assert back["person_id"] == 2 and back["name"] == "Anna"
    assert settings.get_person_use(ctx, 2)["photos"] == use["photos"]


def test_removing_someone_can_give_their_photos_to_another_person(impl, ctx):
    ben = settings.add_person(ctx, "Ben")
    before = settings.get_person_use(ctx, 2)["photos"]
    assert settings.remove_person(ctx, 2, ben["person_id"])["photos_to"] == ben["person_id"]
    assert settings.get_person_use(ctx, ben["person_id"])["photos"] == before


def test_a_person_added_by_mistake_is_simply_removed(impl, ctx):
    extra = settings.add_person(ctx, "Anan")          # added in Set owner, then setting the owner failed
    assert settings.remove_person(ctx, extra["person_id"])["photos_moved"] == 0
    assert "Anan" not in [p["name"] for p in settings.list_people(ctx)]


def test_the_library_owner_is_never_removed(impl, ctx):
    with pytest.raises(ServiceError) as e:
        settings.remove_person(ctx, 1)
    assert e.value.code is ErrorCode.CONFLICT
    for bad, code in [((999, None), ErrorCode.NOT_FOUND), ((2, 2), ErrorCode.INVALID_INPUT),
                      ((2, 999), ErrorCode.NOT_FOUND)]:
        with pytest.raises(ServiceError) as e:
            settings.remove_person(ctx, *bad)
        assert e.value.code is code
    with pytest.raises(ServiceError) as e:
        settings.restore_person(ctx, 2)               # not removed
    assert e.value.code is ErrorCode.CONFLICT


def test_undo_refuses_when_the_name_is_taken_since(impl, ctx):
    settings.remove_person(ctx, 2)
    settings.add_person(ctx, "anna")
    with pytest.raises(ServiceError) as e:
        settings.restore_person(ctx, 2)
    assert e.value.code is ErrorCode.CONFLICT
