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
