"""The map data on this machine: where it lives and where new detail comes from.

What: the maps folder in this machine's settings folder (the one that holds its machine ID,
D-10, as the depth model, D-38), holding
  world.pmtiles                  the world map, downloaded at first open (zoom 0 to 8, more levels up to 10 when
                                 asked; world.pmtiles.json says which build and zoom; CC-099, core/places/_world.py)
  areas/<slug>.pmtiles + .json   street-level areas (zoom up to 15) and what they are
  fonts/<font>/<range>.pbf       the label glyphs the map draws with
  geonames/                      the offline place names (cities1000.txt, admin1CodesASCII.txt,
                                 countryInfo.txt from GeoNames)
Why: map files are per machine (a few GB on the laptop), never in the shared database or the
archive; the map is read from these files with no map server, account or fee (Spec 3, Map files).
Outcome: one place says where each file is; the web layer serves only files inside this folder.

Street-level detail is cut from the full Protomaps world build with the `pmtiles` command
(go-pmtiles), which fetches only the pieces of the area. Where it is cut from: the
PYPHOTO_MAP_SOURCE environment variable, else the first line of maps/source.txt, else the
newest Protomaps daily build. Under pytest the newest daily build is refused, so tests never
download (they point maps/source.txt at a small local file).
"""
from __future__ import annotations

import os
import re
import shutil
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.contracts.errors import ErrorCode, ServiceError
from core.shared import storage

SOURCE_ENV = "PYPHOTO_MAP_SOURCE"
CLI_ENV = "PYPHOTO_PMTILES"
DAILY_BUILD = "https://build.protomaps.com/{day}.pmtiles"
WORLD = "world.pmtiles"
WORLD_MAX_ZOOM = 10
AREA_MAX_ZOOM = 15
_SLUG = re.compile(r"[^a-z0-9]+")


def settings_folder() -> Path:
    return Path(os.environ.get(storage.MACHINE_ID_ENV) or storage.app_settings_dir() / "machine_id").parent


def maps_folder() -> Path:
    return settings_folder() / "maps"


def areas_folder() -> Path:
    return maps_folder() / "areas"


def geonames_folder() -> Path:
    return maps_folder() / "geonames"


def slug(name: str) -> str:
    return _SLUG.sub("-", name.lower()).strip("-") or "area"


def area_file(name: str) -> Path:
    return areas_folder() / f"{slug(name)}.pmtiles"


def served_file(relative: str) -> Path | None:
    """A file of the maps folder for the map screen (pmtiles and glyphs only), or None."""
    root = maps_folder().resolve()
    try:
        path = (root / relative).resolve()
        path.relative_to(root)
    except (ValueError, OSError):
        return None
    if path.suffix not in (".pmtiles", ".pbf") or not path.is_file():
        return None
    return path


def pmtiles_command() -> str:
    """The go-pmtiles command, or PRECONDITION_FAILED when it is not on this machine."""
    for found in (os.environ.get(CLI_ENV), shutil.which("pmtiles"), str(Path.home() / ".local" / "bin" / "pmtiles")):
        if found and Path(found).is_file() and os.access(found, os.X_OK):
            return found
    raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the pmtiles command (go-pmtiles) is not installed",
                       {"tool": "pmtiles"})


def map_source() -> str:
    """Where street-level detail is cut from: a local .pmtiles file or an https address."""
    chosen = os.environ.get(SOURCE_ENV)
    if not chosen:
        try:
            chosen = (maps_folder() / "source.txt").read_text(encoding="utf-8").strip().splitlines()[0].strip()
        except (OSError, IndexError):
            chosen = ""
    if chosen:
        return chosen
    if "PYTEST_CURRENT_TEST" in os.environ:          # a guard: tests never download real map data
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"tests must set {SOURCE_ENV} or maps/source.txt", {})
    return newest_daily_build()


def newest_daily_build() -> str:
    """The newest Protomaps daily build that answers (they are kept for a few days)."""
    today = datetime.now(timezone.utc).date()
    for back in range(7):
        url = DAILY_BUILD.format(day=(today - timedelta(days=back)).strftime("%Y%m%d"))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=20):  # noqa: S310
                return url
        except OSError:
            continue
    raise ServiceError(ErrorCode.EXTERNAL_FAILED, "no Protomaps daily build could be reached", {})
