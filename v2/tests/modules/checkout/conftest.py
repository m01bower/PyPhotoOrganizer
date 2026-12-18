"""Fixtures for L5 tests: the real checkout module over a fresh database with one archive disk
in the test's folder; images (C7) is real too, as it draws the edited copies (CC-029); every
other module is served from its stand-in. The owner calls a
check-in makes (dates, rating, tags, places) are recorded instead of run."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from core.contracts.context import RequestContext
from core.db import create_database
from core.db.connection import Database, utc_now
from core.shared import fakes, runtime
from core.shared.storage import machine_id
from tests.photo_factory import make_photo

MODULES = {p.parent.name for p in Path(runtime.__file__).parents[1].glob("*/service.py")}
ARCHIVE = 1


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class Lib:
    db: Database
    root: Path
    calls: list[tuple[str, list[int], Any]] = field(default_factory=list)

    @property
    def archive(self) -> Path:
        return self.root / "archive"

    def photo(self, name: str = "2019-06-14_10-00-00.jpg", *, taken: str | None = "2019-06-14T10:00:00",
              original_name: str | None = None, data: bytes | None = None, media: str = "photo",
              **made: Any) -> int:
        """A photo on the archive disk: a real JPEG (or the given bytes), its UniquePhotos and PhotoFields rows."""
        path = self.archive / "2019" / name
        if data is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        else:
            make_photo(path, **{"taken": "2019-06-14 10:00:00", "size": (120, 90), **made})
        h = sha(path)

        def ins(c: Any) -> int:
            pid = int(c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
                                (h, utc_now())).lastrowid)
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, storage_type, "
                      "photo_id, root_id, revision_timestamp) VALUES (?, ?, ?, ?, 'photo', ?, ?, ?)",
                      (h, path.stat().st_size, original_name or name, f"2019/{name}", pid, ARCHIVE, utc_now()))
            c.execute("INSERT INTO PhotoFields (photo_id, media_kind, taken_local) VALUES (?, ?, ?)",
                      (pid, media, taken))
            return pid
        return self.db.write(ins)

    def file(self, pid: int) -> Path:
        rel = self.db.query_one("SELECT relative_path FROM UniquePhotos WHERE photo_id = ? ORDER BY rowid DESC",
                                (pid,))[0]
        return self.archive / rel

    def sidecar(self, pid: int, name: str, kind: str = "xmp", content: bytes = b"", strength: str = "locked") -> None:
        self.db.write(lambda c: c.execute(
            "INSERT INTO Sidecars (photo_id, source_path, kind, link_strength, content, sha256, size, read_timestamp) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (pid, f"Cards/{name}", kind, strength, content,
                                                hashlib.sha256(content).hexdigest(), len(content), utc_now())))

    def sql(self, statement: str, args: tuple[Any, ...] = ()) -> None:
        self.db.write(lambda c: c.execute(statement, args))

    def tag(self, pid: int, path: str) -> None:
        self.sql("INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, added_timestamp) VALUES (?, ?, ?, "
                 "'operator', ?)", (pid, path.split("|")[-1], path, utc_now()))

    def rating(self, pid: int, stars: int) -> None:
        self.sql("INSERT INTO PhotoMarks (photo_id, rating, changed_timestamp) VALUES (?, ?, ?)", (pid, stars, utc_now()))

    def gps(self, pid: int, lat: float, lon: float) -> None:
        self.sql("INSERT INTO PhotoGPS (photo_id, latitude, longitude, precision, status, method, created_timestamp) "
                 "VALUES (?, ?, ?, 'exact', 'approved', 'camera', ?)", (pid, lat, lon, utc_now()))

    def straighten(self, pid: int, angle: float) -> None:
        self.sql("INSERT INTO PhotoEdits (photo_id, position, kind, params, request_id, created_timestamp) "
                 "VALUES (?, 1, 'straighten', ?, 'r1', ?)", (pid, f'{{"angle": {angle}}}', utc_now()))

    def review_before_archive(self) -> None:
        self.sql("UPDATE DatabaseMetadata SET enabled_features = json_insert(enabled_features, '$[#]', "
                 "'review_before_archive') WHERE id = 1")


@pytest.fixture
def lib(tmp_path, monkeypatch):
    fakes.reset()
    db = create_database(tmp_path / "checkout.db")
    root = tmp_path / "files"
    (root / "archive").mkdir(parents=True)
    db.write(lambda c: (
        c.execute("INSERT INTO StorageRoots (id, kind, name, position, status, created_timestamp) "
                  "VALUES (?, 'archive', 'Archive disk A', 1, 'active', ?)", (ARCHIVE, utc_now())),
        c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                  (ARCHIVE, machine_id(), str(root / "archive")))))
    runtime.start_engine(db, standins=MODULES - {"checkout", "images"})
    lib = Lib(db, root)
    from core.places import standin as places
    from core.ratings import standin as ratings
    from core.review import standin as review

    def recorder(name: str) -> Any:
        def call(ctx: RequestContext, photo_ids: list[int], *args: Any, **kwargs: Any) -> Any:
            lib.calls.append((name, list(photo_ids), kwargs.get("date") or (args[0] if args else None)))
            return {"changed": len(photo_ids), "failed": []}
        return call
    monkeypatch.setattr(review, "set_taken_date", recorder("date"))
    monkeypatch.setattr(ratings, "set_rating", recorder("rating"))
    monkeypatch.setattr(ratings, "add_tags", recorder("add_tags"))
    monkeypatch.setattr(ratings, "remove_tags", recorder("remove_tags"))
    monkeypatch.setattr(places, "set_photo_place", recorder("place"))
    yield lib
    runtime.stop_engine()


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")
