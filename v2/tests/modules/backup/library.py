"""A made-up library for the backup tests: a real database and real files in a temp folder.

Lib(tmp) makes a database with an archive disk, a prior-revisions disk and a delete vault, and
helpers that change it the way the app does (import, edit with a prior revision, delete to the
vault, empty the vault, rename, sidecars the database does not know). truth() is what a backup
must hold: every file on this computer by (root, relative path) and its SHA-256. Never the
operator's photos or database: every byte is generated (random, seeded).
"""
from __future__ import annotations

import hashlib
import os
import random
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from core.backup import _journal, _run
from core.backup._fs import FS
from core.db import create_database
from core.db.connection import Database, utc_now
from core.shared import storage

ARCHIVE, PRIOR, VAULT = 1, 2, 3
FAST_LOCK = {"heartbeat": 0.05, "wait": 0.3, "stale": 1.0}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Lib:
    def __init__(self, folder: Path, seed: int = 1, name: str = "library.db", db: Database | None = None):
        self.folder = folder
        self.rng = random.Random(seed)
        self.files_dir = folder / "files"
        self.dirs = {ARCHIVE: self.files_dir / "Archive", PRIOR: self.files_dir / "Archive - Prior revisions",
                     VAULT: self.files_dir / "Archive - Delete vault"}
        for d in self.dirs.values():
            d.mkdir(parents=True, exist_ok=True)
        self.db = db or create_database(folder / name)
        if db is None:
            self._roots()
        self.next_photo = int(self.db.query_one("SELECT COALESCE(MAX(photo_id), 0) FROM PhotoIds")[0]) + 1

    def _roots(self) -> None:
        mid = storage.machine_id()

        def write(c: sqlite3.Connection) -> None:
            for rid, kind, nm in ((ARCHIVE, "archive", "Archive disk"), (PRIOR, "prior_revision", "Prior revisions"),
                                  (VAULT, "delete_vault", "Delete vault")):
                c.execute("INSERT INTO StorageRoots (id, kind, name, created_timestamp) VALUES (?, ?, ?, ?)",
                          (rid, kind, nm, utc_now()))
                c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                          (rid, mid, str(self.dirs[rid])))
            c.execute("INSERT INTO Albums (album_name, created_timestamp) VALUES ('Holidays', ?)", (utc_now(),))
        self.db.write(write)

    # -- changes the app makes --------------------------------------------------------------
    def data(self, size: int | None = None) -> bytes:
        n = size if size is not None else self.rng.randint(200, 6000)
        return self.rng.randbytes(n)

    def path(self, root: int, rel: str) -> Path:
        return self.dirs[root].joinpath(*rel.split("/"))

    def import_photo(self, rel: str | None = None, data: bytes | None = None) -> int:
        pid = self.next_photo
        self.next_photo += 1
        rel = rel or f"{2000 + pid % 20}/{pid % 12 + 1:02d}/IMG_{pid:05d}.jpg"
        data = data if data is not None else self.data()
        p = self.path(ARCHIVE, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        h = sha(data)

        def write(c: sqlite3.Connection) -> None:
            c.execute("INSERT INTO PhotoIds (photo_id, first_hash, created_timestamp) VALUES (?, ?, ?)",
                      (pid, h, utc_now()))
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, photo_id, root_id, relative_path, "
                      "create_datetime) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (h, len(data), rel.rsplit("/", 1)[-1], pid, ARCHIVE, rel, f"20{pid % 20:02d}-01-01T10:00:00"))
        self.db.write(write)
        return pid

    def current(self, pid: int) -> sqlite3.Row:
        return self.db.query_one("SELECT * FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS (SELECT 1 FROM "
                                 "UniquePhotos n WHERE n.revised_photo = u.file_hash)", (pid,))

    def in_vault(self, pid: int) -> bool:
        return self.db.query_one("SELECT 1 FROM DeletedFiles WHERE photo_id = ? AND COALESCE(is_restored, 0) = 0",
                                 (pid,)) is not None

    def archived(self) -> list[int]:
        return [r[0] for r in self.db.query("SELECT photo_id FROM PhotoIds ORDER BY photo_id")
                if not self.in_vault(r[0])]

    def edit(self, pid: int) -> None:
        """A new revision: the old file to prior revisions, new bytes at the archive path."""
        cur = self.current(pid)
        old = self.path(ARCHIVE, cur["relative_path"])
        prior_rel = f"{cur['relative_path']}.{cur['file_hash'][:8]}"
        dest = self.path(PRIOR, prior_rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(old, dest)
        data = self.data()
        old.write_bytes(data)
        h = sha(data)

        def write(c: sqlite3.Connection) -> None:
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, photo_id, root_id, relative_path, "
                      "revised_photo, revision_reason, create_datetime) VALUES (?, ?, ?, ?, ?, ?, ?, 'rotation', ?)",
                      (h, len(data), cur["file_name"], pid, ARCHIVE, cur["relative_path"], cur["file_hash"],
                       cur["create_datetime"]))
            c.execute("UPDATE UniquePhotos SET root_id = ?, relative_path = ? WHERE file_hash = ?",
                      (PRIOR, prior_rel, cur["file_hash"]))
        self.db.write(write)

    def delete(self, pid: int) -> None:
        cur = self.current(pid)
        src = self.path(ARCHIVE, cur["relative_path"])
        dst = self.path(VAULT, cur["relative_path"])
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)
        self.db.write(lambda c: c.execute(
            "INSERT INTO DeletedFiles (file_hash, deletion_timestamp, file_size, relative_archive_path, "
            "relative_vault_path, photo_id, archive_root_id, vault_root_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (cur["file_hash"], utc_now(), cur["file_size"], cur["relative_path"], cur["relative_path"], pid,
             ARCHIVE, VAULT)))

    def purge(self, pid: int) -> None:
        row = self.db.query_one("SELECT * FROM DeletedFiles WHERE photo_id = ? AND purged_timestamp IS NULL "
                                "AND COALESCE(is_restored, 0) = 0", (pid,))
        if row is None:
            return
        self.path(VAULT, row["relative_vault_path"]).unlink(missing_ok=True)
        self.db.write(lambda c: c.execute("UPDATE DeletedFiles SET purged_timestamp = ? WHERE id = ?",
                                          (utc_now(), row["id"])))

    def rename(self, pid: int, new_name: str) -> None:
        cur = self.current(pid)
        folder = cur["relative_path"].rpartition("/")[0]
        new_rel = f"{folder}/{new_name}" if folder else new_name
        os.replace(self.path(ARCHIVE, cur["relative_path"]), self.path(ARCHIVE, new_rel))
        self.db.write(lambda c: c.execute("UPDATE UniquePhotos SET relative_path = ? WHERE file_hash = ?",
                                          (new_rel, cur["file_hash"])))

    def sidecar(self, rel: str, data: bytes | None = None) -> None:
        p = self.path(ARCHIVE, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if data is not None else self.data(300))

    # -- what a backup must hold ---------------------------------------------------------------
    def truth(self) -> dict[tuple[int, str], str]:
        out = {}
        for rid, d in self.dirs.items():
            for p in d.rglob("*"):
                if p.is_file() and not (p.name.startswith(".") and p.name.endswith(".part")) \
                        and not storage.is_app_file(p.name):           # the folder's mark is not backed up
                    out[(rid, p.relative_to(d).as_posix())] = sha(p.read_bytes())
        return out

    def journal(self) -> _journal.Journal:
        if getattr(self, "_journal", None) is None:
            self._journal = _journal.Journal(_journal.journal_dir(self.db.path))
        return self._journal

    def close(self) -> None:
        if getattr(self, "_journal", None) is not None:
            self._journal.close()
            self._journal = None
        self.db.close()

    def env(self, folder: Path, fs: FS | None = None, machine_id: str | None = None, **settings: Any) -> _run.Env:
        j = self.journal()
        st = {**_journal.DEFAULTS, "speed": "full", "folder": str(folder), **settings}
        return _run.Env(db=self.db, journal=j, fs=fs or FS(), machine_id=machine_id or storage.machine_id(), settings=st,
                        lock_timing=dict(FAST_LOCK))


def populate(lib: Lib, photos: int, sidecars: int = 3, size: int | None = None) -> None:
    for _ in range(photos):
        lib.import_photo(data=lib.data(size) if size is not None else None)
    for i in range(sidecars):
        lib.sidecar(f"2001/01/IMG_{i:05d}.xmp")
