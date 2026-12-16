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


def test_switching_a_feature_off_reaches_every_module(impl, ctx):
    out = settings.set_feature(ctx, "map_places", False)
    assert {f["feature"]: f["on"] for f in out}["map_places"] is False
    with pytest.raises(ServiceError) as e:
        features.require_feature(runtime.db(), "map_places")
    assert e.value.code is ErrorCode.NOT_AVAILABLE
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
