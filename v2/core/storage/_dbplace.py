"""Where the library's database file lives, chosen by the operator (CC-059).

What: the pointer file `database-location.json` in this computer's settings folder names the
database the desktop app opens at every start (desktop/src/engine.js resolveDbPath reads it; it is
the one place the choice is kept). check() looks at a chosen folder; move() records the move in the
pointer file ({"database": new, "move_from": old}) and asks the engine to restart; finish_move(),
run by the engine at start before anything opens the database, makes the checked copy, then switches.
Why: the operator lost a database twice to a sync tool; it must sit in a visible folder of their
choosing, never inside a photo folder, never on a network share or a disk that can be unplugged.
Outcome: the database, its lock, its safety copies and its backup journal ("<file>.backup/") sit
together in the chosen folder; the old file is kept, renamed "<name>.moved".

Rules:
- The copy is made while nothing has the database open (at the next start), with SQLite's backup,
  read back with an integrity check, and only then renamed into place. On any failure the pointer
  goes back to the old file, the copy is removed, and the engine says why and stops: nothing is lost
  and nothing silently opens somewhere else.
- A database opened with --db or PYPHOTO_DB (development, a server) is not moved: the desktop app
  says how it found the database in PYPHOTO_DB_SOURCE ("pointer" or "default" may move).
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import audit_route, runtime, storage
from core.storage import _roots, _setup

if TYPE_CHECKING:
    from core.storage.service import DatabaseCheck, DatabaseMove, DatabasePlace

POINTER = "database-location.json"
DB_NAME = "PyPhotoOrganizer.pyphoto.db"
DEFAULT_FOLDER = "Database"
SOURCE_ENV = "PYPHOTO_DB_SOURCE"
EXIT_RESTART = 75
"""The engine's exit code asking the desktop app to start again (desktop/src/engine.js EXIT_RESTART)."""
SYNC_NAMES = ("dropbox", "onedrive", "google drive", "googledrive", "my drive", "icloud drive", "icloud",
              "mylio", "drivefs", "box sync", "pcloud", "sync.com", "megasync", "nextcloud", "owncloud")
IN_PHOTOS = ("The database can't go inside a photo folder: cleaning, moving or syncing photos could damage it")
ON_NETWORK = "The database can't go on a network share: a share that drops or syncs could damage it"
UNPLUGGABLE = "The database can't go on a disk that can be unplugged: unplugging it while open could damage it"
IN_SYNC = "The database can't go in a folder a sync app looks after: syncing an open database can damage it"

restart_requested = threading.Event()
"""Set by move(): the engine (api/__main__.py) stops and exits with EXIT_RESTART."""


# -- the pointer file ---------------------------------------------------------------------------


def pointer_path() -> Path:
    return storage.app_settings_dir() / POINTER


def read_pointer() -> dict[str, Any]:
    try:
        data = json.loads(pointer_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_pointer(data: dict[str, Any]) -> None:
    path = pointer_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# -- looking at a place -------------------------------------------------------------------------


def _removable(path: Path) -> bool:
    """On a disk that can be unplugged: mounted where desktops mount plugged-in disks, or a device the
    system calls removable."""
    text = str(path)
    if os.name == "nt":  # pragma: no cover - Windows only
        import ctypes
        drive = os.path.splitdrive(text)[0] + "\\"
        return ctypes.windll.kernel32.GetDriveTypeW(drive) == 2           # DRIVE_REMOVABLE
    if sys.platform == "darwin":  # pragma: no cover - macOS only
        return text.startswith("/Volumes/")
    for point, _fs in _setup._mounts():
        if text == point or text.startswith(point.rstrip("/") + "/"):
            if point.startswith(("/media/", "/run/media/")):
                return True
            break
    above = _setup._existing_above(path)
    try:
        dev = os.stat(above).st_dev if above else None
        if dev is not None:
            block = Path(f"/sys/dev/block/{os.major(dev)}:{os.minor(dev)}").resolve()
            for p in (block, *block.parents):
                flag = p / "removable"
                if flag.is_file():
                    return flag.read_text().strip() == "1"
    except OSError:
        pass
    return False


def _photo_folders(extra: list[str]) -> list[tuple[str, Path]]:
    here = _roots._here()
    out = []
    for r in runtime.db().query("SELECT id, name FROM StorageRoots WHERE kind IN ('archive', 'video', "
                                "'prior_revision', 'delete_vault') AND status != 'retired'"):
        if r["id"] in here:
            out.append((r["name"], Path(here[r["id"]])))
    return out + [(Path(p).name, Path(p)) for p in extra if isinstance(p, str) and _roots._is_absolute(p)]


def current() -> Path:
    return runtime.db().path.resolve()


def can_move() -> tuple[bool, str | None]:
    if os.environ.get(SOURCE_ENV) not in ("pointer", "default"):
        return False, ("this database was opened by name (--db or PYPHOTO_DB), so it stays where it is; "
                       "start the desktop app without it to move it")
    return True, None


def problem(folder: Path, photo_folders: list[str] | None = None) -> str | None:
    text = str(folder)
    if _roots._is_network_share(text) or _setup._on_network(folder):
        return ON_NETWORK
    for _name, p in _photo_folders(photo_folders or []):
        if _setup._key(folder) == _setup._key(p) or _setup._inside(folder, p):
            return IN_PHOTOS
    if any(part.casefold() in SYNC_NAMES for part in folder.parts):
        return IN_SYNC
    if _removable(folder):
        return UNPLUGGABLE
    if folder.exists() and not folder.is_dir():
        return "that is a file, not a folder"
    above = _setup._existing_above(folder)
    if above is None or not os.access(above, os.W_OK | os.X_OK):
        return "it cannot be written to"
    if (folder / DB_NAME).exists() and _setup._key(folder / DB_NAME) != _setup._key(current()):
        return "a database is already there; choose an empty folder"
    return None


def _folder(text: Any) -> Path:
    t = text.strip() if isinstance(text, str) else ""
    if not t or not (_roots._is_absolute(t) or _roots._is_network_share(t)):
        raise ServiceError(ErrorCode.INVALID_INPUT, "folder: choose a folder: its full path is needed",
                           {"field": "folder"})
    return Path(t) if _roots._is_network_share(t) else Path(os.path.normpath(t))


def suggested(base: str | None) -> str:
    b = Path(base) if base else Path(_setup.suggested_base())
    folder = b / DEFAULT_FOLDER
    if _removable(folder) or _setup._on_network(folder):
        folder = Path.home() / "PyPhotoOrganizer" / DEFAULT_FOLDER
    return str(folder)


def place(base: str | None) -> DatabasePlace:
    ok, why = can_move()
    db = current()
    return {"path": str(db), "folder": str(db.parent), "suggested": suggested(base), "can_move": ok,
            "why_not": why}


def check(folder_text: Any, photo_folders: Any = None) -> DatabaseCheck:
    if photo_folders is not None and (not isinstance(photo_folders, list)
                                      or not all(isinstance(p, str) for p in photo_folders)):
        raise ServiceError(ErrorCode.INVALID_INPUT, "photo_folders: must be a list of full paths",
                           {"field": "photo_folders"})
    folder = _folder(folder_text)
    return {"folder": str(folder), "path": str(folder / DB_NAME), "exists": folder.is_dir(),
            "free_bytes": _setup._free(folder), "problem": problem(folder, photo_folders),
            "same": _setup._key(folder / DB_NAME) == _setup._key(current())}


def move(ctx: RequestContext, folder_text: Any) -> DatabaseMove:
    ok, why = can_move()
    if not ok:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, why or "the database cannot be moved here")
    c = check(folder_text)
    if c["same"]:
        return {"path": c["path"], "restarting": False}
    if c["problem"]:
        raise ServiceError(ErrorCode.INVALID_INPUT, c["problem"], {"field": "folder"})
    folder = Path(c["folder"])
    try:
        folder.mkdir(parents=True, exist_ok=True)
        _setup._write_check(folder)
    except OSError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the folder {folder} could not be made or written "
                                                      f"({exc.strerror or exc}); the database stays where it is") from exc
    old = current()

    def note(conn: sqlite3.Connection) -> None:
        audit_route.record_change(ctx, conn, "setting", "database", "place", str(old), c["path"])
    runtime.db().write(note)
    write_pointer({"database": c["path"], "move_from": str(old)})
    restart_requested.set()
    return {"path": c["path"], "restarting": True}


# -- at start, before anything opens the database -----------------------------------------------


class MoveFailed(Exception):
    """The checked copy could not be made; the pointer is back on the old file."""


def finish_move(db_path: Path) -> Path:
    """The database to open: db_path, after making it from the pointer's move_from when it is not
    there yet. MoveFailed (with plain words) when the copy fails: the pointer then names the old file."""
    p = read_pointer()
    old = p.get("move_from")
    if not old or _setup._key(Path(p.get("database", ""))) != _setup._key(db_path):
        return db_path
    old_path = Path(old)
    if db_path.exists() or not old_path.exists():
        write_pointer({"database": str(db_path if db_path.exists() else old_path)})
        return db_path if db_path.exists() else old_path
    part = db_path.with_name(db_path.name + ".part")
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        part.unlink(missing_ok=True)
        src = sqlite3.connect(f"file:{old_path}?mode=ro", uri=True)
        try:
            dst = sqlite3.connect(part)
            try:
                src.backup(dst)
                dst.commit()
                ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
                same = [src.execute(f"SELECT COUNT(*) FROM \"{t}\"").fetchone()[0] ==
                        dst.execute(f"SELECT COUNT(*) FROM \"{t}\"").fetchone()[0]
                        for (t,) in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            finally:
                dst.close()
        finally:
            src.close()
        if ok != "ok" or not all(same):
            raise OSError("the copy did not read back the same")
        os.replace(part, db_path)
    except (OSError, sqlite3.Error) as exc:
        part.unlink(missing_ok=True)
        write_pointer({"database": str(old_path)})
        raise MoveFailed(f"The database could not be moved to {db_path.parent} ({exc}). It is still at "
                         f"{old_path} and opens from there next time.") from exc
    journal = old_path.with_name(old_path.name + ".backup")
    if journal.is_dir() and not db_path.with_name(db_path.name + ".backup").exists():
        shutil.move(str(journal), str(db_path.with_name(db_path.name + ".backup")))
    try:
        os.replace(old_path, old_path.with_name(old_path.name + ".moved"))
    except OSError:
        pass                                    # kept where it was; the pointer no longer names it
    write_pointer({"database": str(db_path)})
    return db_path
