"""The map files the web layer serves to the map screen (engine-internal, not a contract function).

MapLibre reads the map straight from the .pmtiles files with HTTP range requests, and its label
glyphs as .pbf files, so the web layer serves them from this machine's maps folder:
  /maps/world.pmtiles               the built-in world map
  /maps/area/<area_id>.pmtiles      a downloaded area (area_id from list_map_areas)
  /maps/fonts/<font>/<range>.pbf    label glyphs
Nothing outside the maps folder is ever served, and nothing while map_places is off.
"""
from __future__ import annotations

import re
from pathlib import Path

from core.places import _files
from core.shared import runtime
from core.shared.features import is_on

_AREA = re.compile(r"area/(\d+)\.pmtiles")


def served_file(relative: str) -> Path | None:
    """The file for an address below /maps/, or None (not found)."""
    if not is_on(runtime.db(), "map_places"):
        return None
    m = _AREA.fullmatch(relative)
    if m:
        row = runtime.db().query_one("SELECT name FROM MapAreas WHERE id = ? AND status = 'ready'", (int(m[1]),))
        path = _files.area_file(row["name"]) if row else None
        return path if path is not None and path.is_file() else None
    return _files.served_file(relative)
