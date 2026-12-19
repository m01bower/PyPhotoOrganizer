"""What the export and check-in code shares: input checks, the photo's current file,
the sidecar formats setting, export roots, file hashes and the check-out records.

Tables this module writes (BUILDERS.md): ExportLog and CheckOuts; its own rows of
Sidecars (version_kind 'exported' and 'checked_in', D-17); its own setting column
DatabaseMetadata.sidecar_formats; and export roots (StorageRoots kind 'export' with
this machine's RootLocations row), which the storage contract says L5 creates.

The schema has no columns for what went out (field values, pixel hash) or what came
back (outcome, field changes), so each check-out and check-in is recorded as one audit
entry on the photo (fields 'check_out' and 'check_in') holding them; this module reads
them back from ChangeLog. See the report's request for CheckOuts columns.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import warnings
from pathlib import Path
from typing import Any

from PIL import Image

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.db.connection import Database, utc_now
from core.shared import audit_route, storage
from core.shared.places import system_folder_reason

FORMATS = ("xmp", "aae", "dop", "cos", "on1", "pp3")
NEVER_EXPORTED = ("json", "picasa.ini")
STATUSES = ("Out", "Returned unchanged", "Returned changed", "In review", "Accepted")
MAX_IDS = 10_000
SETTING = "sidecar_formats"

try:                                   # HEIC copies are straightened and hashed like any other picture
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover - the engine's environment has it
    pass


class ItemFailed(Exception):
    """One photo or check-out could not be handled; the batch goes on."""

    def __init__(self, code: ErrorCode, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason

    def failure(self, item_id: int) -> dict[str, Any]:
        return {"id": item_id, "code": str(self.code), "reason": self.reason}


# -- inputs ---------------------------------------------------------------------------------

def check_ids(ids: Any, field: str) -> list[int]:
    if not isinstance(ids, list) or not ids:
        raise invalid(field, "at least one is needed")
    if len(ids) > MAX_IDS:
        raise invalid(field, f"at most {MAX_IDS} per call")
    if not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise invalid(field, "IDs are whole numbers")
    return list(dict.fromkeys(ids))


def check_mode(mode: Any) -> str:
    if mode not in ("enriched", "original"):
        raise invalid("mode", "must be enriched or original")
    return str(mode)


def check_formats(formats: Any) -> list[str]:
    if not isinstance(formats, list) or not formats:
        raise invalid("sidecar_formats", "at least one sidecar format is needed")
    for f in formats:
        if f in NEVER_EXPORTED:
            raise invalid("sidecar_formats", f"{f} files are read on import only, never exported")
        if f not in FORMATS:
            raise invalid("sidecar_formats", f"unknown sidecar format {f}")
    return list(dict.fromkeys(formats))


# -- the sidecar formats setting ------------------------------------------------------------

def get_formats(db: Database) -> list[str]:
    row = db.query_one(f"SELECT {SETTING} FROM DatabaseMetadata WHERE id = 1")
    try:
        value = json.loads(row[0]) if row and row[0] else ["xmp"]
    except json.JSONDecodeError:
        value = ["xmp"]
    return [f for f in value if f in FORMATS] or ["xmp"]


def set_formats(ctx: RequestContext, db: Database, formats: Any) -> list[str]:
    new = check_formats(formats)

    def write(conn: sqlite3.Connection) -> None:
        old = get_formats(db)
        if audit_route.record_change(ctx, conn, "setting", "archive", SETTING, old, new) is not None:
            conn.execute(f"UPDATE DatabaseMetadata SET {SETTING} = ? WHERE id = 1", (json.dumps(new),))

    db.write(write)
    return new


# -- photos and files -----------------------------------------------------------------------

def current_file(db: Database, pid: int) -> sqlite3.Row | None:
    """The photo's newest archive revision with a file: file_hash, root_id, relative_path, file_name."""
    return db.query_one(
        "SELECT u.file_hash, u.root_id, u.relative_path, u.file_name FROM UniquePhotos u WHERE u.photo_id = ? "
        "AND u.root_id IS NOT NULL AND u.relative_path IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
        "ORDER BY u.revision_timestamp DESC, u.rowid DESC LIMIT 1", (pid,))


def picture_changed_since(db: Database, pid: int, file_hash: str) -> bool:
    """True when the archive picture was replaced after file_hash: a newer revision for any reason
    but tag_write (written metadata only; metadata disagreements are found field by field)."""
    seen, current = set(), file_hash
    while current and current not in seen:
        seen.add(current)
        row = db.query_one("SELECT file_hash, revision_reason FROM UniquePhotos WHERE revised_photo = ? "
                           "ORDER BY rowid DESC LIMIT 1", (current,))
        if row is None:
            return False
        if row["revision_reason"] != "tag_write":
            return True
        current = row["file_hash"]
    return False


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pixel_hash(path: Path) -> str:
    """A hash of the decoded picture, so a metadata-only change is not a picture change.
    Files Pillow cannot decode (RAW, video) are hashed whole: they are never written on export."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")      # a RAW file can look like a damaged TIFF
            with Image.open(path) as img:
                img.load()
                h = hashlib.sha256(f"{img.mode}:{img.size}".encode())
                h.update(img.tobytes())
                return "px:" + h.hexdigest()
    except Exception:                  # noqa: BLE001 - any file Pillow cannot read is hashed as bytes
        return "file:" + sha256_file(path)


def resolve(db: Database, root_id: int, rel: str) -> Path:
    try:
        return storage.resolve(db, root_id, rel)
    except ServiceError as e:
        raise ItemFailed(ErrorCode.EXTERNAL_FAILED, e.message) from e


# -- export roots (D-30) --------------------------------------------------------------------

def _absolute(destination: Any) -> bool:
    return isinstance(destination, str) and bool(destination.strip()) and (
        destination.startswith("/") or bool(re.match(r"^[A-Za-z]:[\\/]", destination))
        or destination.startswith("\\\\"))


def export_root(ctx: RequestContext, db: Database, destination: Any) -> int:
    """The export root for a folder from the folder picker: checked, created if new, and stored
    for this machine. The folder itself never comes back out; only the root's name does."""
    if not _absolute(destination):
        raise invalid("destination", "choose a folder (an absolute place on disk)")
    if (why := system_folder_reason(destination)) is not None:
        raise invalid("destination", why)
    folder = Path(os.path.normpath(destination))
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the export folder cannot be made",
                           {"reason": e.strerror or str(e)}) from e
    if not folder.is_dir() or not os.access(folder, os.W_OK | os.X_OK):
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the export folder cannot be written")
    machine = storage.machine_id()

    def write(conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT r.id FROM StorageRoots r JOIN RootLocations l ON l.root_id = r.id "
                           "WHERE r.kind = 'export' AND l.machine_id = ? AND l.path = ? ORDER BY r.id LIMIT 1",
                           (machine, str(folder))).fetchone()
        if row is not None:
            return int(row[0])
        now = utc_now()
        name = folder.name or str(folder)
        root_id = int(conn.execute("INSERT INTO StorageRoots (kind, name, status, created_timestamp) "
                                   "VALUES ('export', ?, 'active', ?)", (name, now)).lastrowid or 0)
        conn.execute("INSERT INTO RootLocations (root_id, machine_id, path, verified_timestamp) VALUES (?, ?, ?, ?)",
                     (root_id, machine, str(folder), now))
        audit_route.record_change(ctx, conn, "storage_root", root_id, "created", None,
                                  {"kind": "export", "name": name})
        return root_id

    return db.write(write)


def root_name(db: Database, root_id: int | None) -> str:
    row = db.query_one("SELECT name FROM StorageRoots WHERE id = ?", (root_id,)) if root_id else None
    return row["name"] if row else ""


# -- the audit entries that carry what went out and what came back -------------------------

def record(db: Database, pid: int, field: str, check_out_id: int) -> dict[str, Any] | None:
    """The newest audit entry of this kind ('check_out' or 'check_in') for a check-out."""
    row = db.query_one("SELECT new_value FROM ChangeLog WHERE target_type = 'photo' AND target_id = ? AND field = ? "
                       "AND json_extract(new_value, '$.check_out_id') = ? ORDER BY id DESC LIMIT 1",
                       (str(pid), field, check_out_id))
    if row is None or not row[0]:
        return None
    value = json.loads(row[0])
    return value if isinstance(value, dict) else None
