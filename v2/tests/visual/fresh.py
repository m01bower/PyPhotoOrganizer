"""A fresh library for the non-board scenes: an empty database, or one real import of made-up photos.

What: build(folder) makes a new database (core.db.create_database), imports a card of made-up
photos through the real import with every module real (tests/real_import.py), then stops that
engine. The photos are drawn by tests/visual/scenes.py and carry camera dates over several
years, cameras and, for most, GPS; a few have weak dates (a date only in the file name, or none
at all), a few are byte-for-byte copies and two are the same shot saved smaller (similar). None
has a rating, tag or album, and there are no saved filters but the system ones the database
starts with. It also writes a second card (folder/card2, not imported): new photos and three
the first card already had, for importing a second time.
build(folder, imported=False) is the very first start: a new database with no archive disk and
no photos, as the desktop app makes it.
Why: the operator starts from an empty database, then an archive of imported photos with no
albums, no saved filters and no marks of their own; the boards' sample library never shows that.
Outcome: the database path and the environment the engine must run with (machine ID, thumbnail
cache and maps under folder), as library.build gives.
"""
from __future__ import annotations

import os
import random
import shutil
from pathlib import Path

from tests.visual import scenes
from tests.visual.library import WORLD_MAP_ENV, _world_map, environment

PLACES = {"tuscany": (43.32, 11.33), "town": (43.77, 11.25), "canal": (45.44, 12.33), "sea": (36.75, -3.87)}
CAMERAS = [("Canon", "EOS 80D"), ("Apple", "iPhone 12"), ("FUJIFILM", "X-T3")]
COUNT = 60
WEAK = ["20210714_183022.jpg", "2020-03-08 park.jpg", "scan0001.jpg", "photo.jpg"]
"""Weak dates: two with a date only in the file name, two with no date at all (file time only)."""
COPIES = {"IMG_4101 (1).JPG": "IMG_4101.JPG", "IMG_4102 copy.JPG": "IMG_4102.JPG", "IMG_4110-2.JPG": "IMG_4110.JPG"}
SIMILAR = {"IMG_4105_small.JPG": "IMG_4105.JPG", "IMG_4108_small.JPG": "IMG_4108.JPG"}
SECOND = 12
"""Photos on the second card that are new (it also holds three of the first card's)."""


class _Painter:
    """photo_factory draws with scenes.paint while in use: each file name gets its place's look."""

    def __init__(self) -> None:
        self.kinds: dict[str, str] = {}
        self.grain: set[str] = set()     # files drawn with film grain (a scan or an old file is never tiny)

    def __enter__(self) -> "_Painter":
        from tests import photo_factory
        self._real = photo_factory._pixels
        photo_factory._pixels = self._paint
        return self

    def _paint(self, size, seed, colour):  # type: ignore[no-untyped-def]
        img = scenes.paint(self.kinds.get(seed, "tuscany"), seed, size)
        if seed in self.grain:
            from PIL import Image
            noise = Image.effect_noise(size, 40).convert("RGB")
            img = Image.blend(img, noise, 0.15)
        return img

    def __exit__(self, *exc: object) -> None:
        from tests import photo_factory
        photo_factory._pixels = self._real


def _card(card: Path) -> None:
    """The first card: COUNT camera photos over 2018 to 2024 (trips with GPS, everyday shots without),
    the weak-dated ones, the copies and the similar ones."""
    from tests import photo_factory
    r = random.Random("fresh-albums")
    kinds = list(PLACES)
    with _Painter() as p:
        for i in range(COUNT):
            kind = kinds[i % len(kinds)]
            year = 2018 + i % 7
            month, day, hour = 1 + (i * 5) % 12, 1 + (i * 11) % 27, 8 + i % 11
            name = f"IMG_{4100 + i:04d}.JPG"
            p.kinds[name] = kind
            gps = PLACES[kind] if i % 3 else None
            if gps:
                gps = (gps[0] + r.uniform(-0.02, 0.02), gps[1] + r.uniform(-0.02, 0.02))
            photo_factory.make_photo(card / name, taken=f"{year}-{month:02d}-{day:02d} {hour:02d}:{i % 60:02d}:00",
                                     camera=CAMERAS[i % len(CAMERAS)], size=(480, 360), gps=gps)
        for j, name in enumerate(WEAK):
            p.kinds[name] = kinds[j % len(kinds)]
            p.grain.add(name)
            photo_factory.make_photo(card / name, taken=None, camera=None if j >= 2 else CAMERAS[1], size=(960, 720),
                                     file_time=f"2023-0{j + 1}-15 12:00:00")
        for name, of in SIMILAR.items():       # the same picture saved smaller: similar, not a copy
            p.kinds[name] = p.kinds[of]
            i = int(of[4:8]) - 4100
            photo_factory.make_photo(card / name, seed=of, taken=f"{2018 + i % 7}-{1 + (i * 5) % 12:02d}-{1 + (i * 11) % 27:02d} "
                                     f"{8 + i % 11:02d}:{i % 60:02d}:01", camera=CAMERAS[i % len(CAMERAS)], size=(360, 270))
    for name, of in COPIES.items():
        shutil.copy2(card / of, card / name)


def _second_card(card: Path, first: Path) -> None:
    """The second card: SECOND new photos from 2025 and three photos the first card had."""
    from tests import photo_factory
    with _Painter() as p:
        for i in range(SECOND):
            name = f"IMG_{5200 + i:04d}.JPG"
            p.kinds[name] = list(PLACES)[i % len(PLACES)]
            photo_factory.make_photo(card / name, taken=f"2025-{4 + i % 3:02d}-{2 + i:02d} 1{i % 10}:00:00",
                                     camera=CAMERAS[1], size=(480, 360), gps=PLACES[p.kinds[name]] if i % 2 else None)
    for name in ("IMG_4100.JPG", "IMG_4103.JPG", "IMG_4107.JPG"):
        shutil.copy2(first / name, card / name)


def build(folder: Path, imported: bool = True) -> tuple[Path, dict[str, str]]:
    """Build everything under folder (which must be empty); returns (database path, engine environment)."""
    env = environment(folder)
    os.environ.update(env)
    world = os.environ.get(WORLD_MAP_ENV)
    if world and Path(world).is_file():
        (folder / "maps").mkdir(parents=True, exist_ok=True)
        _world_map(Path(world).resolve(), folder / "maps")
        names = Path(world).resolve().parent / "geonames"
        if names.is_dir():                     # place names, so the import names the towns its GPS photos are in
            (folder / "maps" / "geonames").symlink_to(names)
    if not imported:                           # the desktop app's first start: a new database, nothing else
        from core.db import create_database
        (folder / "run").mkdir(parents=True, exist_ok=True)
        create_database(folder / "run" / "real.db").close()
        return folder / "run" / "real.db", env
    from core.contracts.context import RequestContext
    from core.shared import runtime
    from tests import real_import
    db = real_import.start(folder / "run")
    try:
        card = folder / "card"
        _card(card)
        _second_card(folder / "card2", card)
        real_import.run(RequestContext.new("fresh"), card)
        made = db.query_one("SELECT (SELECT COUNT(*) FROM Albums), (SELECT COUNT(*) FROM SavedQueries WHERE is_system = 0)")
        if tuple(made) != (0, 0):   # a folder of folders would get a folder-tree album: the card is flat
            raise RuntimeError(f"the fresh library has {made[0]} albums and {made[1]} saved filters of its own; it must have none")
    finally:
        runtime.stop_engine()
        db.close()
    return folder / "run" / "real.db", env
