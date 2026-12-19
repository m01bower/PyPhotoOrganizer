"""Storage roots and this machine's identity (Spec 3, Paths that work on any machine).

What: find a file from a root ID and a relative path, check and build
relative paths, and identify this machine.
Why: the same database must work on Windows, Linux and the server; only
RootLocations knows where a root is on a given machine.
Outcome: modules store (root_id, relative_path) and call resolve() when they
need the file. Absolute paths never cross a contract and are never stored to
find a file.

Relative path rules: forward slashes, Unicode NFC, no leading slash, no '..'
or '.' segments, not empty. Created names avoid < > : " | ? *, trailing dots
and spaces, and Windows reserved names.
"""
from __future__ import annotations

import os
import re
import unicodedata
import uuid
from pathlib import Path, PurePosixPath

from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import Database

_BAD_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}

MACHINE_ID_ENV = "PYPHOTO_MACHINE_ID_FILE"

FOLDER_MARK = ".pyphotoorganizer-folder.json"
"""The library's mark in each of its four folders (CC-083; written by core/storage/_find.py)."""
EXIFTOOL_TMP = "_exiftool_tmp"
"""ExifTool writes <name>_exiftool_tmp beside a file, then puts it in the file's place."""


def is_app_file(name: str) -> bool:
    """A file the app itself keeps in its folders, never a photo: the folder's mark (and its half-written
    .part) and ExifTool's temporary file. Every scan of the archive, video, revisions and vault folders
    leaves these out (CC-083)."""
    return name in (FOLDER_MARK, FOLDER_MARK + ".part") or name.endswith(EXIFTOOL_TMP)


def app_settings_dir() -> Path:
    """This machine's settings folder for the engine (not the archive, not the database)."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif os.uname().sysname == "Darwin":  # pragma: no cover - not tested on Linux
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "PyPhotoOrganizer"


def machine_id() -> str:
    """This machine's ID: a UUID made once and kept in its settings folder."""
    path = Path(os.environ.get(MACHINE_ID_ENV) or app_settings_dir() / "machine_id")
    try:
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value
    except FileNotFoundError:
        pass
    value = uuid.uuid4().hex
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value + "\n", encoding="utf-8")
    return value


def check_relative_path(rel: str) -> str:
    """Return rel in normal form, or raise INVALID_INPUT."""
    if not isinstance(rel, str) or not rel:
        raise ServiceError(ErrorCode.INVALID_INPUT, "a relative path is needed", {"field": "relative_path"})
    rel = unicodedata.normalize("NFC", rel.replace("\\", "/"))
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise ServiceError(ErrorCode.INVALID_INPUT, "the path must be relative", {"field": "relative_path"})
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ServiceError(ErrorCode.INVALID_INPUT, "the path has an empty, '.' or '..' part",
                           {"field": "relative_path"})
    return rel


def safe_name(name: str) -> str:
    """Make a file or folder name safe on Windows, Mac and Linux."""
    name = unicodedata.normalize("NFC", _BAD_CHARS.sub("_", name)).rstrip(" .")
    stem = name.split(".")[0].upper()
    if not name or stem in _RESERVED:
        name = f"_{name}"
    return name


def join_relative(*parts: str) -> str:
    return check_relative_path(str(PurePosixPath(*parts)))


def root_location(db: Database, root_id: int) -> Path:
    """Where the root is on this machine. NOT_FOUND for an unknown root;
    PRECONDITION_FAILED when this machine has no location for it yet (the
    screens then ask the operator once)."""
    if db.query_one("SELECT 1 FROM StorageRoots WHERE id = ?", (root_id,)) is None:
        raise ServiceError(ErrorCode.NOT_FOUND, f"storage root {root_id} was not found",
                           {"kind": "storage_root", "id": root_id})
    row = db.query_one("SELECT path FROM RootLocations WHERE root_id = ? AND machine_id = ?",
                       (root_id, machine_id()))
    if row is None:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED,
                           "this computer does not know where that storage is yet",
                           {"root_id": root_id})
    return Path(row[0])


def resolve(db: Database, root_id: int, relative_path: str) -> Path:
    """The absolute path of a stored file on this machine. Engine-internal only."""
    return root_location(db, root_id) / Path(*check_relative_path(relative_path).split("/"))
