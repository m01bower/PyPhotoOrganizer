"""Fixtures for C5 tests: a real archive module with every other module served from its stand-in,
storage roots in tmp_path, and import sessions whose staging rows the tests prepare by hand
(standing in for C1 to C4)."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from core.db import create_database
from core.db.connection import Database, utc_now
from core.shared import fakes, runtime, storage
from tests import photo_factory

OTHER_MODULES = {"albumexport", "albums", "audit", "checkout", "copies", "dates", "edits", "filewriter", "filters",
                 "images", "imports", "jobs", "merge", "migration", "places", "ratings", "review", "settings",
                 "similar", "underwater", "utilities", "vault"}
"""Stand-ins for the other modules. Storage is real: a revision asks it for the prior revisions root (CC-026)."""


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class Lib:
    db: Database
    tmp: Path
    roots: dict[str, int] = field(default_factory=dict)

    def add_root(self, name: str, kind: str = "archive", position: int | None = 1,
                 fill_limit: int | None = None) -> int:
        path = self.tmp / name
        path.mkdir(parents=True, exist_ok=True)

        def add(c: Any) -> int:
            rid = c.execute("INSERT INTO StorageRoots (kind, name, position, fill_limit_pct, created_timestamp) "
                            "VALUES (?,?,?,?,?)", (kind, name, position, fill_limit, utc_now())).lastrowid
            c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?,?,?)",
                      (rid, storage.machine_id(), str(path)))
            return int(rid)
        self.roots[name] = self.db.write(add)
        return self.roots[name]

    def path(self, root: str, rel: str) -> Path:
        return storage.resolve(self.db, self.roots[root], rel)

    def session(self, sid: str, review: bool = False, mode: str = "copy", device: str | None = "Card") -> str:
        self.db.write(lambda c: c.execute(
            "INSERT INTO ImportSession (session_id, start_timestamp, review_before_archive, originals_mode, "
            "source_device) VALUES (?,?,?,?,?)", (sid, utc_now(), int(review), mode, device)))
        return sid

    def stage(self, sid: str, file: Path, *, date: str | None = "2019-06-14T10:00:00", precision: str | None = "time",
              level: int | None = 1, kept: bool = True, photo_id: int | None = None, step: str = "merged",
              status: str = "Staged", file_hash: str | None = None, conflicts: int = 0) -> tuple[int, int]:
        """An ImportStaging row as C1 to C4 leave it. Returns (staging id, photo id)."""
        h = sha(file)

        def add(c: Any) -> tuple[int, int]:
            pid = photo_id
            if pid is None:
                pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?,?)",
                                (h, utc_now())).lastrowid
            sid_ = c.execute(
                "INSERT INTO ImportStaging (session_id, source_path, original_filename, media_kind, file_size, "
                "file_hash, photo_id, is_kept, suggested_date, date_precision, date_score, date_level, conflicts, "
                "status, status_timestamp, step) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sid, str(file), file.name, "photo", file.stat().st_size, file_hash or h, pid, int(kept), date,
                 precision, 95 if level == 1 else 40, level, conflicts, status, utc_now(), step)).lastrowid
            c.execute("INSERT INTO MetadataEvidence (session_id, staging_id, photo_id, source_path, origin, tag_group, "
                      "tag_name, value, read_timestamp) VALUES (?,?,?,?, 'file', 'IFD0', 'Model', 'EOS 80D', ?)",
                      (sid, sid_, pid, str(file), utc_now()))
            return int(sid_), int(pid)
        return self.db.write(add)

    def photo(self, rel: str, **kw: Any) -> Path:
        return photo_factory.make_photo(self.tmp / "card" / rel, **kw)

    def staging(self, staging_id: int) -> Any:
        return self.db.query_one("SELECT * FROM ImportStaging WHERE id = ?", (staging_id,))


@pytest.fixture
def lib(tmp_path):
    fakes.reset()
    db = create_database(tmp_path / "archive.db")
    runtime.start_engine(db, standins=set(OTHER_MODULES))
    db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET spot_check_rate = 0 WHERE id = 1"))
    library = Lib(db, tmp_path)
    library.add_root("disk_a")
    yield library
    runtime.stop_engine()
