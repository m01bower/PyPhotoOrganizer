"""Fixtures for C1's own tests: real imports code, every other module from its stand-in,
an archive disk on this machine, and a camera folder made with tests/photo_factory.py."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.db import create_database
from core.db.connection import utc_now
from core.imports import service as imports
from core.shared import fakes, runtime, storage
from tests.photo_factory import make_photo, make_sidecar, make_video

CORE = Path(__file__).resolve().parents[3] / "core"
OTHER_MODULES = {p.name for p in CORE.iterdir() if (p / "service.py").exists() and p.name != "imports"}


def add_archive_root(db, folder: Path) -> int:  # type: ignore[no-untyped-def]
    folder.mkdir(parents=True, exist_ok=True)

    def write(conn):  # type: ignore[no-untyped-def]
        rid = conn.execute("INSERT INTO StorageRoots (kind, name, position, fill_limit_pct, created_timestamp) "
                           "VALUES ('archive', 'Archive', 1, 100, ?)", (utc_now(),)).lastrowid
        conn.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                     (rid, storage.machine_id(), str(folder)))
        return rid
    return db.write(write)


@pytest.fixture
def engine(tmp_path):
    fakes.reset()
    db = create_database(tmp_path / "c1.db")
    runtime.start_engine(db, standins=set(OTHER_MODULES))
    add_archive_root(db, tmp_path / "archive")
    yield db
    runtime.stop_engine()


@pytest.fixture
def card(tmp_path) -> Path:
    """A camera card: two photos with sidecars, a copy, a Takeout photo, a Picasa folder, a video,
    an unpaired sidecar, a skipped file, a hidden file and a folder to skip."""
    root = tmp_path / "Canon card"
    trip = root / "2019-06-14 Beach day"
    a = make_photo(trip / "IMG_0001.jpg", tags=["Places|Beach"], rating=3, title="Sea")
    make_sidecar(a, "xmp", **{"xmp:Rating": 4})
    make_photo(trip / "IMG_0002.jpg", taken="2019-06-14 11:00:00")
    make_photo(root / "Backup" / "IMG_0001.jpg", seed="IMG_0001.jpg", tags=["Places|Beach"], rating=3, title="Sea")
    takeout = root / "Takeout" / "Google Photos"
    b = make_photo(takeout / "PXL_20190614_120000000.jpg", taken=None, camera=None)
    make_sidecar(b, "takeout", favorited=True, description="Lunch")
    picasa = root / "Picasa" / "Wedding"
    c = make_photo(picasa / "DSC_0100.jpg")
    make_photo(picasa / "DSC_0101.jpg")
    make_sidecar(c, "picasa", star=True, keywords=["Family", "Party"])
    with (picasa / ".picasa.ini").open("a", encoding="utf-8") as f:
        f.write("[Picasa]\nname=Anna and Tom\ncategory=Events.Wedding\n")
    make_video(trip / "MVI_0003.mp4")
    (trip / "IMG_0999.xmp").write_text("<x:xmpmeta xmlns:x='adobe:ns:meta/'/>", encoding="utf-8")
    (trip / "Thumbs.db").write_bytes(b"\x00" * 64)
    (trip / ".DS_Store").write_bytes(b"\x00" * 16)
    make_photo(root / "@eaDir" / "SYNOPHOTO_THUMB.jpg")
    return root


@pytest.fixture
def source(engine, card, ctx) -> int:
    return imports.add_import_source(ctx, str(card), name="Canon card", kind="card")["root_id"]
