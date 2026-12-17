"""State for the backup scenes (CC-030): Settings › Backup on the fresh library, made with the real engine.

What: each function starts the engine with every module real on the scene's copy of the fresh
library, makes its state through the real backup service and real files, and stops it.
- share: a "home server" share (a folder under the scene's folder) and a box of made-up scans in
  the archive, so the first backup has enough to copy to be seen running at background speed.
- problem: backed up, then a photo of this computer damaged (one byte flipped, its modified time
  kept) and a second disk that was backed up taken away; backed up again until the backup sees
  both: damaged_here (with the backup's good copy to restore) and disk_not_found.
- refused: backed up, a copy of the database kept, a change made and backed up again, then the
  older copy put back as the library's database: the next backup is refused (older_database).
Why: the operator's states, with real causes; nothing is faked. Everything is made up, under
the scene's own temporary folder.
"""
from __future__ import annotations

import os
import random
import sqlite3
from pathlib import Path

from core.contracts.context import RequestContext
from core.db.connection import open_database
from core.shared import fakes, runtime

SHARE = "Home server/photos-backup"
"""The scene's backup folder (the folder picker answers with it: SCENES' pick_folder)."""


def _engine(db_path: Path):  # type: ignore[no-untyped-def]
    fakes.reset()
    db = open_database(db_path)
    runtime.start_engine(db, standins=set())
    return db


def _stop(db) -> None:  # type: ignore[no-untyped-def]
    from core.backup import _api
    runtime.stop_engine()
    for j in list(_api._journals.values()):    # the driver's engine opens the journal next
        j.close()
    _api._journals.clear()
    db.close()


def _archive(db) -> Path:  # type: ignore[no-untyped-def]
    row = db.query_one("SELECT l.path FROM RootLocations l JOIN StorageRoots r ON r.id = l.root_id "
                       "WHERE r.kind = 'archive' ORDER BY r.id LIMIT 1")
    return Path(row[0])


def _back_up(ctx: RequestContext) -> dict:
    from core.backup import service as backup
    from core.jobs import service as jobs
    job_id = backup.start_backup_now(ctx)
    runtime.jobs().wait(job_id, timeout=600)
    return jobs.get_job(ctx, job_id)


def _scans(archive: Path, count: int, size: int) -> None:
    """Made-up scans in the archive (files the database does not know: backed up all the same)."""
    box = archive / "Scans 1998"
    box.mkdir(parents=True, exist_ok=True)
    r = random.Random("backup-scans")
    for i in range(count):
        (box / f"scan{i + 1:04d}.tif").write_bytes(r.randbytes(size))


def share(db_path: Path, folder: Path) -> None:
    (folder / SHARE).mkdir(parents=True, exist_ok=True)
    db = _engine(db_path)
    try:
        _scans(_archive(db), 120, 4 * 1024 * 1024)
    finally:
        _stop(db)


def _chosen(ctx: RequestContext, folder: Path) -> None:
    from core.backup import service as backup
    (folder / SHARE).mkdir(parents=True, exist_ok=True)
    backup.set_backup_folder(ctx, str(folder / SHARE))
    backup.set_backup_settings(ctx, {"speed": "full"})


def problem(db_path: Path, folder: Path) -> None:
    from core.backup import service as backup
    from core.storage import service as storage
    db = _engine(db_path)
    try:
        ctx = RequestContext.new("scene")
        _chosen(ctx, folder)
        videos = folder / "Videos disk"
        videos.mkdir()
        for name in ("Birthday 2019.mp4", "Beach 2021.mp4"):
            (videos / name).write_bytes(random.Random(name).randbytes(300_000))
        rid = storage.create_storage_root(ctx, {"kind": "video", "name": "Videos disk"})["root_id"]
        storage.set_root_location(ctx, rid, str(videos))
        _back_up(ctx)
        # a photo goes bad on this computer: one byte flipped, its modified time kept
        row = db.query_one("SELECT root_id, relative_path FROM UniquePhotos WHERE root_id IS NOT NULL "
                           "ORDER BY photo_id LIMIT 1")
        photo = _archive(db) / row[1]
        st = photo.stat()
        data = bytearray(photo.read_bytes())
        data[len(data) // 2] ^= 0xFF
        photo.write_bytes(bytes(data))
        os.utime(photo, ns=(st.st_atime_ns, st.st_mtime_ns))
        # the videos disk is taken away
        for f in videos.iterdir():
            f.unlink()
        videos.rmdir()
        for _ in range(8):
            _back_up(ctx)
            kinds = {p["kind"] for p in backup.get_backup_status(ctx)["problems"]}
            if "damaged_here" in kinds:
                break
        print(f"backup problem scene: {sorted(kinds)}", flush=True)
    finally:
        _stop(db)


def refused(db_path: Path, folder: Path) -> None:
    from core.ratings import service as ratings
    db = _engine(db_path)
    older = folder / "library-older.db"
    try:
        ctx = RequestContext.new("scene")
        _chosen(ctx, folder)
        _back_up(ctx)
        with sqlite3.connect(db_path) as live, sqlite3.connect(older) as copy:
            live.backup(copy)
        ids = [r[0] for r in db.query("SELECT photo_id FROM UniquePhotos ORDER BY photo_id LIMIT 3")]
        ratings.set_rating(ctx, ids, 4)
        _back_up(ctx)
    finally:
        _stop(db)
    for extra in ("-wal", "-shm"):
        Path(str(db_path) + extra).unlink(missing_ok=True)
    os.replace(older, db_path)
    db = _engine(db_path)
    try:
        result = _back_up(RequestContext.new("scene"))
        print(f"backup refused scene: {result['result']}", flush=True)
    finally:
        _stop(db)
