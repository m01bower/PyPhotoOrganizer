"""Where archive files go and how they get there safely (Spec 3: Archive on several disks).

What: the archive settings filing needs, the storage root a photo is filed on,
the names already used in a folder, a verified copy (read back, SHA-256
compared) and a move within one disk that never overwrites.
Why: every way a file reaches or moves inside the archive (import, approval,
refiling, renaming) must be equally careful; a source file is only ever read.
Outcome: helpers used by the filing, approval and renaming code of C5.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from core.archive import _naming
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import Database
from core.shared import damage, features, storage

STAGING_FOLDER = "_Import"
_CHUNK = 1024 * 1024


def settings(db: Database) -> dict[str, Any]:
    """The archive settings filing reads (DatabaseMetadata), with the date-based names template or None."""
    row = db.query_one("SELECT organization_template, filename_template, videos_on_own_disks, spot_check_rate "
                       "FROM DatabaseMetadata WHERE id = 1")
    if row is None:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "the database has no settings row")
    template = row["filename_template"] or _naming.DEFAULT_TEMPLATE
    return {"layout": row["organization_template"], "template": template,
            "names_on": features.is_on(db, "date_names"), "videos_apart": bool(row["videos_on_own_disks"]),
            "spot_check_rate": int(row["spot_check_rate"] or 0)}


def root_kind(media_kind: str | None, s: dict[str, Any]) -> str:
    return "video" if media_kind == "video" and s["videos_apart"] else "archive"


def _has_room(path: Path, size: int, limit_pct: int | None) -> bool:
    if limit_pct is None:
        return True
    usage = shutil.disk_usage(path)
    return (usage.used + size) * 100 <= usage.total * limit_pct


def choose_root(db: Database, kind: str, year: str, size: int) -> int:
    """The disk a photo of this year goes on: the disk that already holds the year, else the first
    active disk in fill order that stays under its fill limit. PRECONDITION_FAILED when none can."""
    if year != "0000":
        row = db.query_one(
            "SELECT u.root_id FROM UniquePhotos u JOIN StorageRoots r ON r.id = u.root_id "
            "WHERE r.kind = ? AND u.create_year = ? AND r.status != 'retired' LIMIT 1", (kind, year))
        if row is not None:
            return int(row[0])
    roots = db.query("SELECT id, fill_limit_pct FROM StorageRoots WHERE kind = ? AND status = 'active' "
                     "ORDER BY position IS NULL, position, id", (kind,))
    gone: tuple[int, Path] | None = None
    for r in roots:
        try:
            top = storage.root_location(db, r["id"])
            if not top.is_dir():
                gone = gone or (int(r["id"]), top)
                continue
            if _has_room(top, size, r["fill_limit_pct"]):
                return int(r["id"])
        except (ServiceError, OSError):
            continue
    if gone is not None:                    # say which folder is missing, never just "no room" (CC-059)
        name = db.query_one("SELECT name FROM StorageRoots WHERE id = ?", (gone[0],))
        raise ServiceError(ErrorCode.PRECONDITION_FAILED,
                           f"the {name[0] if name else kind} folder {gone[1]} isn't there. Connect the disk or "
                           "choose its place in Settings, Archive and disks", {"kind": kind, "root_id": gone[0]})
    raise ServiceError(ErrorCode.PRECONDITION_FAILED, f"no {kind} disk is reachable with room left",
                       {"kind": kind})


def used_names(db: Database, root_id: int, folder: str) -> set[str]:
    """Names (lower case) taken in a folder ("" for the root's top): files on disk plus archive records there."""
    names: set[str] = set()
    path = storage.resolve(db, root_id, folder) if folder else storage.root_location(db, root_id)
    if path.is_dir():
        names |= {n.lower() for n in os.listdir(path)}
    prefix = folder + "/" if folder else ""
    # a range on (root_id, relative_path), which idx_unique_root_path serves: '0' is the character after '/'
    within, args = ("relative_path >= ? AND relative_path < ?", (prefix, folder + "0")) if folder else ("1", ())
    for r in db.query(f"SELECT relative_path FROM UniquePhotos WHERE root_id = ? AND {within}", (root_id, *args)):
        rest = r[0][len(prefix):]
        if "/" not in rest:
            names.add(rest.lower())
    return names


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def copy_verified(db: Database, source: Path, root_id: int, folder: str, stem: str, ext: str,
                  expected_hash: str | None) -> str:
    """Copy a source file (only read) into root/folder under a free name; read the copy back and
    compare its SHA-256 with expected_hash. Returns the relative path. EXTERNAL_FAILED on a mismatch
    or a disk problem; nothing is left behind then."""
    return claim_name(db, copy_to_part(db, source, root_id, folder, expected_hash), root_id, folder, stem, ext)


def copy_to_part(db: Database, source: Path, root_id: int, folder: str, expected_hash: str | None) -> Path:
    """The first half of copy_verified, safe to run for many files at once: copy the source into
    root/folder under a hidden temporary name and check the copy read back. Returns the temporary file."""
    target_dir = storage.resolve(db, root_id, folder)
    top = storage.root_location(db, root_id)
    if not top.is_dir():                    # never make the disk's own folder again: it is missing (CC-059)
        name = db.query_one("SELECT name FROM StorageRoots WHERE id = ?", (root_id,))
        raise ServiceError(ErrorCode.EXTERNAL_FAILED,
                           f"the {name[0] if name else 'archive'} folder {top} isn't there. Connect the disk or "
                           "choose its place in Settings, Archive and disks", {"root_id": root_id})
    tmp = target_dir / f".{uuid.uuid4().hex}.part"
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, tmp)
        got = sha256(tmp)
        if expected_hash and got != expected_hash.lower():
            if sha256(source) != expected_hash.lower():
                raise ServiceError(ErrorCode.EXTERNAL_FAILED, "The file changed while it was being imported, so it "
                                   "was not copied. Try again.", {"expected": expected_hash, "found": got})
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the archive copy did not match the original",
                               {"expected": expected_hash, "found": got})
    except BaseException as exc:
        tmp.unlink(missing_ok=True)
        if isinstance(exc, OSError) and exc.filename == str(source):
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, damage.why(exc)) from exc
        if isinstance(exc, OSError):
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the archive disk failed: {exc.strerror or exc}") from exc
        raise
    return tmp


def claim_name(db: Database, tmp: Path, root_id: int, folder: str, stem: str, ext: str) -> str:
    """The second half of copy_verified, one file at a time: give a checked temporary copy its free
    name in the folder. Returns the relative path; the temporary file is gone either way."""
    try:
        name = _naming.free_name(stem, ext, used_names(db, root_id, folder))
        os.rename(tmp, tmp.parent / name)
    except OSError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the archive disk failed: {exc.strerror or exc}") from exc
    finally:
        if tmp.exists():
            tmp.unlink()
    return storage.join_relative(folder, name)


def move_within(db: Database, root_id: int, old_rel: str, folder: str, stem: str, ext: str) -> str:
    """Move an archive file to folder under a free name on the same disk. Returns the new relative path
    (the old one when nothing needs to change). EXTERNAL_FAILED when the file is missing or the move fails."""
    old = storage.resolve(db, root_id, old_rel)
    if not old.is_file():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the archive file is missing", {"relative_path": old_rel})
    old_folder, _, old_name = old_rel.rpartition("/")
    if old_folder == folder and _naming.split_name(old_name) == (stem, ext):
        return old_rel
    used = used_names(db, root_id, folder) - {old_name.lower()} if old_folder == folder else \
        used_names(db, root_id, folder)
    name = _naming.free_name(stem, ext, used)
    new_rel = storage.join_relative(folder, name)
    if new_rel == old_rel:
        return old_rel
    target = storage.resolve(db, root_id, new_rel)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.resolve() != old.resolve():
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, "a file is already at the new place", {"name": name})
        os.rename(old, target)
    except OSError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the archive disk failed: {exc.strerror or exc}") from exc
    return new_rel


def undo_move(db: Database, root_id: int, new_rel: str, old_rel: str) -> None:
    """Put a moved file back after the database refused the change."""
    if new_rel != old_rel:
        os.rename(storage.resolve(db, root_id, new_rel), storage.resolve(db, root_id, old_rel))
