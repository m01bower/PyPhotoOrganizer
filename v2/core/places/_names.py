"""The offline place-name lookup (GeoNames data in the maps folder).

What: countries, regions (first-level divisions) and cities with at least 1,000 people, read
once per process from cities1000.txt, admin1CodesASCII.txt and countryInfo.txt; reverse lookup
(the place of a position), the middle of a named place (where an area-only position is drawn),
and name search.
Why: place names come from an offline lookup, in milliseconds, with nothing sent anywhere
(Spec 3, Map view); area-only positions have no coordinates of their own.
Outcome: a country's or region's middle is the population-weighted middle of its towns. With
no GeoNames data on this machine every lookup finds nothing and the callers fall back to the
names already on the operator's positions.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

from core.places import _files
from core.places._common import distance_m

NEAR_CITY_M = 25_000          # a position this close to a town is in that town
WORD_MIN_POPULATION = 15_000  # a single word names a town only when the town is this big (or already known)


@dataclass(frozen=True)
class Place:
    level: str                # country, region, city
    country: str
    region: str | None
    city: str | None
    latitude: float
    longitude: float
    population: int

    @property
    def name(self) -> str:
        return self.city or self.region or self.country

    @property
    def key(self) -> tuple[str, str, str | None, str | None]:
        return self.level, self.country, self.region, self.city


@dataclass
class Gazetteer:
    places: list[Place] = field(default_factory=list)
    by_name: dict[str, list[Place]] = field(default_factory=dict)
    by_key: dict[tuple[str, str, str | None, str | None], Place] = field(default_factory=dict)
    grid: dict[tuple[int, int], list[Place]] = field(default_factory=dict)


_lock = threading.Lock()
_loaded: dict[tuple[str, float], Gazetteer] = {}


def gazetteer() -> Gazetteer:
    folder = _files.geonames_folder()
    cities = folder / "cities1000.txt"
    try:
        stamp = cities.stat().st_mtime
    except OSError:
        return Gazetteer()
    with _lock:
        key = (str(folder), stamp)
        if key not in _loaded:
            _loaded.clear()
            _loaded[key] = _load(folder)
        return _loaded[key]


def _rows(path: Path) -> list[list[str]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    return [line.split("\t") for line in text.splitlines() if line and not line.startswith("#")]


def _load(folder: Path) -> Gazetteer:
    countries = {r[0]: r[4] for r in _rows(folder / "countryInfo.txt") if len(r) > 4}
    regions = {r[0]: r[1] for r in _rows(folder / "admin1CodesASCII.txt") if len(r) > 1}
    g = Gazetteer()
    sums: dict[tuple[str, str, str | None, str | None], list[float]] = {}
    for r in _rows(folder / "cities1000.txt"):
        if len(r) < 15 or r[8] not in countries:
            continue
        country, region = countries[r[8]], regions.get(f"{r[8]}.{r[10]}")
        lat, lon, people = float(r[4]), float(r[5]), int(r[14] or 0)
        city = Place("city", country, region, r[1], lat, lon, people)
        _add(g, city, {r[1], r[2]})
        g.grid.setdefault((int(lat // 1), int(lon // 1)), []).append(city)
        weight = max(people, 1)
        for key in (("country", country, None, None), ("region", country, region, None)):
            if key[0] == "region" and region is None:
                continue
            s = sums.setdefault(key, [0.0, 0.0, 0.0, 0.0])
            s[0] += lat * weight
            s[1] += lon * weight
            s[2] += weight
            s[3] += people
    for (level, country, region, _), (la, lo, w, people) in sums.items():
        _add(g, Place(level, country, region, None, la / w, lo / w, int(people)), {region or country})
    return g


def _add(g: Gazetteer, p: Place, names: set[str]) -> None:
    g.places.append(p)
    g.by_key.setdefault(p.key, p)
    for n in names:
        if n:
            g.by_name.setdefault(n.lower(), []).append(p)


def reverse(lat: float, lon: float) -> tuple[str | None, str | None, str | None]:
    """(country, region, city) of a position: the nearest town within about 1 degree; the city only
    when the town is within NEAR_CITY_M."""
    g = gazetteer()
    cy, cx = int(lat // 1), int(lon // 1)
    best: tuple[float, Place] | None = None
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            for p in g.grid.get((cy + dy, (cx + dx + 180) % 360 - 180), ()):
                d = distance_m(lat, lon, p.latitude, p.longitude)
                if best is None or d < best[0]:
                    best = (d, p)
    if best is None:
        return None, None, None
    d, p = best
    return p.country, p.region, p.city if d <= NEAR_CITY_M else None


def middle(country: str | None, region: str | None, city: str | None) -> tuple[float, float] | None:
    """Where a named place is drawn: the town, else its region, else its country."""
    g = gazetteer()
    if not country:
        return None
    for key in (("city", country, region, city), ("region", country, region, None), ("country", country, None, None)):
        if key[0] == "city" and not city or key[0] == "region" and not region:
            continue
        p = g.by_key.get(key)  # type: ignore[arg-type]
        if p is None and key[0] == "city":   # a town named without its region
            p = next((q for q in g.by_name.get(city.lower(), []) if q.level == "city" and q.country == country), None)  # type: ignore[union-attr]
        if p is not None:
            return p.latitude, p.longitude
    return None


def search(text: str) -> list[Place]:
    """Places whose name starts with or contains the text (lower case)."""
    g = gazetteer()
    seen: set[tuple[str, str, str | None, str | None]] = set()
    out = []
    for name, found in g.by_name.items():
        if text in name:
            for p in found:
                if p.key not in seen:
                    seen.add(p.key)
                    out.append(p)
    return out


def candidates(word: str, known: set[str]) -> list[Place]:
    """Every place a single word or phrase may name, for an area-only suggestion: countries, regions, and
    towns that are big or already among the operator's places. Biggest first. More than one means the
    word is ambiguous ("Salem"): the caller picks by the photo's surroundings, never by size alone (CC-093)."""
    found = [p for p in gazetteer().by_name.get(word.lower(), [])
             if p.level != "city" or p.population >= WORD_MIN_POPULATION or word.lower() in known]
    seen: set[tuple[str, str, str | None, str | None]] = set()
    out = []
    for p in sorted(found, key=lambda p: (p.level != "country", p.level != "region", -p.population)):
        if p.key not in seen:
            seen.add(p.key)
            out.append(p)
    return out
