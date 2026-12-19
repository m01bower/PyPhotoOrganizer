"""State for the import-outcomes scene: three saved sources on the fresh library, made up.

What: outcomes adds, through the real import service, "Trip duplicates" (ten photos the first card
already brought in, copied), "Empty folder" (nothing in it) and "Old drive" (the first card's photos
copied 6 times under other names: enough files for Stop to meet the import while it reads them).
Nothing is imported here; the scene's scripts tick one source at a time and import it.
Why: an import with nothing new must say so (never silent), and Stop must end it within seconds.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from core.contracts.context import RequestContext
from core.db.connection import open_database
from core.shared import fakes, runtime


def outcomes(db_path: Path, folder: Path) -> None:
    from core.imports import service as imports
    card = folder / "card"
    photos = sorted(p for p in card.iterdir() if p.suffix.upper() == ".JPG")
    dupes, empty, drive = folder / "Trip duplicates", folder / "Empty folder", folder / "Old drive"
    for d in (dupes, empty, drive):
        d.mkdir(parents=True, exist_ok=True)
    for p in photos[:10]:
        shutil.copy2(p, dupes / p.name)
    for n in range(6):
        for p in photos:
            shutil.copy2(p, drive / f"{p.stem}_{n}{p.suffix}")
    fakes.reset()
    db = open_database(db_path)
    runtime.start_engine(db, standins=set())
    try:
        ctx = RequestContext.new("scene")
        for d in (dupes, empty, drive):
            imports.add_import_source(ctx, str(d), name=d.name, kind="folder")
    finally:
        runtime.stop_engine()
        db.close()


def album_choice(db_path: Path, folder: Path) -> None:
    """Two saved sources for the album-choice scene (CC-064), made up: "Family events" (folders named for
    events and places) and "Old archive 2015" (year/month/day folders). Nothing is imported."""
    from core.imports import service as imports
    card = folder / "card"
    photos = sorted(p for p in card.iterdir() if p.suffix.upper() == ".JPG")
    events, dated = folder / "Family events", folder / "Old archive 2015"
    places = [events / "Tuscany 1982", events / "Grandma's 80th", events / "Christmas at Anna's" / "Morning"]
    days = [dated / "2015" / "06" / "12", dated / "2015" / "06" / "13", dated / "2015" / "07" / "04"]
    for n, p in enumerate(photos[:12]):
        for target in (places[n % 3], days[n % 3]):
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target / p.name)
    fakes.reset()
    db = open_database(db_path)
    runtime.start_engine(db, standins=set())
    try:
        ctx = RequestContext.new("scene")
        for d in (events, dated):
            imports.add_import_source(ctx, str(d), name=d.name, kind="folder")
    finally:
        runtime.stop_engine()
        db.close()


TREES = {
    "Xmas": ["2025", "2024", "2023"],
    "My Homes": ["Spain", "NH", "Boston", "Stockholm"],
    "Paintball": ["NH"],
}


def folder_trees(db_path: Path, folder: Path) -> None:
    """The folder-tree scene (CC-064), made up: three folder trees on a drive, Xmas › 2025, 2024, 2023,
    My Homes › Spain, NH, Boston, Stockholm and Paintball › NH, each imported with "Make an album from its
    folders" ticked, through the real import service. Each gets one album that opens as its tree, and its
    photos get path tags (Xmas|2025, My Homes|NH, Paintball|NH)."""
    from core.imports import service as imports
    from tests.photo_factory import make_photo
    drive = folder / "drive"
    n = 0
    for top, subs in TREES.items():
        for sub in subs:
            for k in range(3):
                n += 1
                colour = ((n * 53) % 200 + 40, (n * 97) % 200 + 40, (n * 31) % 200 + 40)
                make_photo(drive / top / sub / f"IMG_{n:04d}.jpg", taken=f"2023-{(n % 12) + 1:02d}-{(k * 7) + 3:02d} 10:00:00",
                           seed=f"tree{n}", colour=colour, size=(1200, 900))
    fakes.reset()
    db = open_database(db_path)
    runtime.start_engine(db, standins=set())
    try:
        ctx = RequestContext.new("scene")
        for top in TREES:
            rid = imports.add_import_source(ctx, str(drive / top), name=top, kind="folder")["root_id"]
            job = imports.start_import(ctx, {"sources": [{"root_id": rid, "make_album": True}]})
            state = runtime.jobs().wait(job, timeout=300)
            assert state == "succeeded", (top, state)
    finally:
        runtime.stop_engine()
        db.close()


OLD_TREE = {   # folder below the top -> photos in it (made up, the shape of an old family archive)
    "": 2,
    "1957": 0,
    "1957/(07) July": 4,
    "1957/(08) August": 3,
    "1958": 3,
    "1961": 2,
    "Disk 4 - 1961-1965": 3,
    "Disk 4 - 1961-1965/(05) May": 2,
}


def album_folders(db_path: Path, folder: Path) -> None:
    """The album-folders scene (CC-067), made up: one old archive tree "Family Pictures" › years › months,
    imported with "Make an album from its folders" ticked through the real import service; the album shows
    as Folders or List, and its tree opens in the album list and the Photos sidebar."""
    from core.imports import service as imports
    from tests.photo_factory import make_photo
    top = folder / "drive" / "Family Pictures"
    n = 0
    for sub, count in OLD_TREE.items():
        for k in range(count):
            n += 1
            colour = ((n * 53) % 200 + 40, (n * 97) % 200 + 40, (n * 31) % 200 + 40)
            make_photo((top / sub if sub else top) / f"scan_{n:03d}.jpg", taken=f"2023-{(n % 12) + 1:02d}-{k + 3:02d} 10:00:00",
                       seed=f"old{n}", colour=colour, size=(1200, 900))
    fakes.reset()
    db = open_database(db_path)
    runtime.start_engine(db, standins=set())
    try:
        ctx = RequestContext.new("scene")
        rid = imports.add_import_source(ctx, str(top), name="Family Pictures", kind="folder")["root_id"]
        job = imports.start_import(ctx, {"sources": [{"root_id": rid, "make_album": True}]})
        assert runtime.jobs().wait(job, timeout=300) == "succeeded"
    finally:
        runtime.stop_engine()
        db.close()
