"""Fixtures for L4 tests: the real similar module over a fresh database with one archive root on
this machine; every other module is served from its stand-in. lib.photo() files a real picture
(no EXIF: the taken time lives in the database) so hashes and sharpness are worked out for real."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageFilter

from core.contracts.context import RequestContext
from core.db import create_database
from core.db.connection import Database, utc_now
from core.shared import fakes, runtime, storage
from core.similar._hashing import phash_file
from tests.photo_factory import make_photo

MODULES = {p.parent.name for p in Path(runtime.__file__).parents[1].glob("*/service.py")}


@dataclass
class Lib:
    db: Database
    root: Path
    root_id: int

    def photo(self, name: str, taken: str | None = "2019-06-14T10:00:00", *, seed: str | None = None,
              size: tuple[int, int] = (400, 300), blur: float = 0, hashed: bool = False,
              media_kind: str = "photo") -> int:
        """File a picture; the same seed gives the same picture (a burst shot or a resized copy)."""
        path = self.root / "2019" / name
        make_photo(path, taken=None, camera=None, seed=seed or name, size=size)
        if blur:
            with Image.open(path) as img:
                img.filter(ImageFilter.GaussianBlur(blur)).save(path, "JPEG", quality=90)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        phash = phash_file(path) if hashed else None

        def write(c: Any) -> int:
            pid = int(c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
                                (digest, utc_now())).lastrowid)
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, storage_type, "
                      "create_datetime, photo_id, root_id, perceptual_hash) VALUES (?,?,?,?,?,?,?,?,?)",
                      (digest, path.stat().st_size, name, f"2019/{name}", media_kind, taken, pid, self.root_id,
                       phash))
            c.execute("INSERT INTO PhotoFields (photo_id, media_kind, taken_local) VALUES (?, ?, ?)",
                      (pid, media_kind, taken))
            return pid
        return self.db.write(write)

    def phash(self, pid: int) -> int | None:
        return self.db.query_one("SELECT perceptual_hash FROM UniquePhotos WHERE photo_id = ?", (pid,))[0]

    def to_vault(self, pid: int) -> None:
        self.db.write(lambda c: c.execute(
            "INSERT INTO DeletedFiles (file_hash, deletion_timestamp, photo_id) "
            "SELECT file_hash, ?, photo_id FROM UniquePhotos WHERE photo_id = ?", (utc_now(), pid)))

    def groups(self) -> list[dict[str, Any]]:
        out = []
        for g in self.db.query("SELECT * FROM SimilarGroups WHERE kind = 'similar' ORDER BY id"):
            members = {r[0] for r in self.db.query("SELECT photo_id FROM SimilarGroupMembers WHERE group_id = ?",
                                                   (g["id"],))}
            out.append({"id": g["id"], "status": g["status"], "pick": g["pick_photo_id"], "members": members})
        return out

    def set_status(self, group_id: int, status: str) -> None:
        self.db.write(lambda c: c.execute("UPDATE SimilarGroups SET status = ? WHERE id = ?", (status, group_id)))

    def run(self, ctx: RequestContext, **kw: Any) -> dict[str, Any]:
        from core.similar import service as similar
        job = similar.start_find_similar(ctx, **kw)
        assert runtime.jobs().wait(job) == "succeeded", runtime.jobs().get_job(ctx, job)
        return runtime.jobs().get_job(ctx, job)["result"]


@pytest.fixture
def lib(tmp_path):
    fakes.reset()
    db = create_database(tmp_path / "similar.db")
    runtime.start_engine(db, standins=MODULES - {"similar"})
    root = tmp_path / "archive"
    root.mkdir()
    root_id = db.write(lambda c: c.execute(
        "INSERT INTO StorageRoots (kind, name, created_timestamp) VALUES ('archive', 'Archive', ?)",
        (utc_now(),)).lastrowid)
    db.write(lambda c: c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                                 (root_id, storage.machine_id(), str(root))))
    yield Lib(db, root, int(root_id))
    runtime.stop_engine()


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")
