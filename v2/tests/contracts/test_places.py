"""Contract tests for L3 Map and locations. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.places import service as places
from core.settings import service as settings
from core.shared import runtime

# Sample library: photos 1-18 (Tuscany) and 19-32 (Venice) have camera GPS; 37 and 38 (scans)
# have neighbour suggestions near Conway, 39 an area-only suggestion; "NH house" is a saved place.
WORLD = {"south": -90.0, "west": -180.0, "north": 90.0, "east": 180.0}
ITALY = {"south": 36.0, "west": 6.0, "north": 47.5, "east": 19.0}
TUSCANY = {"south": 42.5, "west": 10.0, "north": 44.5, "east": 12.0}

GPX = """<?xml version="1.0"?>
<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>
<trkpt lat="36.7570" lon="-3.8740"><time>2019-08-01T10:00:00Z</time></trkpt>
<trkpt lat="36.7580" lon="-3.8750"><time>2019-08-01T10:05:00Z</time></trkpt>
<trkpt lat="36.7590" lon="-3.8760"><time>2019-08-01T10:10:00Z</time></trkpt>
</trkseg></trk></gpx>"""


def test_bubbles_split_as_the_map_zooms_in(impl, ctx):
    far = places.list_map_bubbles(ctx, WORLD, 1)["items"]
    near = places.list_map_bubbles(ctx, ITALY, 10)["items"]
    assert sum(b["count"] for b in far) >= 32
    assert len(near) > len([b for b in far if 36 <= b["latitude"] <= 47.5 and 6 <= b["longitude"] <= 19])
    for b in near:
        assert set(b["precision"]) == {"exact", "estimated", "area", "operator"}
        assert (b["photo_id"] is not None) == (b["count"] == 1)


def test_map_photos_and_summary_for_an_area(impl, ctx):
    photos = places.list_map_photos(ctx, TUSCANY)["items"]
    ids = {p["photo_id"] for p in photos}
    assert {1, 2, 3} <= ids and not ids & set(range(19, 33))
    s = places.get_map_summary(ctx, ITALY)
    assert {y["year"] for y in s["years"]} >= {2019, 2022}
    assert s["photos_in_view"] >= 32 and s["no_position_count"] >= 5
    assert places.list_map_photos(ctx, ITALY, year=2022)["items"][0]["photo_id"] in range(19, 33)


@pytest.mark.parametrize("bounds,zoom", [({"south": 50, "west": 0, "north": 40, "east": 10}, 5),
                                         ({"south": -95, "west": 0, "north": 40, "east": 10}, 5), (WORLD, 30)])
def test_bad_bounds_or_zoom(impl, ctx, bounds, zoom):
    with pytest.raises(ServiceError) as e:
        places.list_map_bubbles(ctx, bounds, zoom)
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_drop_a_group_on_one_spot(impl, ctx):
    r = places.set_photo_place(ctx, [43, 44, 999_999], {"how": "drag", "latitude": 36.76, "longitude": -3.87})
    assert r["changed"] == 2 and [(f["id"], f["code"]) for f in r["failed"]] == [(999_999, "NOT_FOUND")]
    again = places.set_photo_place(ctx, [43, 44], {"how": "drag", "latitude": 36.76, "longitude": -3.87})
    assert again == {"changed": 0, "failed": []}
    nerja = {"south": 36.5, "west": -4.0, "north": 37.0, "east": -3.5}
    assert {43, 44} <= {p["photo_id"] for p in places.list_map_photos(ctx, nerja)["items"]}


@pytest.mark.parametrize("place", [{}, {"how": "drag", "latitude": 95.0, "longitude": 0.0},
                                   {"how": "drag"}, {"how": "area"}, {"how": "teleport"}])
def test_bad_places_are_refused(impl, ctx, place):
    with pytest.raises(ServiceError) as e:
        places.set_photo_place(ctx, [43], place)  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_saved_places(impl, ctx):
    names = [p["name"] for p in places.list_saved_places(ctx)["items"]]
    assert "NH house" in names
    sp = places.create_saved_place(ctx, {"name": "Nerja house", "latitude": 36.75, "longitude": -3.88})
    assert sp["radius_m"] > 0 and sp["photo_count"] == 0
    with pytest.raises(ServiceError) as e:
        places.create_saved_place(ctx, {"name": "Nerja house", "latitude": 1.0, "longitude": 1.0})
    assert e.value.code is ErrorCode.CONFLICT
    assert places.set_photo_place(ctx, [45], {"how": "saved_place", "saved_place_id": sp["place_id"]})["changed"] == 1
    sp = places.update_saved_place(ctx, sp["place_id"], {"radius_m": 250.0})
    assert sp["radius_m"] == 250.0 and sp["photo_count"] == 1
    places.delete_saved_place(ctx, sp["place_id"])
    with pytest.raises(ServiceError) as e:
        places.update_saved_place(ctx, sp["place_id"], {"name": "x"})
    assert e.value.code is ErrorCode.NOT_FOUND


def test_location_review_most_reliable_first(impl, ctx):
    groups = places.list_location_groups(ctx)["items"]
    assert groups and groups[0]["reliability"] == "high"
    order = {"high": 0, "area_only": 1, "none": 2}
    assert [order[g["reliability"]] for g in groups] == sorted(order[g["reliability"]] for g in groups)
    items = places.list_location_suggestions(ctx, groups[0]["group_id"])["items"]
    assert len(items) == groups[0]["count"] and items[0]["reason"]
    area = places.list_location_groups(ctx, reliability="area_only")["items"]
    assert all(g["reliability"] == "area_only" for g in area)
    with pytest.raises(ServiceError) as e:
        places.list_location_suggestions(ctx, "no such group")
    assert e.value.code is ErrorCode.NOT_FOUND


def test_accept_move_and_reject(impl, ctx):
    group = places.list_location_groups(ctx, reliability="high")["items"][0]
    first, second = places.list_location_suggestions(ctx, group["group_id"])["items"][:2]
    r = places.approve_location_suggestions(ctx, [{"suggestion_id": first["suggestion_id"]},
                                                  {"suggestion_id": 999_999}])
    assert r["changed"] == 1 and [f["code"] for f in r["failed"]] == ["NOT_FOUND"]
    again = places.approve_location_suggestions(ctx, [{"suggestion_id": first["suggestion_id"]}])
    assert again["changed"] == 0 and [f["code"] for f in again["failed"]] == ["CONFLICT"]
    assert places.reject_location_suggestions(ctx, [second["suggestion_id"]])["changed"] == 1
    # a rejected suggestion is never offered again
    job = places.start_location_suggestions(ctx)
    runtime.jobs().wait(job)
    assert jobs.get_job(ctx, job)["state"] == "succeeded"
    left = [s["suggestion_id"] for g in places.list_location_groups(ctx)["items"]
            for s in places.list_location_suggestions(ctx, g["group_id"])["items"]]
    assert first["suggestion_id"] not in left and second["suggestion_id"] not in left


def test_suggestions_job_suggests_area_for_place_words(impl, ctx):
    job = places.start_location_suggestions(ctx, [33, 34])
    runtime.jobs().wait(job)
    status = jobs.get_job(ctx, job)
    assert status["state"] == "succeeded" and status["type"] == "place_photos"
    found = {s["photo"]["photo_id"]: s for g in places.list_location_groups(ctx, reliability="area_only")["items"]
             for s in places.list_location_suggestions(ctx, g["group_id"])["items"]}
    assert {33, 34} <= set(found) and found[33]["latitude"] is None and found[33]["precision"] == "area"


def test_gpx_track_from_text(impl, ctx):
    t = places.create_track(ctx, "Nerja walk", GPX)
    assert t["points"] == 3 and t["kind"] == "gpx" and t["first"].startswith("2019-08-01T10:00")
    pts = places.list_track_points(ctx, "2019-08-01T10:04:00Z", "2019-08-01T11:00:00Z")["items"]
    assert len(pts) == 2 and pts[0]["track_name"] == "Nerja walk"
    assert "Nerja walk" in [x["name"] for x in places.list_tracks(ctx)["items"]]
    for name, bad, code in (("Other", "<not gpx", ErrorCode.INVALID_INPUT), ("Nerja walk", GPX, ErrorCode.CONFLICT)):
        with pytest.raises(ServiceError) as e:
            places.create_track(ctx, name, bad)
        assert e.value.code is code


def test_find_places(impl, ctx):
    found = places.find_places(ctx, "sien")["items"]
    assert found[0]["name"] == "Siena" and found[0]["level"] == "city" and found[0]["photo_count"] >= 1
    with pytest.raises(ServiceError) as e:
        places.find_places(ctx, " ")
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_map_storage(impl, ctx):
    areas = {a["area_id"]: a for a in places.list_map_areas(ctx)["items"]}
    world = areas["world"]
    assert world["status"] == ("built_in" if places.get_map_data(ctx)["world_map"] else "missing")   # CC-087
    with pytest.raises(ServiceError) as e:
        places.delete_map_area(ctx, world["area_id"])
    assert e.value.code is ErrorCode.CONFLICT
    job = places.start_map_area_download(ctx, "Andalusia", {"south": 36.0, "west": -7.5, "north": 38.8, "east": -1.6})
    runtime.jobs().wait(job)
    assert jobs.get_job(ctx, job)["state"] == "succeeded"
    added = next(a for a in places.list_map_areas(ctx)["items"] if a["name"] == "Andalusia")
    assert added["status"] == "downloaded" and added["size_bytes"] > 0
    places.delete_map_area(ctx, added["area_id"])
    assert "Andalusia" not in [a["name"] for a in places.list_map_areas(ctx)["items"]]


def test_everything_is_hidden_when_the_feature_is_off(impl, ctx):
    settings.set_feature(ctx, "map_places", False)
    for call in (lambda: places.list_map_bubbles(ctx, WORLD, 3), lambda: places.list_saved_places(ctx),
                 lambda: places.list_map_areas(ctx), lambda: places.get_map_data(ctx),
                 lambda: places.start_location_suggestions(ctx),
                 lambda: places.set_photo_place(ctx, [1], {"how": "drag", "latitude": 1.0, "longitude": 1.0})):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_AVAILABLE


def test_record_import_places_leaves_placed_photos(impl, ctx):
    # the sample imports' photos are placed already, so nothing is counted again
    session = "2019-06-20T09:15:00-card"
    assert places.run_record_import_places(ctx, session) == {"changed": 0, "failed": []}
    settings.set_feature(ctx, "map_places", False)
    assert places.run_record_import_places(ctx, session)["changed"] == 0       # switched off: does nothing
