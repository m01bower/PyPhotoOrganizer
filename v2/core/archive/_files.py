"""Where a photo's files are on this computer, for opening them in the system viewer (CC-056).

What: the photo's original (the file it was imported from) and its copy (the current file in the
archive, the delete vault while it is there, or staging while it waits for approval), each with
whether a regular file is there now.
Why: the operator checks a photo against its original in the system's own viewer; the desktop app
asks here for the path and opens it, and the page never handles a path (Spec 5, C18).
Outcome: photo_files(); read only, it never writes, moves or locks a file.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.db.connection import Database
from core.shared import runtime, storage

if TYPE_CHECKING:
    from core.archive.service import PhotoFile, PhotoFiles


def _is_file(path: str) -> bool:
    try:
        return os.path.isabs(path) and Path(path).is_file()
    except OSError:
        return False


def _folder(path: str) -> str | None:
    cut = max(path.rfind("/"), path.rfind("\\"))
    return path[:cut] if cut > 0 else None


def _missing(disk_name: str | None = None) -> PhotoFile:
    return {"path": None, "folder": None, "exists": False, "root": None, "disk_name": disk_name}


def _stored(db: Database, root_id: int | None, rel: str | None) -> PhotoFile:
    """A file kept on one of the archive's disks (archive, vault or staging), or None parts when this
    computer does not know where that disk is."""
    if root_id is None or not rel:
        return _missing()
    named = db.query_one("SELECT name FROM StorageRoots WHERE id = ?", (root_id,))
    disk_name = named["name"] if named else None
    try:
        root = storage.root_location(db, root_id)
        path = storage.resolve(db, root_id, rel)
    except ServiceError:
        return _missing(disk_name)
    return {"path": str(path), "folder": str(path.parent), "exists": _is_file(str(path)), "root": str(root),
            "disk_name": disk_name}


def _original(db: Database, staged: Any, recorded: str | None) -> PhotoFile:
    """The import source's file: through its source disk when this computer knows it (CC-002), else the
    recorded path (history)."""
    if staged is not None and staged["source_root_id"] is not None and staged["source_relative_path"]:
        try:
            path = str(storage.resolve(db, staged["source_root_id"], staged["source_relative_path"]))
        except ServiceError:
            path = None
        if path is not None and (_is_file(path) or not recorded):
            return {"path": path, "folder": _folder(path), "exists": _is_file(path), "root": None, "disk_name": None}
    recorded = recorded or (staged["source_path"] if staged is not None else None)
    if not recorded:
        return _missing()
    return {"path": recorded, "folder": _folder(recorded), "exists": _is_file(recorded), "root": None,
            "disk_name": None}


def photo_files(ctx: RequestContext, photo_id: Any) -> PhotoFiles:
    if not isinstance(photo_id, int) or isinstance(photo_id, bool):
        raise not_found("photo", photo_id)
    db = runtime.db()
    if db.query_one("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (photo_id,)) is None:
        raise not_found("photo", photo_id)
    current = db.query_one(
        "SELECT u.file_hash, u.root_id, u.relative_path FROM UniquePhotos u WHERE u.photo_id = ? "
        "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
        "ORDER BY u.revision_timestamp DESC LIMIT 1", (photo_id,))
    if current is None:          # waiting for approval: its copy in staging
        staged = db.query_one(
            "SELECT * FROM ImportStaging WHERE photo_id = ? AND status = 'Queued' AND file_hash IS NOT NULL "
            "ORDER BY is_kept DESC, id DESC LIMIT 1", (photo_id,))
        if staged is None:
            raise not_found("photo", photo_id)
        return {"photo_id": photo_id, "original": _original(db, staged, None),
                "copy": _stored(db, staged["staging_root_id"], staged["staging_relative_path"]),
                "copy_place": "waiting"}

    first = db.query_one("SELECT file_hash, source_path FROM UniquePhotos WHERE photo_id = ? "
                         "AND revised_photo IS NULL ORDER BY rowid LIMIT 1", (photo_id,))
    staged = db.query_one(
        "SELECT * FROM ImportStaging WHERE photo_id = ? AND is_kept = 1 ORDER BY (file_hash = ?) DESC, id "
        "LIMIT 1", (photo_id, first["file_hash"] if first else None))
    original = _original(db, staged, first["source_path"] if first else None)

    record = db.query_one("SELECT vault_root_id, relative_vault_path, purged_timestamp FROM DeletedFiles "
                          "WHERE photo_id = ? AND COALESCE(is_restored, 0) = 0 ORDER BY id DESC LIMIT 1",
                          (photo_id,))
    if record is not None and record["purged_timestamp"]:
        raise ServiceError(ErrorCode.NOT_FOUND, f"photo {photo_id} was erased from the delete vault",
                           {"kind": "photo", "id": photo_id})
    if record is not None and record["vault_root_id"] is not None and record["relative_vault_path"]:
        return {"photo_id": photo_id, "original": original,
                "copy": _stored(db, record["vault_root_id"], record["relative_vault_path"]), "copy_place": "vault"}
    return {"photo_id": photo_id, "original": original,
            "copy": _stored(db, current["root_id"], current["relative_path"]), "copy_place": "archive"}
