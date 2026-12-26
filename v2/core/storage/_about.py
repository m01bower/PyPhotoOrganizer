"""Help › About PyPhotoOrganizer (CC-102, owner's request 26 Dec 2026): the version, the build date and where the
library is, for reporting problems. Nothing about the photos themselves.

The version and build date come from the desktop app (PYPHOTO_APP_VERSION, PYPHOTO_BUILD_DATE: the app's own
package version and the date its files were made); an engine started without them (from source, tests) says
the engine package's version and, when frozen, the date of its program file, else "from source" (None).
"""
from __future__ import annotations

import os
import platform
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any

from core.shared import runtime, storage

VERSION_ENV = "PYPHOTO_APP_VERSION"
BUILD_DATE_ENV = "PYPHOTO_BUILD_DATE"
LOG_FOLDER_ENV = "PYPHOTO_LOG_FOLDER"
ABOUT_KINDS = ("archive", "video", "prior_revision", "delete_vault", "backup")


def version() -> str:
    given = (os.environ.get(VERSION_ENV) or "").strip()
    if given:
        return given
    try:
        return metadata.version("pyphotoorganizer-engine")
    except metadata.PackageNotFoundError:
        return "3.0"


def build_date() -> str | None:
    given = (os.environ.get(BUILD_DATE_ENV) or "").strip()
    if given:
        return given[:10]
    if getattr(sys, "frozen", False):
        try:
            return datetime.fromtimestamp(Path(sys.executable).stat().st_mtime, timezone.utc).date().isoformat()
        except OSError:
            return None
    return None


def system() -> str:
    return f"{platform.system()} {platform.release()}; Python {platform.python_version()}"


def log_folder() -> str | None:
    return (os.environ.get(LOG_FOLDER_ENV) or "").strip() or None


def about() -> dict[str, Any]:
    db = runtime.db()
    here = {r["root_id"]: r["path"] for r in db.query(
        "SELECT root_id, path FROM RootLocations WHERE machine_id = ?", (storage.machine_id(),))}
    disks = []
    rows = db.query("SELECT id, kind, name FROM StorageRoots WHERE status != 'retired' ORDER BY "
                    "CASE kind WHEN 'archive' THEN 0 WHEN 'video' THEN 1 WHEN 'prior_revision' THEN 2 "
                    "WHEN 'delete_vault' THEN 3 ELSE 4 END, position, id")
    for r in rows:
        if r["kind"] not in ABOUT_KINDS:
            continue
        where = here.get(r["id"])
        disks.append({"name": r["name"], "kind": r["kind"], "location": where,
                      "there": bool(where) and os.path.isdir(where)})
    return {"version": version(), "build_date": build_date(), "database": str(db.path),
            "disks": disks, "settings_folder": str(storage.app_settings_dir()), "log_folder": log_folder(),
            "system": system()}
