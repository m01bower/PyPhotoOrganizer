"""A fresh library for the non-board scenes: an empty database and a real import of made-up photos.

What: build(folder) makes a new database (core.db.create_database), imports a card of made-up
photos through the real import with every module real (tests/real_import.py), then stops that
engine. The photos are drawn by tests/visual/scenes.py and carry camera dates over several
years, cameras and, for some, GPS; none has a rating, tag or album, and there are no saved
filters but the system ones the database starts with.
Why: the operator starts from an archive of imported photos with no albums and no saved filters
of their own; the boards' sample library never shows that start.
Outcome: the database path and the environment the engine must run with (machine ID and
thumbnail cache under folder), as library.build gives.
"""
from __future__ import annotations

import os
import random
from pathlib import Path

from tests.visual import scenes
from tests.visual.library import environment

PLACES = {"tuscany": (43.32, 11.33), "town": (43.77, 11.25), "canal": (45.44, 12.33), "sea": (36.75, -3.87)}
CAMERAS = [("Canon", "EOS 80D"), ("Apple", "iPhone 12"), ("FUJIFILM", "X-T3")]
COUNT = 60


def _card(card: Path) -> None:
    """COUNT made-up photos over 2018 to 2024 in one folder, as a camera card holds them: a few trips
    (with GPS) and everyday shots (without)."""
    from tests import photo_factory
    r = random.Random("fresh-albums")
    kinds = list(PLACES)
    painted: dict[str, str] = {}

    def pixels(size, seed, colour):  # type: ignore[no-untyped-def]
        return scenes.paint(painted.get(seed, "tuscany"), seed, (480, 360))
    real = photo_factory._pixels
    photo_factory._pixels = pixels
    try:
        for i in range(COUNT):
            kind = kinds[i % len(kinds)]
            year = 2018 + i % 7
            month, day, hour = 1 + (i * 5) % 12, 1 + (i * 11) % 27, 8 + i % 11
            name = f"IMG_{4100 + i:04d}.JPG"
            painted[name] = kind
            gps = PLACES[kind] if i % 3 else None
            if gps:
                gps = (gps[0] + r.uniform(-0.02, 0.02), gps[1] + r.uniform(-0.02, 0.02))
            photo_factory.make_photo(card / name, taken=f"{year}-{month:02d}-{day:02d} {hour:02d}:{i % 60:02d}:00",
                                     camera=CAMERAS[i % len(CAMERAS)], size=(480, 360), gps=gps)
    finally:
        photo_factory._pixels = real


def build(folder: Path) -> tuple[Path, dict[str, str]]:
    """Build everything under folder (which must be empty); returns (database path, engine environment)."""
    env = environment(folder)
    os.environ.update(env)
    from core.contracts.context import RequestContext
    from core.shared import runtime
    from tests import real_import
    db = real_import.start(folder / "run")
    try:
        card = folder / "card"
        _card(card)
        real_import.run(RequestContext.new("fresh"), card)
        made = db.query_one("SELECT (SELECT COUNT(*) FROM Albums), (SELECT COUNT(*) FROM SavedQueries WHERE is_system = 0)")
        if tuple(made) != (0, 0):   # a folder of folders would get a folder-tree album: the card is flat
            raise RuntimeError(f"the fresh library has {made[0]} albums and {made[1]} saved filters of its own; it must have none")
    finally:
        runtime.stop_engine()
        db.close()
    return folder / "run" / "real.db", env
