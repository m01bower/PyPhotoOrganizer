"""Fixtures for C10 tests: the real ratings module over a fresh database with an archive root
and a delete vault in tmp_path; every other module is served from its stand-in, unless a
test asks for more real ones. run_queue_writes calls are recorded."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from core.contracts.context import RequestContext
from core.db import create_database
from core.db.connection import Database, utc_now
from core.shared import fakes, runtime, storage
from tests.photo_factory import make_photo, make_video

MODULES = {p.parent.name for p in Path(runtime.__file__).parents[1].glob("*/service.py")}


@dataclass
class Lib:
    db: Database
    tmp: Path
    roots: dict[str, int] = field(default_factory=dict)
    queued: list[tuple[list[int], list[str]]] = field(default_factory=list)

    def add_root(self, kind: str) -> int:
        folder = self.tmp / kind
        folder.mkdir()

        def add(c: Any) -> int:
            rid = c.execute("INSERT INTO StorageRoots (kind, name, position, created_timestamp) VALUES (?, ?, 1, ?)",
                            (kind, kind, utc_now())).lastrowid
            c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                      (rid, storage.machine_id(), str(folder)))
            return int(rid)
        self.roots[kind] = self.db.write(add)
        return self.roots[kind]

    def photo(self, name: str, taken: str | None = "2019-06-14T10:00:00", video: bool = False) -> int:
        """A photo recorded in the archive, with its file under the archive root."""
        rel = f"2019/06/{name}"
        path = self.tmp / "archive" / rel
        if video:
            make_video(path)
        else:
            make_photo(path, size=(80, 60))
        h = hashlib.sha256(path.read_bytes()).hexdigest()

        def ins(c: Any) -> int:
            pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
                            (h, utc_now())).lastrowid
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, storage_type, "
                      "create_datetime, photo_id, root_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                      (h, path.stat().st_size, name, rel, "video" if video else "photo", taken, pid,
                       self.roots["archive"]))
            c.execute("INSERT INTO PhotoFields (photo_id, media_kind, taken_local) VALUES (?, ?, ?)",
                      (pid, "video" if video else "photo", taken))
            return int(pid)
        return self.db.write(ins)

    def waiting_photo(self) -> int:
        """A photo with a photo ID but no UniquePhotos row yet (waiting for approval)."""
        return int(self.db.write(lambda c: c.execute(
            "INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
            (hashlib.sha256(str(utc_now()).encode() + b"w").hexdigest(), utc_now())).lastrowid))

    def path(self, kind: str, rel: str) -> Path:
        return self.tmp / kind / rel

    def changes(self, field: str | None = None) -> list[Any]:
        sql = "SELECT * FROM ChangeLog" + (" WHERE field = ?" if field else "") + " ORDER BY id"
        return self.db.query(sql, (field,) if field else ())


def start(tmp_path: Path, real: set[str], monkeypatch: pytest.MonkeyPatch) -> Lib:
    fakes.reset()
    db = create_database(tmp_path / "ratings.db")
    runtime.start_engine(db, standins=MODULES - real)
    lib = Lib(db, tmp_path)
    lib.add_root("archive")
    lib.add_root("delete_vault")
    if "filewriter" not in real:
        from core.filewriter import standin
        original = standin.run_queue_writes

        def record(ctx: RequestContext, photo_ids: list[int], fields: list[str]) -> Any:
            lib.queued.append((list(photo_ids), list(fields)))
            return original(ctx, photo_ids, fields)
        monkeypatch.setattr(standin, "run_queue_writes", record)
    return lib


@pytest.fixture
def lib(tmp_path, monkeypatch):
    yield start(tmp_path, {"ratings"}, monkeypatch)
    runtime.stop_engine()


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")
