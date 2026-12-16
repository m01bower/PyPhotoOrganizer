"""Large sidecars kept as files beside their photo (CC-006).

What: a sidecar over core.shared.sidecars.INLINE_LIMIT has no bytes in the database
(Sidecars.content NULL); the import records where it is in its source. When its photo is
filed (into a date folder or the import staging area) place() copies it beside the photo
as <photo's archive stem><its own extension>, read back and checked like a photo; when
the photo moves or is renamed, follow() moves it along.
Why: an editing app's companion files are tens of megabytes each; the database stays
small, and the files stay with the photo they belong to.
Outcome: the caller records the returned changes in the same transaction as the photo's
(record) and puts the files back if that transaction fails (undo).

Ownership: archive updates Sidecars.root_id and relative_path of original rows (CC-006).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from core.archive import _naming, _store
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import Database
from core.shared import sidecars, storage

Change = tuple[int, int | None, str | None, int, str]
"""(sidecar id, old root, old relative path, new root, new relative path)."""


def _ext(source_path: str) -> str:
    name = source_path.replace("\\", "/").rsplit("/", 1)[-1]
    if name.lower().endswith(".picasa.ini"):
        return name[-len(".picasa.ini"):]
    return _naming.split_name(name)[1]


def _stem(rel: str) -> str:
    return _naming.split_name(rel.rpartition("/")[2])[0]


def place(db: Database, staging_id: int, root_id: int, photo_rel: str) -> list[Change]:
    """Copy the large sidecars of one imported file beside its photo's new archive file. Copies
    made before a failure are removed again (EXTERNAL_FAILED)."""
    return name_copies(db, copy_beside(db, staging_id, root_id, photo_rel.rpartition("/")[0]), root_id, photo_rel)


Copied = tuple[Any, Path]
"""(Sidecars row, its checked temporary copy in the photo's folder)."""


def copy_beside(db: Database, staging_id: int, root_id: int, folder: str) -> list[Copied]:
    """The first half of place(), safe to run for many files at once: copy and check each large sidecar
    into the photo's folder under a temporary name. Nothing is left behind on a failure."""
    rows = db.query("SELECT id, source_path, root_id, relative_path, sha256 FROM Sidecars WHERE staging_id = ? "
                    "AND version_kind = 'original' AND content IS NULL ORDER BY id", (staging_id,))
    done: list[Copied] = []
    try:
        for r in rows:
            if r["root_id"] == root_id and r["relative_path"].rpartition("/")[0] == folder:
                continue                                  # already there (a resumed step)
            source = sidecars.path_of(db, r)
            if not source.is_file():
                raise ServiceError(ErrorCode.EXTERNAL_FAILED, "a sidecar of the file could not be found",
                                   {"sidecar": r["source_path"]})
            done.append((r, _store.copy_to_part(db, source, root_id, folder, r["sha256"])))
    except BaseException:
        drop_copies(done)
        raise
    return done


def drop_copies(copied: list[Copied]) -> None:
    for _, tmp in copied:
        tmp.unlink(missing_ok=True)


def name_copies(db: Database, copied: list[Copied], root_id: int, photo_rel: str) -> list[Change]:
    """The second half of place(), one photo at a time: name each copy after the photo. On a failure the
    named ones are removed and the rest dropped (EXTERNAL_FAILED)."""
    folder = photo_rel.rpartition("/")[0]
    done: list[Change] = []
    try:
        for r, tmp in copied:
            rel = _store.claim_name(db, tmp, root_id, folder, _stem(photo_rel), _ext(r["source_path"]))
            done.append((r["id"], r["root_id"], r["relative_path"], root_id, rel))
    except BaseException:
        drop_copies(copied[len(done):])
        discard(db, done)
        raise
    return done


def discard(db: Database, changes: list[Change]) -> None:
    """Remove copies place() made, after the photo's record was refused."""
    for _, _, _, root_id, rel in changes:
        storage.resolve(db, root_id, rel).unlink(missing_ok=True)


def follow(db: Database, photo_id: int, root_id: int, old_rel: str, new_rel: str) -> list[Change]:
    """Move the large sidecars beside a photo's archive file at old_rel to sit beside new_rel (same
    disk), named after it. Already moved ones are put back on a failure (EXTERNAL_FAILED)."""
    old_folder, new_folder = old_rel.rpartition("/")[0], new_rel.rpartition("/")[0]
    rows = [r for r in db.query(
        "SELECT s.id, s.source_path, s.relative_path FROM Sidecars s JOIN ImportStaging st ON st.id = s.staging_id "
        "WHERE st.photo_id = ? AND s.version_kind = 'original' AND s.content IS NULL AND s.root_id = ? ORDER BY s.id",
        (photo_id, root_id)) if r["relative_path"].rpartition("/")[0] == old_folder]
    done: list[Change] = []
    try:
        for r in rows:
            if not storage.resolve(db, root_id, r["relative_path"]).is_file():
                continue                                  # gone from the disk: nothing to carry along
            rel = _store.move_within(db, root_id, r["relative_path"], new_folder, _stem(new_rel),
                                     _ext(r["source_path"]))
            if rel != r["relative_path"]:
                done.append((r["id"], root_id, r["relative_path"], root_id, rel))
    except BaseException:
        undo(db, done)
        raise
    return done


def undo(db: Database, changes: list[Change]) -> None:
    """Put moved sidecars back, newest first."""
    for _, old_root, old_rel, root_id, rel in reversed(changes):
        if old_root is not None and old_rel is not None:
            os.rename(storage.resolve(db, root_id, rel), storage.resolve(db, old_root, old_rel))


def record(conn: Any, changes: list[Change]) -> None:
    """Point the Sidecars rows at their new files (inside the caller's transaction)."""
    conn.executemany("UPDATE Sidecars SET root_id = ?, relative_path = ? WHERE id = ?",
                     [(root_id, rel, sid) for sid, _, _, root_id, rel in changes])
