"""Countries in more detail (CC-099; owner's request 25 Dec 2026): chosen at setup or in Settings › Map storage.

What: countries.json (Natural Earth 1:50m admin-0, public domain; made by make_countries.py) gives each country
one bounding box per group of its land parts. A chosen country is cut from the same Protomaps build as the world
map, zoom 9 to 10 (or 11 with "even more detail"), only the tiles touching its parts' boxes, into a map area
(areas/<slug>.pmtiles + .json, a MapAreas row), so Map storage lists it and can remove it.
The world map (zoom 0-8) and the chosen countries download as one job (world_map_download, params.countries),
resumable: a finished country is not fetched again, a stopped one goes on from where it stopped.
Sizes: read from the build's directory at zoom 9 when the list is asked for (a few range reads), times the
world's measured growth per level; shown as "about". Kept in maps/country_sizes.json for that build.
"""
from __future__ import annotations

import json
import sqlite3
import urllib.error
from functools import lru_cache
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.db.connection import utc_now
from core.places import _files, _world
from core.places import _pmtiles as pm
from core.shared import runtime
from core.shared.audit_route import record_change

LIST = Path(__file__).with_name("countries.json")
FROM_ZOOM = 9
ZOOMS = (10, 11)
# Measured on the whole world, 25 Dec 2026: level 10 is 2.17 times level 9, level 11 1.92 times level 10.
GROW_10 = 2_246_001_204 / 1_035_691_362
GROW_11 = 4_318_534_248 / 2_246_001_204


@lru_cache(maxsize=1)
def countries() -> dict[str, dict[str, Any]]:
    items = json.loads(LIST.read_text(encoding="utf-8"))["countries"]
    return {c["code"]: c for c in items}


def _sizes_file() -> Path:
    return _files.maps_folder() / "country_sizes.json"


def measure(url: str) -> dict[str, int]:
    """Bytes of each country at zoom 9, from the build's directory (no tiles are fetched)."""
    src = pm.Archive.open(lambda off, n: _world._get(url, off, n))
    lo, hi = pm.first_id(FROM_ZOOM), pm.first_id(FROM_ZOOM + 1)
    at: dict[int, tuple[int, int]] = {}
    for e in src.entries(lo, hi):
        for t in range(max(lo, e.tile_id), min(hi, e.tile_id + e.run_length)):
            at[t] = (e.offset, e.length)
    out: dict[str, int] = {}
    for code, c in countries().items():
        pieces = {at[t] for t in pm.wanted_ids(FROM_ZOOM, FROM_ZOOM, [tuple(b) for b in c["boxes"]]) if t in at}
        out[code] = sum(n for _, n in pieces)
    return out


def _estimate(z9: int, zoom: int) -> int:
    z10 = z9 * GROW_10
    return int(z9 + z10 + (z10 * GROW_11 if zoom >= 11 else 0))


def _chosen() -> dict[str, dict[str, Any]]:
    """Countries already on this computer or downloading: code -> {area_id, max_zoom, status}."""
    out: dict[str, dict[str, Any]] = {}
    names = {c["name"]: code for code, c in countries().items()}
    for r in runtime.db().query("SELECT * FROM MapAreas"):
        code = names.get(r["name"])
        if code is None:
            continue
        meta = _read(_files.area_file(r["name"]).with_suffix(".json")) or {}
        if meta.get("country") not in (None, code):
            continue
        out[code] = {"area_id": str(r["id"]), "status": r["status"], "max_zoom": int(meta.get("max_zoom") or 10)}
    return out


def _read(path: Path) -> dict[str, Any] | None:
    try:
        v = json.loads(path.read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def choices() -> dict[str, Any]:
    """MapCountryChoices: every country with its size (about), what is chosen, and the world map's own size."""
    offline = False
    sizes: dict[str, int] | None = None
    build: str | None = None
    cached = _read(_sizes_file())
    try:
        build = _world.newest_build()
        if cached and cached.get("build") == build:
            sizes = cached["sizes"]
        else:
            sizes = measure(build)
            _world._write_json(_sizes_file(), {"build": build, "sizes": sizes})
    except (_world._Offline, urllib.error.HTTPError, pm.Damaged, OSError):
        offline = True
        if cached:
            sizes, build = cached.get("sizes"), cached.get("build")
    chosen = _chosen()
    items = []
    for code, c in sorted(countries().items(), key=lambda kv: kv[1]["name"]):
        z9 = sizes.get(code) if sizes else None
        have = chosen.get(code)
        items.append({"code": code, "name": c["name"],
                      "size_bytes": _estimate(z9, 10) if z9 is not None else None,
                      "size_bytes_more": _estimate(z9, 11) if z9 is not None else None,
                      "chosen_zoom": have["max_zoom"] if have else None,
                      "area_id": have["area_id"] if have else None})
    world = _world.offer()
    return {"items": items, "world_on_computer": world["state"] == "on_computer",
            "world_size_bytes": world["size_bytes"] if world["state"] != "on_computer" else 0,
            "offline": offline, "build": build}


def start(ctx: RequestContext, picks: Any) -> int:
    """One job: the world map when it is not here, then each chosen country (zoom 9 to 10 or 11)."""
    if not isinstance(picks, list):
        raise invalid("countries", "a list of {code, max_zoom}")
    wanted: list[tuple[str, int]] = []
    for p in picks:
        code = p.get("code") if isinstance(p, dict) else None
        zoom = p.get("max_zoom", 10) if isinstance(p, dict) else None
        if code not in countries():
            raise invalid("countries", f"no country {code!r}")
        if zoom not in ZOOMS:
            raise invalid("countries", "max_zoom is 10 or 11")
        wanted.append((code, int(zoom)))
    here = _world.target().is_file()
    if not wanted and here:
        raise invalid("countries", "choose at least one country")
    if _world._job() is not None:
        raise ServiceError(ErrorCode.CONFLICT, "the map is downloading; wait until it is done", {})
    already = _chosen()

    def write(conn: sqlite3.Connection) -> list[dict[str, Any]]:
        out = []
        for code, zoom in wanted:
            c = countries()[code]
            w, s, e, n = pm.union([tuple(b) for b in c["boxes"]])
            have = already.get(code)
            if have and have["status"] == "ready" and have["max_zoom"] >= zoom:
                continue
            if have:
                aid = int(have["area_id"])
                conn.execute("UPDATE MapAreas SET status = 'downloading' WHERE id = ?", (aid,))
            else:
                aid = int(conn.execute(
                    "INSERT INTO MapAreas (name, north, south, east, west, detail, status, added_timestamp) "
                    "VALUES (?, ?, ?, ?, ?, 'manual', 'downloading', ?)", (c["name"], n, s, e, w, utc_now())).lastrowid)
                record_change(ctx, conn, "place", f"map_area:{aid}", "map_area", None,
                              {"name": c["name"], "country": code, "max_zoom": zoom})
            out.append({"code": code, "max_zoom": zoom, "area_id": aid})
        return out
    jobs = runtime.db().write(write)
    if not jobs and here:
        raise ServiceError(ErrorCode.CONFLICT, "those countries are already on this computer", {})
    _world._set_problem(None)
    job_id = int(runtime.jobs().submit(ctx, _world.JOB_TYPE, {"countries": jobs}))
    ids = [j["area_id"] for j in jobs]
    if ids:
        runtime.db().write(lambda conn: conn.execute(
            f"UPDATE MapAreas SET job_id = ? WHERE id IN ({', '.join('?' * len(ids))})", (job_id, *ids)))
    return job_id


class _Step:
    """The job's progress, as one bar over every part of the download."""

    def __init__(self, job: Any, label: str):
        self.job, self.label, self.params = job, label, job.params

    def progress(self, done: int, total: int | None = None, message: str | None = None) -> None:
        self.job.progress(done, total, self.label)

    def stop_if_asked(self) -> None:
        self.job.stop_if_asked()


def download(job: Any) -> dict[str, Any]:
    """The job: the world map first when it is not here, then each country into its map area."""
    picks = job.params["countries"]
    steps = len(picks) + (0 if _world.target().is_file() else 1)
    k = 0
    if not _world.target().is_file():
        k += 1
        _world._first(_Step(job, f"Downloading the world map ({k} of {steps})"))
    url = str((_world.info() or {}).get("build") or _world.newest_build())
    done = []
    for p in picks:
        k += 1
        c = countries()[p["code"]]
        out = _files.area_file(c["name"])
        row = runtime.db().query_one("SELECT status FROM MapAreas WHERE id = ?", (p["area_id"],))
        if row is None:
            continue                                     # removed in Map storage meanwhile
        if row["status"] == "ready" and out.is_file():
            done.append(p["code"])
            continue                                     # already done before a stop
        try:
            got = _world.extract(_Step(job, f"Downloading the map of {c['name']} ({k} of {steps})"), url, out,
                                 FROM_ZOOM, int(p["max_zoom"]), [tuple(b) for b in c["boxes"]])
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 404, 410):
                raise
            url = _world.newest_build()                  # the world's build is gone: the newest one
            got = _world.extract(_Step(job, f"Downloading the map of {c['name']} ({k} of {steps})"), url, out,
                                 FROM_ZOOM, int(p["max_zoom"]), [tuple(b) for b in c["boxes"]])
        w, s, e, n = pm.union([tuple(b) for b in c["boxes"]])
        _world._write_json(out.with_suffix(".json"), {
            "name": c["name"], "automatic": False, "country": p["code"], "min_zoom": FROM_ZOOM,
            "max_zoom": int(p["max_zoom"]), "build": got["build"], "boxes": c["boxes"],
            "bounds": {"south": s, "west": w, "north": n, "east": e}, "downloaded": utc_now()})
        size = out.stat().st_size
        runtime.db().write(lambda conn, aid=p["area_id"], size=size: conn.execute(
            "UPDATE MapAreas SET status = 'ready', size_bytes = ? WHERE id = ?", (size, aid)))
        done.append(p["code"])
    _world._set_problem(None)
    return {"downloaded": True, "countries": done}


def restart(job_params: dict[str, Any]) -> None:
    """The job runs (again): its countries not yet downloaded show as downloading."""
    ids = [p["area_id"] for p in job_params.get("countries", [])]
    if ids:
        runtime.db().write(lambda conn: conn.execute(
            f"UPDATE MapAreas SET status = 'downloading' WHERE status = 'failed' AND id IN "
            f"({', '.join('?' * len(ids))})", ids))


def failed(job_params: dict[str, Any]) -> None:
    """A stopped or failed job: its countries not yet downloaded show as failed in Map storage (Try again)."""
    ids = [p["area_id"] for p in job_params.get("countries", [])]
    if ids:
        runtime.db().write(lambda conn: conn.execute(
            f"UPDATE MapAreas SET status = 'failed' WHERE status = 'downloading' AND id IN "
            f"({', '.join('?' * len(ids))})", ids))
