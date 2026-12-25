"""CC-098/CC-099: the world map is cut from a Protomaps build by range requests, to zoom 8 first, then one level more
at a time up to 10. No network: the HTTP layer is faked over a small PMTiles file made here."""
from __future__ import annotations

import gzip
import json
import urllib.error

import pytest

from core.contracts.errors import ServiceError
from core.places import _files, _world
from core.places import _pmtiles as pm
from core.shared.jobs import JobStopped

URL = "https://build.protomaps.com/20261224.pmtiles"
TOP = 10


def make_source(path, top=TOP, leaves=True):
    """A gzip-tiled archive with every tile to zoom 3 and a few deeper ones; oceans share one tile (dedup)."""
    ocean = gzip.compress(b"ocean", mtime=0)
    tiles: list[tuple[int, bytes]] = []
    for z in range(top + 1):
        n = 1 << z
        xs = range(n) if z <= 3 else range(0, n, max(1, n // 4))
        for x in xs:
            for y in (range(n) if z <= 3 else range(0, n, max(1, n // 4))):
                body = ocean if (x + y) % 3 == 0 else gzip.compress(f"{z}/{x}/{y}".encode() * 20, mtime=0)
                tiles.append((pm.zxy_to_id(z, x, y), body))
    tiles.sort()
    data, entries, where = bytearray(), [], {}
    for tid, body in tiles:
        if body not in where:
            where[body] = len(data)
            data += body
        entries.append(pm.Entry(tid, where[body], len(body), 1))
    like = pm.Header(tile_compression=pm.GZIP, tile_type=1, center_zoom=3)
    if leaves:                                            # force leaf directories, as the real build has
        old = pm.ROOT_MAX
        pm.ROOT_MAX = 40
        try:
            pm.write(str(path), like, {"name": "fake", "attribution": "OSM"}, entries, [bytes(data)], len(data), 0, top)
        finally:
            pm.ROOT_MAX = old
    else:
        pm.write(str(path), like, {"name": "fake"}, entries, [bytes(data)], len(data), 0, top)
    return path, {pm.id_to_zxy(t): b for t, b in tiles}


class Job:
    def __init__(self, params=None, stop_after=None):
        self.params = params or {}
        self.seen: list[int] = []
        self.stop_after = stop_after

    def progress(self, done, total=None, message=None):
        self.seen.append(done)

    def stop_if_asked(self):
        if self.stop_after is not None and len(self.seen) > self.stop_after:
            raise JobStopped()


@pytest.fixture
def world(tmp_path, monkeypatch):
    src, tiles = make_source(tmp_path / "source.pmtiles")
    raw = src.read_bytes()
    calls: list[tuple] = []

    def fake(url, offset=None, length=None):
        calls.append((url, offset, length))
        if url == _world.BUILDS_URL:
            return json.dumps([{"key": "20261223.pmtiles"}, {"key": "20261224.pmtiles"}]).encode()
        assert url == URL
        return raw[offset:offset + length]
    monkeypatch.setattr(_files, "maps_folder", lambda: tmp_path / "maps")
    monkeypatch.setattr(_world, "http", fake)
    monkeypatch.setattr(_world, "sleep", lambda s: None)
    monkeypatch.setattr(_world, "_job", lambda: None)
    monkeypatch.delenv(_world.SOURCE_ENV, raising=False)
    monkeypatch.setattr(pm.Plan.batches, "__defaults__", (0, 64))       # many small range requests
    return tmp_path / "maps", tiles, calls


def read_all(path):
    a = pm.Archive.open(pm.file_fetch(str(path)))
    return a, {pm.id_to_zxy(t): a.tile(e) for e in a.entries() for t in range(e.tile_id, e.tile_id + e.run_length)}


def test_tile_ids_follow_the_spec():
    assert [pm.id_to_zxy(i) for i in range(5)] == [(0, 0, 0), (1, 0, 0), (1, 0, 1), (1, 1, 1), (1, 1, 0)]
    for z in range(8):
        for x in range(0, 1 << z, 3):
            for y in range(0, 1 << z, 5):
                assert pm.id_to_zxy(pm.zxy_to_id(z, x, y)) == (z, x, y)


def test_asks_with_the_size_then_cuts_the_world_to_zoom_8(world):
    folder, tiles, calls = world
    o = _world.offer()
    assert o["state"] == "not_downloaded" and o["size_bytes"] == _world.BASE_BYTES and o["more"] is None
    result = _world.download(Job())
    assert result["max_zoom"] == 8 and result["build"] == URL
    a, got = read_all(folder / "world.pmtiles")
    assert a.header.max_zoom == 8 and a.header.tile_compression == pm.GZIP and a.metadata["name"] == "fake"
    assert got == {k: v for k, v in tiles.items() if k[0] <= 8}           # every tile to 8, none deeper
    assert {c[0] for c in calls} == {_world.BUILDS_URL, URL}               # only range requests on the build
    assert all(c[1] is not None for c in calls if c[0] == URL)
    pm.check(str(folder / "world.pmtiles"))
    o = _world.offer()
    assert o["state"] == "on_computer" and o["max_zoom"] == 8 and o["build"] == URL
    assert o["more"]["zoom"] == 9 and o["more"]["state"] == "available"
    data_9 = sum(len(b) for b in {tiles[k] for k in tiles if k[0] == 9})
    assert o["more"]["size_bytes"] == data_9                                 # measured from the directories
    assert not list(folder.glob("*.part")) and not list(folder.glob("*.progress.json"))


def test_more_adds_one_level_at_a_time_up_to_10(world):
    folder, tiles, _ = world
    _world.download(Job())
    _world.download(Job({"to_zoom": 9}))
    assert _world.offer()["max_zoom"] == 9 and _world.offer()["more"]["zoom"] == 10
    _world.download(Job({"to_zoom": 10}))
    a, got = read_all(folder / "world.pmtiles")
    assert a.header.max_zoom == 10 and got == {k: v for k, v in tiles.items() if k[0] <= 10}
    o = _world.offer()
    assert o["max_zoom"] == 10 and o["more"] is None
    assert [lv["max_zoom"] for lv in json.loads((folder / "world.pmtiles.json").read_text())["levels"]] == [8, 9, 10]
    assert not (folder / "world-z9-9.pmtiles").exists()


def test_a_stopped_download_goes_on_from_where_it_stopped(world):
    folder, tiles, calls = world
    with pytest.raises(JobStopped):
        _world.download(Job(stop_after=3))
    rec = json.loads((folder / "world.pmtiles.progress.json").read_text())
    assert rec["build"] == URL and rec["pieces"] > 0
    o = _world.offer()
    assert o["state"] == "stopped" and o["downloaded_bytes"] == rec["bytes"] > 0
    before = len(calls)
    _world.download(Job())
    assert not any(c[0] == _world.BUILDS_URL for c in calls[before:])     # the same build goes on
    _, got = read_all(folder / "world.pmtiles")
    assert got == {k: v for k, v in tiles.items() if k[0] <= 8}


def test_network_errors_are_retried_and_offline_said_plainly(world, monkeypatch):
    folder, _, _ = world
    real = _world.http
    flaky = {"n": 0}

    def sometimes(url, offset=None, length=None):
        flaky["n"] += 1
        if flaky["n"] % 3 == 0:
            raise urllib.error.URLError("reset")
        return real(url, offset, length)
    monkeypatch.setattr(_world, "http", sometimes)
    _world.download(Job())                                                 # retried, so it still succeeds
    assert (folder / "world.pmtiles").is_file()

    def offline(url, offset=None, length=None):
        raise urllib.error.URLError("Name or service not known")
    monkeypatch.setattr(_world, "http", offline)
    with pytest.raises(ServiceError) as e:
        _world.download(Job({"to_zoom": 9}))
    assert e.value.details["offline"] is True
    more = _world.offer()["more"]
    assert more["state"] == "stopped" and more["offline"] and "not connected to the internet" in more["problem"]


def test_a_damaged_answer_is_not_kept(world, monkeypatch):
    folder, _, _ = world
    real = _world.http

    def short(url, offset=None, length=None):
        raw = real(url, offset, length)
        return raw[:-1] if offset and offset > 2000 else raw
    monkeypatch.setattr(_world, "http", short)
    with pytest.raises(ServiceError):
        _world.download(Job())
    assert not (folder / "world.pmtiles").exists()
    o = _world.offer()
    assert o["state"] == "stopped" and o["problem"] == _world.DAMAGED


def test_a_gone_build_starts_again_with_the_newest(world, monkeypatch):
    folder, _, _ = world
    (folder).mkdir(parents=True, exist_ok=True)
    (folder / "world.pmtiles.progress.json").write_text(json.dumps(
        {"build": "https://build.protomaps.com/20261201.pmtiles", "min_zoom": 0, "max_zoom": 8, "bbox": None,
         "pieces": 1, "bytes": 5}))
    real = _world.http

    def gone(url, offset=None, length=None):
        if "20261201" in url:
            raise urllib.error.HTTPError(url, 404, "gone", None, None)
        return real(url, offset, length)
    monkeypatch.setattr(_world, "http", gone)
    assert _world.download(Job())["build"] == URL


def test_the_extract_takes_a_bbox_and_zoom_range_for_countries_later(world, tmp_path):
    folder, tiles, _ = world
    spain = (-9.5, 36.0, 3.3, 43.8)
    out = tmp_path / "spain.pmtiles"
    _world.extract(Job(), URL, out, 2, 4, spain)
    a, got = read_all(out)
    assert a.header.min_zoom == 2 and a.header.max_zoom == 4 and a.header.min_lon_e7 == -95000000
    want = {}
    for (z, x, y), body in tiles.items():
        x0, y0, x1, y1 = pm.bbox_tiles(z, spain)
        if 2 <= z <= 4 and x0 <= x <= x1 and y0 <= y <= y1:
            want[(z, x, y)] = body
    assert got == want and want


def test_tests_never_use_the_network(monkeypatch):
    monkeypatch.setattr(_world, "http", _world._default_http)
    with pytest.raises(AssertionError):
        _world.http("https://build.protomaps.com/x.pmtiles", 0, 10)
