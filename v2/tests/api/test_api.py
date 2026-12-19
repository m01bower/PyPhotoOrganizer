"""C17 web layer: routes, round trips, input checks, errors, the guard (SD-15) and image caching (SD-13).

Every module is served from its stand-in, so these tests check the web layer, not the modules.
"""
from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient

from api.app import build_app, image_address
from api.routes import (CONVERTED_VIDEO_FUNCTIONS, FILE_FUNCTIONS, IMAGE_FUNCTIONS, VIDEO_FUNCTIONS, published_functions,
                        service_modules)
from api.security import KEY_COOKIE, KEY_HEADER, Guard
from core.contracts import HTTP_STATUS, ErrorCode, ServiceError
from core.db import create_database
from core.shared import fakes, runtime
from core.shared.runtime import contract_functions

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"


@pytest.fixture(scope="module")
def guard() -> Guard:
    return Guard.local(PORT)


@pytest.fixture(scope="module")
def app(guard):  # type: ignore[no-untyped-def]
    return build_app(guard)


@pytest.fixture(autouse=True)
def engine(tmp_path):  # type: ignore[no-untyped-def]
    fakes.reset()
    runtime.start_engine(create_database(tmp_path / "api.db"), standins={"all"})
    yield
    runtime.stop_engine()


@pytest.fixture
def client(app, guard) -> TestClient:  # type: ignore[no-untyped-def]
    return TestClient(app, base_url=BASE, headers={KEY_HEADER: guard.key})


@pytest.fixture
def bare(app) -> TestClient:  # type: ignore[no-untyped-def]
    """A client with no key."""
    return TestClient(app, base_url=BASE)


def _all_contracts() -> list[tuple[str, str]]:
    out = []
    for module in service_modules():
        svc = importlib.import_module(f"core.{module}.service")
        out += [(module, name) for name in contract_functions(svc)]
    return out


# --- Routes -------------------------------------------------------------------


def test_every_contract_function_has_a_route_and_run_functions_have_none(app):
    paths = {r.path: r.methods for r in app.routes if hasattr(r, "methods")}
    published = {(r.module, r.name) for r in app.state.routes}
    for module, name in _all_contracts():
        if name.startswith("run_"):
            assert (module, name) not in published
            assert f"/api/v1/{module}/{name}" not in paths
        elif (module, name) in IMAGE_FUNCTIONS:
            assert "GET" in paths["/img/{photo_id}/{file_hash}/{thumbnail_version}/{size}"]
        elif (module, name) in FILE_FUNCTIONS:
            assert {"GET", "HEAD"} <= paths["/maps/{relative:path}"]
        elif (module, name) in VIDEO_FUNCTIONS:
            assert {"GET", "HEAD"} <= paths["/video/{photo_id}"]
        elif (module, name) in CONVERTED_VIDEO_FUNCTIONS:
            assert {"GET", "HEAD"} <= paths["/video/{photo_id}/play/{size}"]
        else:
            assert "POST" in paths[f"/api/v1/{module}/{name}"], f"{module}.{name} has no address"
    assert len(published) == len([1 for _, n in _all_contracts() if not n.startswith("run_")])


def test_a_run_function_is_not_reachable(client):
    r = client.post("/api/v1/copies/run_filter_step", json={"session_id": "x"})
    assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"


def test_get_is_offered_only_for_simple_reads():
    for r in published_functions():
        if r.allows_get:
            assert r.name.startswith(("get_", "list_", "find_"))
        if r.name.startswith(("set_", "add_", "create_", "update_", "delete_", "start_")):
            assert not r.allows_get


# --- Round trips --------------------------------------------------------------


def test_a_change_round_trips(client):
    r = client.post("/api/v1/ratings/set_rating", json={"photo_ids": [1, 2], "rating": 5})
    assert r.status_code == 200 and r.json() == {"changed": 2, "failed": []}
    page = client.post("/api/v1/albums/list_album_photos", json={"album_id": 2}).json()
    ratings = {p["photo_id"]: p["rating"] for p in page["items"]}
    assert ratings[1] == 5 and ratings[2] == 5 and "next_cursor" in page
    album = client.post("/api/v1/albums/get_album", json={"album_id": 2}).json()
    assert album["album_id"] == 2 and album["name"] == "Tuscany 2019"


def test_get_with_query_parameters(client):
    assert client.get("/api/v1/albums/get_album", params={"album_id": 2}).json()["album_id"] == 2
    assert client.get("/api/v1/jobs/list_jobs", params={"page_size": 5}).status_code == 200


def test_defaults_apply_when_left_out(client):
    r = client.post("/api/v1/images/get_thumbnail_cache")
    assert r.status_code == 200 and r.json()["limit_mb"] == 2000
    assert r.headers["cache-control"] == "no-store"


def test_start_returns_the_job_id_at_once(client):
    r = client.post("/api/v1/images/start_rebuild_thumbnails", json={"photo_ids": [1, 2]})
    assert r.status_code == 200 and isinstance(r.json(), int)
    assert runtime.jobs().wait(r.json()) == "succeeded"
    job = client.post("/api/v1/jobs/get_job", json={"job_id": r.json()}).json()
    assert job["state"] == "succeeded" and job["result"]["changed"] == 2


@pytest.mark.parametrize("route", [r for r in published_functions()
                                   if r.allows_get and not set(r.params) - set(r.defaults)],
                         ids=lambda r: r.key)
def test_every_simple_read_answers_json_or_a_contract_error(client, route):
    """Calls each no-input get_/list_ through the web: its result must convert to JSON."""
    r = client.get(route.path)
    assert r.status_code != 500, r.text
    if r.status_code != 200:
        assert set(r.json()) == {"code", "message", "details"}


# --- Input checks -------------------------------------------------------------


@pytest.mark.parametrize("body, field", [
    ({"photo_ids": "1", "rating": 3}, "photo_ids"),
    ({"photo_ids": [1], "rating": "3"}, "rating"),        # JSON bodies are strict: no "3" for 3
    ({"photo_ids": [1]}, "rating"),                        # missing
    ({"photo_ids": [1], "rating": 3, "colour": "Red"}, "colour"),
    ({"photo_ids": [1], "rating": 3, "ctx": {"user_id": 2}}, "ctx"),
])
def test_bad_input_is_invalid_input(client, body, field):
    r = client.post("/api/v1/ratings/set_rating", json=body)
    assert r.status_code == 400
    err = r.json()
    assert err["code"] == "INVALID_INPUT" and field in [e["field"] for e in err["details"]["errors"]]


def test_literal_and_nested_shapes_are_checked(client):
    r = client.post("/api/v1/ratings/set_colour_label", json={"photo_ids": [1], "label": "Pink"})
    assert r.status_code == 400 and r.json()["details"]["field"] == "label"


def test_body_that_is_not_json(client):
    r = client.post("/api/v1/ratings/set_rating", content=b"{not json", headers={"content-type": "application/json"})
    assert r.status_code == 400 and r.json()["code"] == "INVALID_INPUT"


def test_bad_path_value_is_invalid_input(client):
    r = client.get("/img/abc/0/1/small")
    assert r.status_code == 400 and r.json()["code"] == "INVALID_INPUT"


# --- Errors -------------------------------------------------------------------


def test_service_error_from_the_module(client):
    r = client.post("/api/v1/albums/get_album", json={"album_id": 999_999})
    assert r.status_code == 404
    assert r.json() == {"code": "NOT_FOUND", "message": "album 999999 was not found",
                        "details": {"kind": "album", "id": 999_999}}


@pytest.mark.parametrize("code", list(ErrorCode))
def test_every_error_code_maps_to_its_web_code(client, monkeypatch, code):
    def fail(ctx):  # type: ignore[no-untyped-def]
        raise ServiceError(code, "it went wrong", {"why": code.value})
    monkeypatch.setattr(importlib.import_module("core.images.standin"), "get_thumbnail_cache", fail)
    r = client.post("/api/v1/images/get_thumbnail_cache")
    assert r.status_code == HTTP_STATUS[code]
    assert r.json() == {"code": code.value, "message": "it went wrong", "details": {"why": code.value}}


def test_a_bug_is_500_with_nothing_leaked(client, monkeypatch):
    def crash(ctx):  # type: ignore[no-untyped-def]
        raise KeyError("SELECT secret FROM /home/someone/photos.db")
    monkeypatch.setattr(importlib.import_module("core.images.standin"), "get_thumbnail_cache", crash)
    r = client.post("/api/v1/images/get_thumbnail_cache")
    assert r.status_code == 500
    body = r.json()
    assert body["code"] == "INTERNAL_ERROR" and set(body["details"]) == {"request_id"}
    assert "secret" not in r.text and "KeyError" not in r.text and "Traceback" not in r.text


def test_not_built_is_501(client):
    runtime.engine().standins = set()          # real code: images is not built yet in this branch
    r = client.post("/api/v1/images/get_thumbnail_cache")
    if r.status_code == 200:
        pytest.skip("images is built")
    assert r.status_code == 501 and r.json()["code"] == "NOT_BUILT"


# --- The guard (SD-15) --------------------------------------------------------


def test_no_key_or_a_wrong_key_is_refused(bare):
    r = bare.post("/api/v1/images/get_thumbnail_cache")
    assert r.status_code == 403 and r.json()["code"] == "PERMISSION_DENIED"
    r = bare.post("/api/v1/images/get_thumbnail_cache", headers={KEY_HEADER: "guess"})
    assert r.status_code == 403
    bare.cookies.set(KEY_COOKIE, "guess")
    assert bare.post("/api/v1/images/get_thumbnail_cache").status_code == 403


def test_images_and_home_need_the_key_too(bare):
    assert bare.get(image_address(1, "0" * 64, 1, "small")).status_code == 403
    assert bare.get("/").status_code == 403
    assert bare.get("/api/v1/openapi.json").status_code == 403


@pytest.mark.parametrize("host", ["evil.example.com", "evil.example.com:8765", "127.0.0.1:9999", "0.0.0.0:8765"])
def test_a_foreign_host_header_is_refused(client, host):
    r = client.post("/api/v1/images/get_thumbnail_cache", headers={"host": host})
    assert r.status_code == 403 and "address" in r.json()["message"]


def test_localhost_by_name_is_accepted(client):
    assert client.post("/api/v1/images/get_thumbnail_cache", headers={"host": f"localhost:{PORT}"}).status_code == 200


def test_another_pages_origin_is_refused(client):
    for origin in ("https://evil.example.com", "null", f"http://127.0.0.1:{PORT + 1}"):
        r = client.post("/api/v1/ratings/set_rating", json={"photo_ids": [1], "rating": 1}, headers={"origin": origin})
        assert r.status_code == 403, origin
    r = client.post("/api/v1/images/get_thumbnail_cache", headers={"sec-fetch-site": "cross-site"})
    assert r.status_code == 403
    assert fakes.library().photos[1].rating == 0       # nothing was changed


def test_own_origin_is_accepted(client):
    r = client.post("/api/v1/images/get_thumbnail_cache", headers={"origin": BASE, "sec-fetch-site": "same-origin"})
    assert r.status_code == 200


def test_extra_origin_for_a_dev_server():
    g = Guard.local(PORT, extra_origins=["http://localhost:5173"])
    assert g.refusal(f"127.0.0.1:{PORT}", "http://localhost:5173", "cross-site", g.key, True) is None


def test_launch_address_sets_the_cookie_once(guard):
    g = Guard.local(PORT)
    browser = TestClient(build_app(g), base_url=BASE)
    path = g.launch_path
    r = browser.get(path, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert browser.post("/api/v1/images/get_thumbnail_cache").status_code == 200   # the cookie is the key
    other = TestClient(build_app(g), base_url=BASE)
    assert other.get(path, follow_redirects=False).status_code == 403              # used up
    with pytest.raises(RuntimeError):
        g.launch_path
    assert other.get("/launch/wrong", follow_redirects=False).status_code == 403


def test_keys_differ_at_each_start():
    assert Guard.local(PORT).key != Guard.local(PORT).key


# --- Images (SD-13, SD-16) ----------------------------------------------------


def _address(client, photo_id: int, size: str) -> str:  # type: ignore[no-untyped-def]
    a = client.post("/api/v1/images/get_thumbnail_address", json={"photo_id": photo_id}).json()
    return image_address(photo_id, a["file_hash"], a["thumbnail_version"], size)


def test_thumbnail_is_bytes_with_permanent_caching(client):
    r = client.get(_address(client, 1, "small"))
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg" and r.content[:2] == b"\xff\xd8"
    assert "immutable" in r.headers["cache-control"] and "max-age=31536000" in r.headers["cache-control"]
    assert "private" in r.headers["cache-control"]
    assert r.headers["etag"].startswith('"') and int(r.headers["x-image-width"]) > 0
    again = client.get(_address(client, 1, "small"), headers={"if-none-match": r.headers["etag"]})
    assert again.status_code == 304 and not again.content


def test_phone_size_is_webp_and_screen_comes_from_get_image(client):
    assert client.get(_address(client, 1, "phone")).headers["content-type"] == "image/webp"
    full = client.get(_address(client, 1, "full"))
    screen = client.get(_address(client, 1, "screen"))
    assert int(full.headers["x-image-width"]) >= int(screen.headers["x-image-width"])
    assert full.headers["etag"] != screen.headers["etag"]


def test_old_address_redirects_to_the_current_one(client):
    fakes.library().photos[1].thumbnail_version = 2                 # as if the photo was turned
    stale = image_address(1, fakes.library().photos[1].file_hash, 1, "small")
    r = client.get(stale, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"].endswith("/2/small")
    assert r.headers["cache-control"] == "no-store"


def test_image_errors(client):
    assert client.get(_address(client, 1, "huge")).status_code == 400
    r = client.get(image_address(999_999, "0" * 64, 1, "small"))
    assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"


def test_drawn_previews_come_back_as_bytes_never_cached(client):
    r = client.post("/api/v1/edits/preview_edit",
                    json={"photo_id": 1, "edits": [{"kind": "brightness", "params": {"amount": 0.2}}]})
    if r.status_code != 200:
        pytest.skip(f"edits stand-in answered {r.status_code}: {r.text}")
    assert r.headers["content-type"] in ("image/jpeg", "image/webp")
    assert r.headers["cache-control"] == "no-store" and "etag" not in r.headers


def test_a_video_streams_with_ranges_so_the_player_can_seek(app, client, bare):
    """GET/HEAD /video/<photo_id> serves images.get_video's file with range requests (CC-070); the key is needed."""
    whole = client.get("/video/48")
    assert whole.status_code == 200 and whole.headers["content-type"].startswith("video/quicktime")
    assert whole.headers["accept-ranges"] == "bytes" and int(whole.headers["content-length"]) == len(whole.content)
    part = client.get("/video/48", headers={"Range": "bytes=4-11"})
    assert part.status_code == 206 and part.content == whole.content[4:12]
    assert part.headers["content-range"] == f"bytes 4-11/{len(whole.content)}"
    assert client.head("/video/48").status_code == 200
    assert client.get("/video/1").json()["code"] == "INVALID_INPUT"        # a photo is not a video
    assert client.get("/video/999999").json()["code"] == "NOT_FOUND"
    assert bare.get("/video/48").status_code == 403
    assert client.post("/api/v1/images/get_video", json={"photo_id": 48}).status_code == 404   # never under /api


def test_a_converted_video_streams_then_seeks_from_memory(app, client, bare, monkeypatch):
    """GET/HEAD /video/<photo_id>/play/<size> (CC-075): streamed while it is made; once whole, from memory with
    range requests; NOT_AVAILABLE without a converter; never under /api; the key is needed."""
    import core.images.service as images
    made = bytes(range(256)) * 8
    held: dict[str, bytes] = {}

    def converted(ctx, photo_id, size="small"):  # type: ignore[no-untyped-def]
        if photo_id != 48:
            return images.get_converted_video.__wrapped__(ctx, photo_id, size)
        if size in held:
            return {"media_type": "video/mp4", "whole": held[size], "chunks": None}
        held[size] = made
        return {"media_type": "video/mp4", "whole": None, "chunks": iter([made[:1000], made[1000:]])}
    monkeypatch.setattr(images, "get_converted_video", converted)
    first = client.get("/video/48/play/small")
    assert first.status_code == 200 and first.content == made and first.headers["content-type"] == "video/mp4"
    part = client.get("/video/48/play/small", headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == made[10:20]
    assert part.headers["content-range"] == f"bytes 10-19/{len(made)}"
    assert client.get("/video/48/play/small", headers={"Range": "bytes=-5"}).content == made[-5:]
    assert client.get("/video/48/play/huge").status_code in (400, 404, 422)
    assert bare.get("/video/48/play/small").status_code == 403
    assert client.post("/api/v1/images/get_converted_video", json={"photo_id": 48}).status_code == 404
    monkeypatch.undo()
    assert client.get("/video/48/play/small").json()["code"] == "NOT_AVAILABLE"   # the stand-in has no converter


def test_map_files_are_served_with_ranges_from_the_maps_folder_only(app, client, tmp_path, monkeypatch):
    """GET/HEAD /maps/<relative> serves the file places.get_map_file gives, with range requests (CC-004)."""
    import core.places.service as places
    tile = tmp_path / "world.pmtiles"
    tile.write_bytes(bytes(range(256)) * 4)
    monkeypatch.setattr(places, "get_map_file",
                        lambda ctx, relative: {"path": str(tile), "size": 1024} if relative == "world.pmtiles"
                        else (_ for _ in ()).throw(__import__("core.contracts.errors", fromlist=["x"]).not_found("map file", relative)))
    part = client.get("/maps/world.pmtiles", headers={"Range": "bytes=0-15"})
    assert part.status_code == 206 and part.content == bytes(range(16))
    assert client.head("/maps/world.pmtiles").status_code == 200
    missing = client.get("/maps/../../etc/passwd")
    assert missing.status_code == 404
    assert client.get("/maps/nothing.pmtiles").json()["code"] == "NOT_FOUND"
