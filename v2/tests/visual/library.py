"""The library the board screenshots are taken on: the sample library, with pictures that look like photos.

What: build(folder) makes a fresh database and archive under folder from tests/sample_library.py
(the same 48 photos, IDs and state every real test run uses), then repaints every image file
with a made-up scene (tests/visual/scenes.py) of the same format, keeping its metadata, and adds
the extra state a board needs (extras()). Everything is deterministic.
Why: a board is compared with a screenshot of the real app; the grid must hold pictures, and
the screens must have something to show (issues, waiting imports, albums, the vault...).
Outcome: the database path and the environment the engine must run with (its machine ID,
thumbnail cache and map files all live in folder, never in this computer's own settings).
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

from PIL import Image

from tests.visual import scenes

SCALE = 3                                  # sample files are 160 x 120; 480 x 360 looks like a photo in a grid
WORLD_MAP_ENV = "PYPHOTO_BOARDS_WORLD_MAP"
"""A world.pmtiles to draw the map with; the repository has none (only a few tiles around Nerja)."""
FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".tif": "TIFF", ".tiff": "TIFF", ".heic": "HEIF"}


def environment(folder: Path) -> dict[str, str]:
    return {"PYPHOTO_MACHINE_ID_FILE": str(folder / "machine_id"),
            "PYPHOTO_THUMB_CACHE": str(folder / "thumbnails")}


def build(folder: Path) -> tuple[Path, dict[str, str]]:
    """Build everything under folder (which must be empty); returns (database path, engine environment)."""
    env = environment(folder)
    os.environ.update(env)                 # sample_library reads the machine ID from here
    from tests import sample_library
    template = sample_library.build_template(_mkdir(folder / "template"))
    run = _mkdir(folder / "run")
    db = sample_library.install(template, run, "library.db")
    db.close()
    shutil.rmtree(template)
    db_path = run / "library.db"
    with sqlite3.connect(db_path) as conn:
        repaint(conn, run / sample_library.FILES_NAME)
        extras(conn)
    world = os.environ.get(WORLD_MAP_ENV)
    if world and Path(world).is_file():
        _world_map(Path(world).resolve(), _mkdir(folder / "maps"))
    return db_path, env


def _world_map(world: Path, maps: Path) -> None:
    """Put the world map, and the label fonts beside it, in the test maps folder.

    The engine serves only files whose real path is inside the maps folder, so a symlink to the
    world map is refused: it is hard-linked (no copy, nothing written to it), or symlinked when it
    is on another disk (the map then has no base). The fonts (a few MB) are copied.
    """
    try:
        os.link(world, maps / "world.pmtiles")
    except OSError:
        (maps / "world.pmtiles").symlink_to(world)
    if (world.parent / "fonts").is_dir():
        shutil.copytree(world.parent / "fonts", maps / "fonts")


def _mkdir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


# -- pictures ---------------------------------------------------------------------------------

def _kind_of(photo_id: int) -> str:
    from core.shared import fakes
    p = fakes.library().photos.get(photo_id) if isinstance(fakes.library().photos, dict) else None
    if 19 <= photo_id <= 32:
        return "underwater"                # the dives of the underwater sample (dive-1, dive-2)
    if 33 <= photo_id <= 42:
        return "scan"
    if p is not None and p.place:
        return "town" if p.place[-1] == "Florence" else "tuscany"
    return ("sea", "canal", "tuscany", "town")[photo_id % 4]


def _key(path: Path) -> tuple[int, ...] | None:
    """The sample file's base colour: files made from the same seed (copies of one photo) share it."""
    try:
        with Image.open(path) as im:
            px = im.convert("RGB").getpixel((1, 1))
    except Exception:
        return None
    return tuple(v // 24 for v in px)     # type: ignore[union-attr]


def repaint(conn: sqlite3.Connection, files: Path) -> None:
    from tests.sample_library import LOCATIONS
    where = {rid: files / sub for rid, sub in LOCATIONS.items()}
    owner: dict[Path, int] = {}
    for rid, rel, pid in conn.execute("SELECT root_id, relative_path, photo_id FROM UniquePhotos"):
        if rid in where and rel:
            owner[where[rid] / rel] = pid
    for rid, rel, pid, sid in conn.execute("SELECT source_root_id, source_relative_path, photo_id, id FROM ImportStaging "
                                           "UNION ALL SELECT staging_root_id, staging_relative_path, photo_id, id "
                                           "FROM ImportStaging"):
        if rid in where and rel:
            owner.setdefault(where[rid] / rel, pid if pid is not None else 100000 + sid)
    rep: dict[int, tuple[int, int]] = {}  # photo -> (photo whose scene it shares, how far off)
    groups: dict[int, tuple[str, list[tuple[int, int]]]] = {}
    for gid, kind, pid, bits in conn.execute("SELECT m.group_id, g.kind, m.photo_id, m.closeness_bits "
                                             "FROM SimilarGroupMembers m JOIN SimilarGroups g ON g.id = m.group_id "
                                             "ORDER BY g.kind, m.group_id, m.photo_id"):
        groups.setdefault(gid, (kind, []))[1].append((pid, bits))
    for kind, members in groups.values():  # duplicates first: copies of one picture look the same
        first = min(rep.get(p, (p, 0))[0] for p, _ in members)
        for i, (p, bits) in enumerate(members):
            same = kind == "duplicate" or p == first
            rep.setdefault(p, (first, 0 if same else 2 + min(bits, 6) + i))

    images = [p for p in sorted(files.rglob("*")) if p.suffix.lower() in FORMATS and "favicon" not in p.name]
    by_key = {_key(p): owner[p] for p in images if p in owner}
    jobs: list[tuple[Path, Path]] = []
    for path in images:
        pid = owner.get(path) or by_key.get(_key(path))
        base, off = rep.get(pid, (pid, 0)) if pid else (None, 0)
        seed = f"photo-{base}" if base else hashlib.sha256(path.name.encode()).hexdigest()
        kind = _kind_of(base) if base else scenes.KINDS[int(seed[:4], 16) % 4]
        with Image.open(path) as im:
            w, h = im.size
        pic = scenes.vary(scenes.paint(kind, seed, (w * SCALE, h * SCALE)), off, f"{seed}-{pid}")
        old = path.with_name(path.name + ".orig")
        stat = path.stat()
        path.rename(old)
        fmt = FORMATS[path.suffix.lower()]
        pic.save(path, fmt, **({"quality": 88} if fmt in ("JPEG", "HEIF") else {}))
        os.chmod(path, stat.st_mode)
        jobs.append((old, path))
    _copy_tags(jobs)
    for old, new in jobs:
        st = old.stat()
        os.utime(new, (st.st_atime, st.st_mtime))
        old.chmod(0o644)
        old.unlink()


def _copy_tags(jobs: list[tuple[Path, Path]]) -> None:
    """Carry every tag of the old file over to its new pixels: one ExifTool run for all files."""
    from core.shared import exiftool
    tool = exiftool.executable()
    if not tool or not jobs:
        return
    args: list[str] = []
    for old, new in jobs:
        new.chmod(0o644)                   # read-only files (photo 6) get their mode back below
        args += ["-TagsFromFile", str(old), "-all:all", "-overwrite_original", "-q", "-q", str(new), "-execute"]
    argfile = jobs[0][1].parent / "exiftool-args.txt"
    argfile.write_text("\n".join(args) + "\n", encoding="utf-8")
    try:
        subprocess.run([tool, "-@", str(argfile)], check=False, capture_output=True, timeout=120)
    finally:
        argfile.unlink()
    for old, new in jobs:
        if not os.access(old, os.W_OK):
            new.chmod(0o444)


# -- extra state for the boards ------------------------------------------------------------------

def extras(conn: sqlite3.Connection) -> None:
    """State the sample library lacks that a board needs: each tests/visual/state_*.py module's add(conn)."""
    import importlib
    for module in sorted(Path(__file__).parent.glob("state_*.py")):
        importlib.import_module(f"tests.visual.{module.stem}").add(conn)
