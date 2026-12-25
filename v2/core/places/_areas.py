"""Map storage: the built-in world map and the street-level areas (Settings › Map storage).

MapAreas holds one row per area (detail 'auto' when it was downloaded because the operator's
photos are there, 'manual' when added by hand); its file is areas/<slug of the name>.pmtiles
in this machine's maps folder, with a .json beside it saying what it is. An area file put
there by hand or by another library (with its .json) is taken into the list the next time the
list is read. The world map (world.pmtiles) has no row: it comes with the app and is always kept; when
its file is not on this computer it is listed as missing (CC-087).

The map_download job cuts the area from the map source (see _files) with `pmtiles extract`,
down to street level (zoom 15), into a .part file that is moved into place only when complete.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import time
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import Page
from core.db.connection import utc_now
from core.places import _common, _files
from core.places.service import MapArea, MapData
from core.shared import runtime
from core.shared.audit_route import record_change
from core.shared.jobs import JobHandle

JOB_TYPE = "map_download"
WORLD_ID = "world"
WORLD_NAME = "World (built in)"
STATUS = {"queued": "downloading", "downloading": "downloading", "ready": "downloaded", "failed": "failed"}


def _size(path: Any) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def _manifest(name: str) -> Any:
    return _files.area_file(name).with_suffix(".json")


def _adopt(ctx: RequestContext) -> None:
    """Take area files with a .json that have no row yet into the list."""
    folder = _files.areas_folder()
    if not folder.is_dir():
        return
    found = []
    for meta in sorted(folder.glob("*.json")):
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
            b = _common.check_bounds(m["bounds"])
            size = _size(meta.with_suffix(".pmtiles"))
            if size and isinstance(m["name"], str) and m["name"].strip():
                found.append((m["name"].strip(), b, "auto" if m.get("automatic") else "manual", size))
        except (OSError, ValueError, KeyError, TypeError, ServiceError):
            continue
    if not found:
        return

    def write(conn: sqlite3.Connection) -> None:
        for name, (s, w, n, e), detail, size in found:
            if conn.execute("SELECT 1 FROM MapAreas WHERE name = ?", (name,)).fetchone():
                continue
            aid = conn.execute("INSERT INTO MapAreas (name, north, south, east, west, detail, status, size_bytes, "
                               "added_timestamp) VALUES (?, ?, ?, ?, ?, ?, 'ready', ?, ?)",
                               (name, n, s, e, w, detail, size, utc_now())).lastrowid
            record_change(ctx, conn, "place", f"map_area:{aid}", "map_area", None, {"name": name, "found_on_disk": True})
    runtime.db().write(write)


def _shape(r: sqlite3.Row) -> MapArea:
    status = STATUS[r["status"]]
    size = _size(_files.area_file(r["name"])) if status == "downloaded" else None
    return {"area_id": str(r["id"]), "name": r["name"], "status": status,  # type: ignore[typeddict-item]
            "size_bytes": size if size is not None else r["size_bytes"], "automatic": r["detail"] == "auto",
            "job_id": r["job_id"] if status == "downloading" else None, "max_zoom": _max_zoom(r["name"])}


def _max_zoom(name: str) -> int:
    try:
        return int(json.loads(_manifest(name).read_text(encoding="utf-8")).get("max_zoom") or _files.AREA_MAX_ZOOM)
    except (OSError, ValueError, TypeError, AttributeError):
        return _files.AREA_MAX_ZOOM


def listed(ctx: RequestContext, cursor: str | None, page_size: int | None) -> Page[MapArea]:
    _adopt(ctx)
    size = _size(_files.maps_folder() / _files.WORLD)
    world: MapArea = {"area_id": WORLD_ID, "name": WORLD_NAME, "status": "built_in" if size else "missing",
                      "size_bytes": size or 0, "automatic": False, "job_id": None,
                      "max_zoom": _world_zoom() if size else 0}
    rows = sorted(runtime.db().query("SELECT * FROM MapAreas"), key=lambda r: [r["name"].lower(), r["id"]])
    items = [world, *(_shape(r) for r in rows)]
    return _common.page(items, lambda a: [a["area_id"] != WORLD_ID, a["name"].lower(), a["area_id"]],
                        cursor, page_size)


def _world_zoom() -> int:
    from core.places import _world
    return int(_world.info().get("max_zoom", _files.WORLD_MAX_ZOOM))


def start(ctx: RequestContext, name: Any, bounds: Any) -> int:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "an area needs a name")
    name = name.strip()
    s, w, n, e = _common.check_bounds(bounds)
    if w > e:
        raise invalid("bounds", "an area to download cannot cross the date line; add one each side")

    def write(conn: sqlite3.Connection) -> int:
        taken = {_files.slug(r[0]) for r in conn.execute("SELECT name FROM MapAreas")} | {_files.slug(WORLD_NAME)}
        if _files.slug(name) in taken:
            raise ServiceError(ErrorCode.CONFLICT, f"an area named {name} exists", {"name": name})
        aid = int(conn.execute("INSERT INTO MapAreas (name, north, south, east, west, detail, status, added_timestamp) "
                               "VALUES (?, ?, ?, ?, ?, 'manual', 'downloading', ?)",
                               (name, n, s, e, w, utc_now())).lastrowid)
        record_change(ctx, conn, "place", f"map_area:{aid}", "map_area", None, {"name": name, "bounds": bounds})
        return aid
    aid = runtime.db().write(write)
    job_id = runtime.jobs().submit(ctx, JOB_TYPE, {"area_id": aid})
    runtime.db().write(lambda conn: conn.execute("UPDATE MapAreas SET job_id = ? WHERE id = ? AND status = "
                                                 "'downloading'", (job_id, aid)))
    return job_id


def download(job: JobHandle) -> dict[str, Any]:
    """The job: extract the area from the map source into a .part file, then move it into place."""
    db = runtime.db()
    area = db.query_one("SELECT * FROM MapAreas WHERE id = ?", (job.params["area_id"],))
    if area is None:
        raise not_found("map area", job.params["area_id"])
    target = _files.area_file(area["name"])
    part = target.with_name(target.name + ".part")
    try:
        command = [_files.pmtiles_command(), "extract", _files.map_source(), str(part),
                   f"--bbox={area['west']},{area['south']},{area['east']},{area['north']}",
                   f"--maxzoom={_files.AREA_MAX_ZOOM}", "-q"]
        target.parent.mkdir(parents=True, exist_ok=True)
        job.progress(0, 1, f"Downloading the map of {area['name']}")
        with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) as proc:
            while proc.poll() is None:
                if job.should_stop():
                    proc.terminate()
                    proc.wait()
                    part.unlink(missing_ok=True)
                    _finish(area["id"], "failed", 0)
                    return {"area_id": str(area["id"]), "downloaded": False}
                time.sleep(0.2)
            problem = (proc.stderr.read() if proc.stderr else "").strip()
        if proc.returncode != 0 or not part.is_file():
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the map of {area['name']} could not be downloaded: "
                               f"{problem.splitlines()[-1] if problem else proc.returncode}", {"area": area["name"]})
    except (ServiceError, OSError) as exc:
        part.unlink(missing_ok=True)
        _finish(area["id"], "failed", 0)
        if isinstance(exc, ServiceError):
            raise
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the map of {area['name']} could not be saved: {exc}",
                           {"area": area["name"]}) from None
    os.replace(part, target)
    size = target.stat().st_size
    target.with_suffix(".json").write_text(json.dumps({
        "name": area["name"], "automatic": area["detail"] == "auto", "max_zoom": _files.AREA_MAX_ZOOM,
        "bounds": {"south": area["south"], "west": area["west"], "north": area["north"], "east": area["east"]},
        "downloaded": utc_now()}, indent=1), encoding="utf-8")
    _finish(area["id"], "ready", size)
    job.progress(1, 1, f"The map of {area['name']} is downloaded")
    return {"area_id": str(area["id"]), "size_bytes": size}


def _finish(aid: int, status: str, size: int) -> None:
    runtime.db().write(lambda conn: conn.execute("UPDATE MapAreas SET status = ?, size_bytes = ? WHERE id = ?",
                                                 (status, size, aid)))


def delete(ctx: RequestContext, area_id: Any) -> None:
    if area_id == WORLD_ID:
        raise ServiceError(ErrorCode.CONFLICT, "the built-in world map is always kept", {"area_id": area_id})
    row = runtime.db().query_one("SELECT * FROM MapAreas WHERE id = ?", (area_id,)) \
        if isinstance(area_id, str) and area_id.isdigit() else None
    if row is None:
        raise not_found("map area", area_id)
    if STATUS[row["status"]] == "downloading":
        raise ServiceError(ErrorCode.CONFLICT, "the area is still downloading", {"area_id": area_id})

    def write(conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM MapAreas WHERE id = ?", (row["id"],))
        record_change(ctx, conn, "place", f"map_area:{row['id']}", "map_area", {"name": row["name"]}, None)
    runtime.db().write(write)
    for path in (_files.area_file(row["name"]), _manifest(row["name"])):
        path.unlink(missing_ok=True)


def map_data() -> MapData:
    """Which of the files the map needs are on this computer (CC-087)."""
    try:
        _files.pmtiles_command()
        can_add = True
    except ServiceError:
        can_add = False
    fonts = _files.maps_folder() / "fonts"
    return {"world_map": bool(_size(_files.maps_folder() / _files.WORLD)),
            "place_names": bool(_size(_files.geonames_folder() / "cities1000.txt")),
            "map_labels": fonts.is_dir() and any(fonts.glob("*/*.pbf")),
            "can_add_areas": can_add}
