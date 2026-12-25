"""L3 rules for the map, place names, map storage and the map files the web layer serves."""
from __future__ import annotations

import json
import shutil

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.places import _files, _names, mapfiles
from core.places import service as places
from core.settings import service as settings
from core.shared import runtime
from tests.modules.places.conftest import FIXTURES

WORLD = {"south": -90.0, "west": -180.0, "north": 90.0, "east": 180.0}


def test_bubbles_years_and_area_only_drawn_at_the_town(lib, ctx):
    a, b = lib.photo("A.jpg", "2019-06-14T10:00:00"), lib.photo("B.jpg", "2021-06-14T10:00:00")
    lib.camera_gps(a, 43.30, 11.30)
    lib.camera_gps(b, 43.31, 11.31)
    c = lib.photo("C.jpg", "2019-07-01")
    places.set_photo_place(ctx, [c], {"how": "area", "country": "Spain", "region": "Andalusia", "city": "Nerja"})
    lib.photo("D.jpg")                                        # no position
    far = places.list_map_bubbles(ctx, WORLD, 2)["items"]
    assert sorted(x["count"] for x in far) == [1, 2]
    nerja = next(x for x in far if x["count"] == 1)
    assert nerja["photo_id"] == c and nerja["precision"]["area"] == 1
    assert nerja["latitude"] == pytest.approx(36.75278)
    near = places.list_map_bubbles(ctx, {"south": 43, "west": 11, "north": 44, "east": 12}, 14)["items"]
    assert [x["count"] for x in near] == [1, 1]
    assert [x["photo_id"] for x in places.list_map_bubbles(ctx, WORLD, 2, year=2021)["items"]] == [b]
    assert [p["photo_id"] for p in places.list_map_photos(ctx, WORLD)["items"]] == [a, c, b]
    s = places.get_map_summary(ctx, WORLD)
    assert s == {"years": [{"year": 2019, "count": 2}, {"year": 2021, "count": 1}], "photos_in_view": 3,
                 "no_position_count": 1}


def test_bounds_across_the_date_line_and_paging(lib, ctx):
    fiji, hawaii = lib.photo("F.jpg"), lib.photo("H.jpg")
    lib.camera_gps(fiji, -17.7, 178.0)
    lib.camera_gps(hawaii, 21.3, -157.8)
    across = {"south": -30.0, "west": 170.0, "north": 30.0, "east": -150.0}
    assert {p["photo_id"] for p in places.list_map_photos(ctx, across)["items"]} == {fiji, hawaii}
    first = places.list_map_photos(ctx, across, page_size=1)
    second = places.list_map_photos(ctx, across, cursor=first["next_cursor"], page_size=1)
    assert first["items"][0]["photo_id"] != second["items"][0]["photo_id"] and second["next_cursor"] == ""


def test_reverse_lookup_and_middles(lib):
    assert _names.reverse(43.32, 11.33) == ("Italy", "Tuscany", "Siena")
    assert _names.reverse(36.0, -5.5)[2] is None              # the sea far from towns: no town
    lat, lon = _names.middle("Italy", "Tuscany", None)
    assert 43 < lat < 44 and 11 < lon < 12
    assert _names.middle("Narnia", None, None) is None


def test_find_places_photos_first_then_biggest(lib, ctx):
    pid = lib.photo("A.jpg")
    places.set_photo_place(ctx, [pid], {"how": "drag", "latitude": 34.80, "longitude": -87.68})   # Florence, Alabama
    found = places.find_places(ctx, "flor")["items"]
    assert (found[0]["city"], found[0]["region"], found[0]["photo_count"]) == ("Florence", "Alabama", 1)
    assert (found[1]["city"], found[1]["country"]) == ("Florence", "Italy")                        # the biggest next
    assert places.find_places(ctx, "tusc")["items"][0]["level"] == "region"


def test_find_places_without_geonames_uses_the_photos(lib, ctx):
    shutil.rmtree(_files.geonames_folder())
    pid = lib.photo("A.jpg")
    places.set_photo_place(ctx, [pid], {"how": "area", "country": "Spain", "city": "Nerja"})
    found = places.find_places(ctx, "nerj")["items"]
    assert [(p["name"], p["photo_count"]) for p in found] == [("Nerja", 1)]


def test_map_storage_adopts_downloads_and_removes(lib, ctx):
    areas = _files.areas_folder()
    areas.mkdir(parents=True)
    shutil.copyfile(FIXTURES / "maps" / "nerja.pmtiles", areas / "nerja-spain.pmtiles")
    (areas / "nerja-spain.json").write_text(json.dumps({"name": "Nerja, Spain", "automatic": True, "bounds": {
        "south": 36.68, "west": -4.05, "north": 36.88, "east": -3.68}}))
    listed = places.list_map_areas(ctx)["items"]
    assert [a["name"] for a in listed] == ["World (built in)", "Nerja, Spain"]
    nerja = listed[1]
    assert nerja["status"] == "downloaded" and nerja["automatic"] and nerja["size_bytes"] > 100_000
    assert mapfiles.served_file(f"area/{nerja['area_id']}.pmtiles") == areas / "nerja-spain.pmtiles"
    with pytest.raises(ServiceError) as e:
        places.start_map_area_download(ctx, "nerja spain", {"south": 1, "west": 1, "north": 2, "east": 2})
    assert e.value.code is ErrorCode.CONFLICT
    places.delete_map_area(ctx, nerja["area_id"])
    assert not (areas / "nerja-spain.pmtiles").exists() and len(places.list_map_areas(ctx)["items"]) == 1


def test_download_from_the_map_source(lib, ctx):
    try:
        _files.pmtiles_command()
    except ServiceError:
        pytest.skip("the pmtiles command is not installed")
    _files.maps_folder().mkdir(parents=True, exist_ok=True)
    (_files.maps_folder() / "source.txt").write_text(str(FIXTURES / "maps" / "nerja.pmtiles"))
    job = places.start_map_area_download(ctx, "Nerja", {"south": 36.7, "west": -3.95, "north": 36.8, "east": -3.8})
    runtime.jobs().wait(job)
    assert runtime.jobs().get_job(ctx, job)["state"] == "succeeded"
    area = places.list_map_areas(ctx)["items"][1]
    assert area["status"] == "downloaded" and _files.area_file("Nerja").stat().st_size == area["size_bytes"]
    assert json.loads(_files.area_file("Nerja").with_suffix(".json").read_text())["max_zoom"] == 15


def test_a_failed_download_leaves_nothing(lib, ctx, tmp_path):
    _files.maps_folder().mkdir(parents=True, exist_ok=True)
    (_files.maps_folder() / "source.txt").write_text(str(tmp_path / "missing.pmtiles"))
    job = places.start_map_area_download(ctx, "Nowhere", {"south": 1, "west": 1, "north": 2, "east": 2})
    runtime.jobs().wait(job)
    status = runtime.jobs().get_job(ctx, job)
    assert status["state"] == "failed" and status["errors"][0]["code"] == "EXTERNAL_FAILED"
    assert places.list_map_areas(ctx)["items"][1]["status"] == "failed"
    assert not list(_files.areas_folder().glob("*.part"))


def test_tests_never_download_real_map_data(lib, monkeypatch):
    monkeypatch.delenv(_files.SOURCE_ENV, raising=False)
    with pytest.raises(ServiceError) as e:
        _files.map_source()
    assert e.value.code is ErrorCode.EXTERNAL_FAILED


def test_served_files_stay_in_the_maps_folder(lib, ctx):
    _files.maps_folder().mkdir(parents=True, exist_ok=True)
    (_files.maps_folder() / "world.pmtiles").write_bytes(b"x")
    (_files.settings_folder() / "secret.pmtiles").write_bytes(b"x")
    assert mapfiles.served_file("world.pmtiles") is not None
    assert mapfiles.served_file("../secret.pmtiles") is None
    assert mapfiles.served_file("geonames/cities1000.txt") is None
    assert mapfiles.served_file("area/99.pmtiles") is None
    settings.set_feature(ctx, "map_places", False)
    assert mapfiles.served_file("world.pmtiles") is None


def test_a_dateline_download_is_refused(lib, ctx):
    with pytest.raises(ServiceError) as e:
        places.start_map_area_download(ctx, "Fiji", {"south": -20, "west": 177, "north": -15, "east": -178})
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_world_map_first_open_download_through_the_contract(lib, ctx, monkeypatch, tmp_path):
    """CC-098/099: asked first (the offer has the size), then the job cuts zoom 0-8 from the build by range
    requests, checks and keeps it; then one more level; no network."""
    from core.places import _world
    from tests.modules.places.test_world_map_download import URL, make_source
    src, _ = make_source(tmp_path / "src.pmtiles", top=9)
    raw = src.read_bytes()
    _files.maps_folder().mkdir(parents=True, exist_ok=True)
    for f in _files.maps_folder().glob("world*"):
        f.unlink()
    monkeypatch.setenv(_world.SOURCE_ENV, URL)
    monkeypatch.setattr(_world, "http", lambda url, offset=None, length=None: raw[offset:offset + length])
    assert places.get_world_map_offer(ctx)["state"] == "not_downloaded"
    job = places.start_world_map_download(ctx)
    runtime.jobs().wait(job)
    assert runtime.jobs().get_job(ctx, job)["state"] == "succeeded"
    assert places.get_world_map_offer(ctx)["state"] == "on_computer" and places.get_map_data(ctx)["world_map"]
    with pytest.raises(ServiceError) as e:
        places.start_world_map_download(ctx)
    assert e.value.code == ErrorCode.CONFLICT
    offer = places.get_world_map_offer(ctx)
    assert offer["max_zoom"] == 8 and offer["more"]["zoom"] == 9
    job = places.start_world_map_download(ctx, more=True)
    runtime.jobs().wait(job)
    assert runtime.jobs().get_job(ctx, job)["state"] == "succeeded"
    assert places.get_world_map_offer(ctx)["max_zoom"] == 9
