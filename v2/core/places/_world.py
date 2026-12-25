"""The world map, downloaded the first time the map is opened (CC-098; owner's decision 24 Dec 2026).

What: the world map (world.pmtiles, about 3.6 GB) is not bundled with the app. The map screen
asks first, showing the size, with Cancel; on Download the world_map_download job fetches it into
world.pmtiles.part in this machine's maps folder, with progress. A stopped or failed download keeps
its .part file, so Try again goes on from where it stopped (an HTTP Range request); the finished
file is checked against the SHA-256 and size the app's world-map manifest gives, and only then
moved into place. A problem is kept in world.pmtiles.problem.json so the screen can say it plainly
("This computer is not connected to the internet" when offline).

Where it comes from: the manifest (JSON: url, size_bytes, sha256), from the PYPHOTO_WORLD_MAP
environment variable (a manifest file), else maps/world_source.json, else world_map.json shipped
beside this module. A manifest without url or sha256 means this copy of the app cannot download it.
Under pytest the shipped manifest is refused, so tests never download (they fake `opener`).
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, BinaryIO, Callable

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.places import _files
from core.shared import runtime
from core.shared.jobs import JobHandle

JOB_TYPE = "world_map_download"
MANIFEST_ENV = "PYPHOTO_WORLD_MAP"
SHIPPED = Path(__file__).with_name("world_map.json")
CHUNK = 1 << 20
OFFLINE = "This computer is not connected to the internet, so the map can't be downloaded now. Try again when it is."
DAMAGED = "The downloaded map did not check out (it was damaged on the way), so it was not kept. Try again."
ACTIVE = ("queued", "running", "cancelling", "paused", "interrupted")


def target() -> Path:
    return _files.maps_folder() / _files.WORLD


def part() -> Path:
    return target().with_name(_files.WORLD + ".part")


def _problem_file() -> Path:
    return target().with_name(_files.WORLD + ".problem.json")


def manifest() -> dict[str, Any]:
    """url, size_bytes, sha256 of the world map; url/sha256 empty when this copy can't download it."""
    chosen = os.environ.get(MANIFEST_ENV)
    path = Path(chosen) if chosen else _files.maps_folder() / "world_source.json"
    if not path.is_file():
        if "PYTEST_CURRENT_TEST" in os.environ:          # a guard: tests never download the real map
            return {"url": "", "size_bytes": 3_600_000_000, "sha256": ""}
        path = SHIPPED
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
        return {"url": str(m.get("url") or ""), "size_bytes": int(m.get("size_bytes") or 0),
                "sha256": str(m.get("sha256") or "").lower()}
    except (OSError, ValueError, TypeError):
        return {"url": "", "size_bytes": 3_600_000_000, "sha256": ""}


def _default_opener(url: str, start: int, timeout: float = 30) -> tuple[BinaryIO, bool]:
    """Open url from byte `start`; (stream, resumed). resumed False means the stream starts at byte 0."""
    if "://" not in url:                                 # a local file (a copy on a USB stick)
        f = open(url, "rb")                              # noqa: SIM115 - closed by the caller
        f.seek(start)
        return f, True
    request = urllib.request.Request(url, headers={"Range": f"bytes={start}-"} if start else {})
    response = urllib.request.urlopen(request, timeout=timeout)  # noqa: S310
    return response, start > 0 and getattr(response, "status", 200) == 206


opener: Callable[[str, int], tuple[BinaryIO, bool]] = _default_opener
"""Replaced in tests: they never use the network."""


def _job() -> Any:
    return runtime.db().query_one(
        f"SELECT id, state FROM Jobs WHERE type = ? AND state IN ({', '.join('?' * len(ACTIVE))}) "
        "ORDER BY id DESC LIMIT 1", (JOB_TYPE, *ACTIVE))


def _read_problem() -> dict[str, Any] | None:
    try:
        return json.loads(_problem_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _set_problem(message: str | None, offline: bool = False) -> None:
    f = _problem_file()
    if message is None:
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"message": message, "offline": offline}), encoding="utf-8")


def offer() -> dict[str, Any]:
    """What the map screen asks or shows about the world map (WorldMapOffer)."""
    m = manifest()
    size = target().stat().st_size if target().is_file() else 0
    done = part().stat().st_size if part().is_file() else 0
    job = _job()
    problem = _read_problem()
    if size:
        state = "on_computer"
    elif job is not None:
        state = "downloading"
    elif not (m["url"] and m["sha256"]):
        state = "unavailable"
    elif done or problem:
        state = "stopped"
    else:
        state = "not_downloaded"
    return {"state": state, "size_bytes": size or m["size_bytes"], "downloaded_bytes": size or done,
            "job_id": job["id"] if job is not None and not size else None,
            "problem": problem["message"] if problem and state == "stopped" else None,
            "offline": bool(problem and problem.get("offline")) and state == "stopped"}


def start(ctx: RequestContext) -> int:
    if target().is_file() and target().stat().st_size:
        raise ServiceError(ErrorCode.CONFLICT, "the world map is already on this computer", {})
    job = _job()
    if job is not None:
        if job["state"] in ("paused", "interrupted"):
            runtime.jobs().resume_job(ctx, job["id"])
        return int(job["id"])
    m = manifest()
    if not (m["url"] and m["sha256"]):
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "this copy of the app does not say where to download "
                           "the world map from", {"tool": "world_map"})
    _set_problem(None)
    return int(runtime.jobs().submit(ctx, JOB_TYPE, {}))


def _fail(message: str, offline: bool = False, details: dict[str, Any] | None = None) -> ServiceError:
    _set_problem(message, offline)
    return ServiceError(ErrorCode.EXTERNAL_FAILED, message, {"offline": offline, **(details or {})})


def download(job: JobHandle) -> dict[str, Any]:
    """The job: fetch into the .part file (going on from where a stopped one ended), check, move into place."""
    m = manifest()
    total = m["size_bytes"] or None
    p = part()
    p.parent.mkdir(parents=True, exist_ok=True)
    have = p.stat().st_size if p.is_file() else 0
    if total and have > total:
        p.unlink()
        have = 0
    try:
        stream, resumed = opener(m["url"], have) if not (total and have == total) else (None, True)
    except urllib.error.HTTPError as exc:
        raise _fail(f"The map's download address answered {exc.code}; try again later.") from None
    except (urllib.error.URLError, socket.timeout, ConnectionError, TimeoutError) as exc:
        raise _fail(OFFLINE, offline=True, details={"why": str(exc)}) from None
    except OSError as exc:
        raise _fail(f"The map could not be read: {exc}") from None
    if not resumed:
        have = 0
    digest = hashlib.sha256()
    try:
        if have:
            with open(p, "rb") as old:                   # the bytes already here count towards the check
                for chunk in iter(lambda: old.read(CHUNK), b""):
                    digest.update(chunk)
        job.progress(have, total, "Downloading the world map")
        if stream is not None:
            with stream, open(p, "ab" if have else "wb") as out:
                while True:
                    job.stop_if_asked()          # cancelled or paused: the .part is kept for Try again
                    try:
                        chunk = stream.read(CHUNK)
                    except (urllib.error.URLError, socket.timeout, ConnectionError, TimeoutError) as exc:
                        raise _fail(OFFLINE, offline=True, details={"why": str(exc)}) from None
                    if not chunk:
                        break
                    out.write(chunk)
                    digest.update(chunk)
                    have += len(chunk)
                    job.progress(have, total, "Downloading the world map")
    except OSError as exc:
        raise _fail(f"The map could not be saved on this computer: {exc}") from None
    if digest.hexdigest() != m["sha256"] or (total and have != total):
        p.unlink(missing_ok=True)
        raise _fail(DAMAGED)
    os.replace(p, target())
    _set_problem(None)
    job.progress(have, total, "The world map is downloaded")
    return {"downloaded": True, "size_bytes": have}
