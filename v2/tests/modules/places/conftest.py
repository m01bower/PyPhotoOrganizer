"""Fixtures for L3 tests: the real places module over a fresh database; every other module is
served from its stand-in. This machine's maps folder is the test's own (the machine ID lives in
tmp_path), holding the small GeoNames sample; run_queue_writes calls are recorded."""
from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from core.contracts.context import RequestContext
from core.db import create_database
from core.db.connection import Database, utc_now
from core.places import _files
from core.shared import fakes, runtime

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
MODULES = {p.parent.name for p in Path(runtime.__file__).parents[1].glob("*/service.py")}


@dataclass
class Lib:
    db: Database
    queued: list[tuple[list[int], list[str]]] = field(default_factory=list)

    def photo(self, name: str, taken: str | None = "2019-06-14T10:00:00", offset: str | None = None,
              camera: tuple[str, str] | None = None) -> int:
        h = hashlib.sha256(name.encode()).hexdigest()

        def ins(c: Any) -> int:
            pid = int(c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
                                (h, utc_now())).lastrowid)
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, storage_type, "
                      "photo_id) VALUES (?, 1, ?, ?, 'photo', ?)", (h, name, f"2019/{name}", pid))
            c.execute("INSERT INTO PhotoFields (photo_id, media_kind, taken_local, taken_utc_offset, camera_make, "
                      "camera_model) VALUES (?, 'photo', ?, ?, ?, ?)", (pid, taken, offset, *(camera or (None, None))))
            return pid
        return self.db.write(ins)

    def camera_gps(self, pid: int, lat: float, lon: float, gps_time: str | None = None) -> None:
        self.db.write(lambda c: c.execute(
            "INSERT INTO PhotoGPS (photo_id, latitude, longitude, gps_datetime, precision, status, method, reliability, "
            "created_timestamp) VALUES (?, ?, ?, ?, 'exact', 'approved', 'camera', 'high', ?)",
            (pid, lat, lon, gps_time, utc_now())))

    def evidence(self, pid: int, group: str, tag: str, value: str) -> None:
        def ins(c: Any) -> None:
            c.execute("INSERT OR IGNORE INTO ImportSession (session_id, start_timestamp) VALUES ('s1', ?)", (utc_now(),))
            c.execute("INSERT INTO MetadataEvidence (session_id, photo_id, source_path, origin, tag_group, tag_name, "
                      "value, read_timestamp) VALUES ('s1', ?, 'src/x.jpg', 'file', ?, ?, ?, ?)",
                      (pid, group, tag, value, utc_now()))
        self.db.write(ins)

    def clue(self, pid: int, kind: str, value: str) -> None:
        self.db.write(lambda c: c.execute("INSERT INTO EventClues (photo_id, source_path, clue_type, value) "
                                          "VALUES (?, 'src/x.jpg', ?, ?)", (pid, kind, value)))

    def positions(self, pid: int) -> list[Any]:
        return self.db.query("SELECT * FROM PhotoGPS WHERE photo_id = ? ORDER BY id", (pid,))

    def approved(self, pid: int) -> Any:
        return self.db.query_one("SELECT * FROM PhotoGPS WHERE photo_id = ? AND status = 'approved'", (pid,))

    def changes(self, field: str) -> list[Any]:
        return self.db.query("SELECT * FROM ChangeLog WHERE field = ? ORDER BY id", (field,))


@pytest.fixture
def lib(tmp_path, monkeypatch):
    fakes.reset()
    shutil.copytree(FIXTURES / "geonames", _files.geonames_folder())
    db = create_database(tmp_path / "places.db")
    runtime.start_engine(db, standins=MODULES - {"places"})
    lib = Lib(db)
    from core.filewriter import standin

    def record(ctx: RequestContext, photo_ids: list[int], fields: list[str]) -> Any:
        lib.queued.append((list(photo_ids), list(fields)))
        return {"changed": 0, "failed": []}
    monkeypatch.setattr(standin, "run_queue_writes", record)
    yield lib
    runtime.stop_engine()


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")
