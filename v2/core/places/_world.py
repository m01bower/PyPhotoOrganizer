"""The world map, downloaded the first time the map is opened, then deeper levels when asked (CC-098, CC-099).

What (owner's decisions 24 and 25 Dec 2026): the world map is not bundled. It is cut from Protomaps' public daily
world build (https://build.protomaps.com/<YYYYMMDD>.pmtiles, the newest one listed in builds.json; ~140 GB, zoom 0
to 15) with HTTP Range requests: the header and the directories are read, and only the tiles wanted are fetched.
  - The first download is the whole world to zoom 8 (about 0.57 GB): world.pmtiles, a PMTiles v3 file with the
    build's tile compression and metadata, max zoom 8.
  - "Download more map…" adds the next zoom level for the whole world, one at a time, up to zoom 10: the level is
    cut into world-z<A>-<B>.pmtiles, then merged with world.pmtiles into one file (the map reads one file).
  - At setup (or in Map storage) countries can be chosen in more detail (zoom 10, or 11): see _countries.
  - The extract takes a bounding box and zoom range (core/places/_pmtiles.plan), so a by-country choice (e.g. USA,
    Sweden, Spain at zoom 10-11) can be added later as an area file.
Checks: no single SHA-256 can be pinned (the build changes daily), so the header and every directory must read,
every tile range must come back with exactly its length, and the finished file must open again and read; the
build used is kept in world.pmtiles.json.
Resume: tiles are written in order into <file>.data.part, with <file>.progress.json saying the build and how many
pieces are done, so Try again goes on from there with the same build (a newer one if that build is gone). Network
errors are retried; offline is said plainly. Under pytest the network is refused: tests fake `http`.
"""
from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterator

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.places import _files
from core.places import _pmtiles as pm
from core.shared import runtime
from core.shared.jobs import JobHandle

JOB_TYPE = "world_map_download"
BUILDS_URL = "https://build-metadata.protomaps.dev/builds.json"
BUILD_URL = "https://build.protomaps.com/{key}"
SOURCE_ENV = "PYPHOTO_WORLD_SOURCE"          # a .pmtiles address or file to cut from instead of the newest build
USER_AGENT = "PyPhotoOrganizer"
BASE_ZOOM = 8
MOST_ZOOM = 10
BASE_BYTES = 566_000_000                     # measured 25 Dec 2026 (566,246,442): the whole world, zoom 0 to 8
LEVEL_BYTES = {9: 1_036_000_000, 10: 2_246_000_000}   # measured 25 Dec 2026; the real sizes replace them
TRIES = 4
OFFLINE = "This computer is not connected to the internet, so the map can't be downloaded now. Try again when it is."
DAMAGED = "The downloaded map did not check out (it was damaged on the way), so it was not kept. Try again."
ACTIVE = ("queued", "running", "cancelling", "paused", "interrupted")
OSM = "© OpenStreetMap contributors, © Protomaps"


class _Offline(Exception):
    pass


def _default_http(url: str, offset: int | None = None, length: int | None = None) -> bytes:
    """GET url (bytes offset..offset+length-1 when given). Protomaps refuses Python's own User-Agent."""
    if "PYTEST_CURRENT_TEST" in os.environ:
        raise AssertionError("tests must fake _world.http: they never use the network")
    if "://" not in url:                                     # a local copy (a USB stick)
        with open(url, "rb") as f:
            f.seek(offset or 0)
            return f.read(length if length is not None else -1)
    headers = {"User-Agent": USER_AGENT}
    if offset is not None and length is not None:
        headers["Range"] = f"bytes={offset}-{offset + length - 1}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:  # noqa: S310
        raw = r.read()
        if offset is not None and getattr(r, "status", 206) != 206:
            raw = raw[offset:offset + (length or 0)]          # a server that ignored the Range
        return raw


http: Callable[..., bytes] = _default_http
"""Replaced in tests: they never use the network."""
sleep: Callable[[float], None] = time.sleep


def _get(url: str, offset: int | None = None, length: int | None = None) -> bytes:
    """http with retries; _Offline after the last try, HTTPError at once for 4xx."""
    for attempt in range(TRIES):
        try:
            return http(url, offset, length)
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt == TRIES - 1:
                raise
        except (urllib.error.URLError, socket.timeout, ConnectionError, TimeoutError) as exc:
            if attempt == TRIES - 1:
                raise _Offline(str(exc)) from None
        sleep(2 ** attempt)
    raise _Offline("no answer")


def newest_build() -> str:
    """The address of the newest Protomaps daily build (or PYPHOTO_WORLD_SOURCE)."""
    chosen = os.environ.get(SOURCE_ENV)
    if chosen:
        return chosen
    try:
        builds = json.loads(_get(BUILDS_URL))
        key = max((b["key"] for b in builds if str(b.get("key", "")).endswith(".pmtiles")))
    except (ValueError, KeyError, TypeError) as exc:
        raise pm.Damaged(f"the list of builds does not read: {exc}") from None
    return BUILD_URL.format(key=key)


# --- files -------------------------------------------------------------------------------------------------------

def target() -> Path:
    return _files.maps_folder() / _files.WORLD


def _info_file() -> Path:
    return target().with_name(_files.WORLD + ".json")


def _problem_file() -> Path:
    return target().with_name(_files.WORLD + ".problem.json")


def _level_file(lo: int, hi: int) -> Path:
    return target().with_name(f"world-z{lo}-{hi}.pmtiles")


def _work(out: Path) -> tuple[Path, Path]:
    return out.with_name(out.name + ".data.part"), out.with_name(out.name + ".progress.json")


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        v = json.loads(path.read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value), encoding="utf-8")
    os.replace(tmp, path)


def info() -> dict[str, Any]:
    """What world.pmtiles holds: max_zoom, the build(s) it was cut from, the measured sizes of deeper levels."""
    got = _read_json(_info_file()) or {}
    if "max_zoom" not in got and target().is_file():
        try:
            got["max_zoom"] = pm.Archive.open(pm.file_fetch(str(target()))).header.max_zoom
        except (pm.Damaged, OSError):
            got["max_zoom"] = _files.WORLD_MAX_ZOOM
    return got


def _set_problem(message: str | None, offline: bool = False, more: bool = False) -> None:
    if message is None:
        _problem_file().unlink(missing_ok=True)
    else:
        _write_json(_problem_file(), {"message": message, "offline": offline, "more": more})


def _job() -> Any:
    return runtime.db().query_one(
        f"SELECT id, state FROM Jobs WHERE type = ? AND state IN ({', '.join('?' * len(ACTIVE))}) "
        "ORDER BY id DESC LIMIT 1", (JOB_TYPE, *ACTIVE))


def _done_bytes(out: Path) -> int:
    rec = _read_json(_work(out)[1])
    return int(rec.get("bytes", 0)) if rec else 0


# --- what the screen shows ---------------------------------------------------------------------------------------

def offer() -> dict[str, Any]:
    """WorldMapOffer: the first download (state, size) and, once the map is here, the next level to add (more)."""
    here = target().is_file() and target().stat().st_size > 0
    job = _job()
    problem = _read_problem()
    if here:
        i = info()
        zoom = int(i.get("max_zoom", _files.WORLD_MAX_ZOOM))
        more = None
        if zoom < MOST_ZOOM:
            nxt = zoom + 1
            sizes = i.get("level_bytes") or {}
            size = int(sizes.get(str(nxt)) or LEVEL_BYTES.get(nxt, 0))
            more_problem = problem if problem and problem.get("more") else None
            state = "downloading" if job is not None else "stopped" if more_problem or _done_bytes(
                _level_file(nxt, nxt)) else "available"
            more = {"zoom": nxt, "size_bytes": size, "state": state,
                    "downloaded_bytes": _done_bytes(_level_file(nxt, nxt)),
                    "job_id": job["id"] if job is not None else None,
                    "problem": more_problem["message"] if more_problem and state == "stopped" else None,
                    "offline": bool(more_problem and more_problem.get("offline")) and state == "stopped"}
        size = target().stat().st_size
        return {"state": "on_computer", "size_bytes": size, "downloaded_bytes": size, "job_id": None,
                "problem": None, "offline": False, "max_zoom": zoom, "build": i.get("build"), "more": more}
    done = _done_bytes(target())
    base_problem = problem if problem and not problem.get("more") else None
    state = "downloading" if job is not None else "stopped" if done or base_problem else "not_downloaded"
    return {"state": state, "size_bytes": BASE_BYTES, "downloaded_bytes": done,
            "job_id": job["id"] if job is not None else None,
            "problem": base_problem["message"] if base_problem and state == "stopped" else None,
            "offline": bool(base_problem and base_problem.get("offline")) and state == "stopped",
            "max_zoom": None, "build": None, "more": None}


def _read_problem() -> dict[str, Any] | None:
    return _read_json(_problem_file())


def start(ctx: RequestContext, more: bool = False) -> int:
    here = target().is_file() and target().stat().st_size > 0
    job = _job()
    if job is not None:
        if job["state"] in ("paused", "interrupted"):
            runtime.jobs().resume_job(ctx, job["id"])
        return int(job["id"])
    if here and not more:
        raise ServiceError(ErrorCode.CONFLICT, "the world map is already on this computer", {})
    if more and not here:
        raise ServiceError(ErrorCode.CONFLICT, "download the world map first", {})
    params: dict[str, Any] = {}
    if more:
        zoom = int(info().get("max_zoom", MOST_ZOOM))
        if zoom >= MOST_ZOOM:
            raise ServiceError(ErrorCode.CONFLICT, f"the world map already goes down to zoom {MOST_ZOOM}", {})
        params = {"to_zoom": zoom + 1}
    _set_problem(None)
    return int(runtime.jobs().submit(ctx, JOB_TYPE, params))


# --- the job -----------------------------------------------------------------------------------------------------

def _fail(message: str, offline: bool, more: bool, details: dict[str, Any] | None = None) -> ServiceError:
    _set_problem(message, offline, more)
    return ServiceError(ErrorCode.EXTERNAL_FAILED, message, {"offline": offline, **(details or {})})


def extract(job: JobHandle, url: str, out: Path, min_zoom: int, max_zoom: int,
            bbox: "pm.Box | list[pm.Box] | None" = None, label: str = "Downloading the map") -> dict[str, Any]:
    """Cut [min_zoom, max_zoom] (and bbox) of the archive at url into out, going on from a stopped run of the same.

    Raises _Offline, urllib.error.HTTPError, pm.Damaged, JobStopped (the .data.part and .progress.json are kept).
    """
    data, record = _work(out)
    want = {"build": url, "min_zoom": min_zoom, "max_zoom": max_zoom, "bbox": [list(b) for b in pm.boxes_of(bbox) or []] or None}
    rec = _read_json(record)
    if not rec or any(rec.get(k) != v for k, v in want.items()):
        rec = {**want, "pieces": 0, "bytes": 0}
        data.unlink(missing_ok=True)
    src = pm.Archive.open(lambda off, n: _get(url, off, n))
    p = pm.plan(src, min_zoom, max_zoom, bbox)
    if rec["pieces"] > len(p.pieces):
        rec.update(pieces=0, bytes=0)
    done, have = int(rec["pieces"]), int(rec["bytes"])
    if have != sum(n for _, n in p.pieces[:done]):
        done = have = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(data, "ab" if data.exists() else "wb") as f:
        f.truncate(have)
        f.seek(have)
        job.progress(have, p.data_length, label)
        for i, j, off in p.batches(done):
            job.stop_if_asked()
            length = sum(n for _, n in p.pieces[i:j])
            raw = _get(url, src.header.data_offset + off, length)
            if len(raw) != length:
                raise pm.Damaged(f"asked for {length} bytes of tiles, got {len(raw)}")
            f.write(raw)
            f.flush()
            have += length
            _write_json(record, {**want, "pieces": j, "bytes": have})
            job.progress(have, p.data_length, label)

    def chunks() -> Iterator[bytes]:
        with open(data, "rb") as f:
            yield from iter(lambda: f.read(1 << 20), b"")
    tmp = out.with_name(out.name + ".new")
    pm.write(str(tmp), src.header, src.metadata, p.entries, chunks(), p.data_length, min_zoom, max_zoom, bbox,
             p.addressed)
    try:
        pm.check(str(tmp))
    except pm.Damaged:
        tmp.unlink(missing_ok=True)
        data.unlink(missing_ok=True)
        record.unlink(missing_ok=True)
        raise
    os.replace(tmp, out)
    data.unlink(missing_ok=True)
    record.unlink(missing_ok=True)
    return {"build": url, "bytes": p.data_length, "tiles": p.addressed, "source": src}


def _measure(src: pm.Archive, levels: range) -> dict[str, int]:
    """The bytes each deeper level of the whole world would add (read from the directories only)."""
    return {str(z): pm.plan(src, z, z).data_length for z in levels}


def _source_for(out: Path) -> str:
    """The build a stopped run used (to go on with the same tiles), else the newest."""
    rec = _read_json(_work(out)[1])
    return str(rec["build"]) if rec and rec.get("build") else newest_build()


def download(job: JobHandle) -> dict[str, Any]:
    """The job: the first download (zoom 0 to 8) or one more level (params.to_zoom), checked, then kept."""
    to_zoom = job.params.get("to_zoom")
    more = to_zoom is not None
    picks = job.params.get("countries")
    try:
        if picks is not None:
            from core.places import _countries
            try:
                _countries.restart(job.params)
                return _countries.download(job)
            except BaseException:
                _countries.failed(job.params)
                raise
        return _add_level(job, int(to_zoom)) if more else _first(job)
    except _Offline as exc:
        raise _fail(OFFLINE, True, more, {"why": str(exc)}) from None
    except urllib.error.HTTPError as exc:
        raise _fail(f"The map's download address answered {exc.code}; try again later.", False, more) from None
    except pm.Damaged as exc:
        raise _fail(DAMAGED, False, more, {"why": str(exc)}) from None
    except OSError as exc:
        raise _fail(f"The map could not be saved on this computer: {exc}", False, more) from None


def _with_build(job: JobHandle, out: Path, lo: int, hi: int, label: str) -> dict[str, Any]:
    url = _source_for(out)
    try:
        return extract(job, url, out, lo, hi, label=label)
    except urllib.error.HTTPError as exc:
        if exc.code not in (403, 404, 410) or url == os.environ.get(SOURCE_ENV):
            raise
        _work(out)[1].unlink(missing_ok=True)            # that build is gone: start again with the newest
        return extract(job, newest_build(), out, lo, hi, label=label)


def _first(job: JobHandle) -> dict[str, Any]:
    got = _with_build(job, target(), 0, BASE_ZOOM, "Downloading the world map")
    sizes: dict[str, int] = {}
    try:
        sizes = _measure(got["source"], range(BASE_ZOOM + 1, MOST_ZOOM + 1))
    except (_Offline, urllib.error.HTTPError, pm.Damaged, OSError):
        pass                                             # the estimates are used until it is measured
    _write_json(_info_file(), {"build": got["build"], "max_zoom": BASE_ZOOM, "level_bytes": sizes,
                               "levels": [{"build": got["build"], "min_zoom": 0, "max_zoom": BASE_ZOOM}]})
    _set_problem(None)
    job.progress(got["bytes"], got["bytes"], "The world map is downloaded")
    return {"downloaded": True, "size_bytes": target().stat().st_size, "max_zoom": BASE_ZOOM, "build": got["build"]}


def _add_level(job: JobHandle, zoom: int) -> dict[str, Any]:
    i = info()
    if int(i.get("max_zoom", MOST_ZOOM)) >= zoom:
        return {"downloaded": False, "max_zoom": i.get("max_zoom")}
    level = _level_file(zoom, zoom)
    got = _with_build(job, level, zoom, zoom, f"Downloading map level {zoom}")
    merged = target().with_name(_files.WORLD + ".new")
    try:
        pm.merge(str(merged), str(target()), str(level))
    except pm.Damaged:
        merged.unlink(missing_ok=True)
        level.unlink(missing_ok=True)
        raise
    os.replace(merged, target())
    level.unlink(missing_ok=True)
    i["max_zoom"] = zoom
    i.setdefault("levels", []).append({"build": got["build"], "min_zoom": zoom, "max_zoom": zoom})
    _write_json(_info_file(), i)
    _set_problem(None)
    return {"downloaded": True, "size_bytes": target().stat().st_size, "max_zoom": zoom, "build": got["build"]}
