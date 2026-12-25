"""CC-098: the world map is downloaded the first time the map is opened, after asking. No network: the opener is faked."""
from __future__ import annotations

import hashlib
import io
import json
import urllib.error

import pytest

from core.contracts.errors import ServiceError
from core.places import _files, _world
from core.shared.jobs import JobStopped

DATA = bytes(range(256)) * 4096 * 3          # 3 MB, three chunks


class Job:
    def __init__(self, stop_after: int | None = None):
        self.seen: list[int] = []
        self.stop_after = stop_after

    def progress(self, done, total=None, message=None):
        self.seen.append(done)

    def stop_if_asked(self):
        if self.stop_after is not None and len(self.seen) > self.stop_after:
            raise JobStopped()


@pytest.fixture
def maps(tmp_path, monkeypatch):
    monkeypatch.setattr(_files, "maps_folder", lambda: tmp_path / "maps")
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "world_source.json").write_text(json.dumps(
        {"url": "https://example.invalid/world.pmtiles", "size_bytes": len(DATA), "sha256": hashlib.sha256(DATA).hexdigest()}))
    calls: list[int] = []

    def fake(url, start):
        calls.append(start)
        return io.BytesIO(DATA[start:]), True
    monkeypatch.setattr(_world, "opener", fake)
    monkeypatch.setattr(_world, "_job", lambda: None)
    return tmp_path / "maps", calls


def test_asks_with_the_size_then_downloads_checks_and_keeps(maps):
    folder, calls = maps
    o = _world.offer()
    assert o["state"] == "not_downloaded" and o["size_bytes"] == len(DATA) and o["downloaded_bytes"] == 0
    job = Job()
    assert _world.download(job) == {"downloaded": True, "size_bytes": len(DATA)}
    assert (folder / "world.pmtiles").read_bytes() == DATA and not (folder / "world.pmtiles.part").exists()
    assert job.seen[-1] == len(DATA) and len(job.seen) > 2        # progress in bytes
    assert _world.offer()["state"] == "on_computer"


def test_a_stopped_download_goes_on_from_where_it_stopped(maps):
    folder, calls = maps
    with pytest.raises(JobStopped):
        _world.download(Job(stop_after=2))
    kept = (folder / "world.pmtiles.part").stat().st_size
    assert 0 < kept < len(DATA)
    assert _world.offer()["state"] == "stopped" and _world.offer()["downloaded_bytes"] == kept
    _world.download(Job())
    assert calls == [0, kept] and (folder / "world.pmtiles").read_bytes() == DATA


def test_a_server_that_cannot_resume_starts_again(maps, monkeypatch):
    folder, _ = maps
    (folder / "world.pmtiles.part").write_bytes(b"junk")
    monkeypatch.setattr(_world, "opener", lambda url, start: (io.BytesIO(DATA), False))
    _world.download(Job())
    assert (folder / "world.pmtiles").read_bytes() == DATA


def test_a_damaged_download_is_not_kept(maps, monkeypatch):
    folder, _ = maps
    monkeypatch.setattr(_world, "opener", lambda url, start: (io.BytesIO(b"x" + DATA[1:]), True))
    with pytest.raises(ServiceError):
        _world.download(Job())
    assert not (folder / "world.pmtiles").exists() and not (folder / "world.pmtiles.part").exists()
    o = _world.offer()
    assert o["state"] == "stopped" and o["problem"] == _world.DAMAGED and not o["offline"]


def test_offline_says_so_plainly(maps, monkeypatch):
    def offline(url, start):
        raise urllib.error.URLError("Name or service not known")
    monkeypatch.setattr(_world, "opener", offline)
    with pytest.raises(ServiceError) as e:
        _world.download(Job())
    assert e.value.details["offline"] is True
    o = _world.offer()
    assert o["state"] == "stopped" and o["offline"] and "not connected to the internet" in o["problem"]


def test_no_source_means_unavailable_and_tests_never_use_the_shipped_one(tmp_path, monkeypatch):
    monkeypatch.setattr(_files, "maps_folder", lambda: tmp_path / "maps")
    monkeypatch.delenv(_world.MANIFEST_ENV, raising=False)
    monkeypatch.setattr(_world, "_job", lambda: None)
    assert _world.manifest()["url"] == ""
    assert _world.offer()["state"] == "unavailable" and _world.offer()["size_bytes"] == 3_600_000_000
    assert json.loads(_world.SHIPPED.read_text())["size_bytes"] == 3_600_000_000
