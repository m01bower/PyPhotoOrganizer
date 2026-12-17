"""C1 import settings: media endings, sidecar endings, speed and folder names to skip.

What: read and change the four import settings, kept in DatabaseMetadata
(file_endings, sidecar_extensions, import_speed, and ignored_directories for
the skipped folder names).
Why: the folder walk (step 1) and the Settings > Import page share one source
of truth.
Outcome: each change goes through the audit route; a value already set is not
a change.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.imports.service import DEFAULT_SKIPPED_FOLDERS, ImportSettings, ImportSpeed
from core.shared import audit_route, runtime

SPEEDS = ("background", "normal", "full")
RAW_ENDINGS = frozenset({".cr2", ".cr3", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".dng", ".orf", ".rw2", ".raf",
                         ".pef", ".srw", ".raw", ".rwl", ".3fr", ".erf", ".kdc", ".mrw", ".x3f", ".iiq"})
VIDEO_ENDINGS = frozenset({".mov", ".mp4", ".m4v", ".3gp", ".avi", ".mkv", ".webm", ".mts", ".m2ts", ".wmv",
                           ".asf", ".mpg", ".mpeg"})

# DatabaseMetadata column for each setting. Only these columns are C1's to change.
_COLUMNS = {"file_endings": "file_endings", "sidecar_extensions": "sidecar_extensions",
            "import_speed": "import_speed", "skipped_folder_names": "ignored_directories"}


@dataclass(frozen=True)
class Settings:
    file_endings: tuple[str, ...]
    sidecar_extensions: tuple[str, ...]
    import_speed: str
    skipped_folder_names: tuple[str, ...]


def load() -> Settings:
    row = runtime.db().query_one(
        "SELECT file_endings, sidecar_extensions, import_speed, ignored_directories FROM DatabaseMetadata "
        "WHERE id = 1")
    assert row is not None
    skipped = tuple(json.loads(row[3] or "[]"))
    if not skipped and not _edited("skipped_folder_names"):
        skipped = DEFAULT_SKIPPED_FOLDERS      # a new database, or one whose list was never edited
    return Settings(tuple(json.loads(row[0])), tuple(json.loads(row[1])), row[2], skipped)


def _edited(setting: str) -> bool:
    return runtime.db().query_one("SELECT 1 FROM ChangeLog WHERE target_type = 'setting' AND target_id = ? LIMIT 1",
                                  (setting,)) is not None


def get(ctx: RequestContext) -> ImportSettings:
    s = load()
    return {"file_endings": list(s.file_endings), "sidecar_extensions": list(s.sidecar_extensions),
            "import_speed": s.import_speed, "skipped_folder_names": list(s.skipped_folder_names)}  # type: ignore[typeddict-item]


def _save(ctx: RequestContext, setting: str, new: Any) -> None:
    column = _COLUMNS[setting]

    def write(conn: Any) -> None:
        old_raw = conn.execute(f"SELECT {column} FROM DatabaseMetadata WHERE id = 1").fetchone()[0]
        old = old_raw if setting == "import_speed" else json.loads(old_raw or "[]")
        if setting == "skipped_folder_names" and not old and not _edited(setting):
            old = list(DEFAULT_SKIPPED_FOLDERS)    # the list the operator saw and changed
        if audit_route.record_change(ctx, conn, "setting", setting, "value", old, new) is None:
            return
        stored = new if setting == "import_speed" else json.dumps(new)
        conn.execute(f"UPDATE DatabaseMetadata SET {column} = ? WHERE id = 1", (stored,))
    runtime.db().write(write)


def _endings(endings: Any) -> list[str]:
    if not isinstance(endings, list):
        raise invalid("endings", "must be a list of file endings")
    out: list[str] = []
    for e in endings:
        if not isinstance(e, str) or not e.strip().strip("."):
            raise invalid("endings", "an ending cannot be empty")
        e = e.strip().lower()
        e = e if e.startswith(".") else "." + e
        if e not in out:
            out.append(e)
    return out


def set_file_endings(ctx: RequestContext, endings: list[str]) -> list[str]:
    new = _endings(endings)
    if not new:
        raise invalid("endings", "at least one file ending is needed")
    raw = RAW_ENDINGS.intersection(new)
    if raw:
        raise invalid("endings", f"RAW files are for a later version: {', '.join(sorted(raw))}")
    both = set(new) & set(load().sidecar_extensions)
    if both:
        raise invalid("endings", f"also a sidecar ending: {', '.join(sorted(both))}")
    _save(ctx, "file_endings", new)
    return new


def set_sidecar_extensions(ctx: RequestContext, endings: list[str]) -> list[str]:
    new = _endings(endings)
    both = set(new) & set(load().file_endings)
    if both:
        raise invalid("endings", f"also a media ending: {', '.join(sorted(both))}")
    _save(ctx, "sidecar_extensions", new)
    return new


def set_import_speed(ctx: RequestContext, speed: ImportSpeed) -> ImportSpeed:
    if speed not in SPEEDS:
        raise invalid("speed", "must be background, normal or full")
    _save(ctx, "import_speed", speed)
    return speed


def set_skipped_folder_names(ctx: RequestContext, names: list[str]) -> list[str]:
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise invalid("names", "must be a list of folder names")
    out: list[str] = []
    for n in names:
        n = n.strip()
        if "/" in n or "\\" in n:
            raise invalid("names", "a folder name cannot contain a slash")
        if n and n not in out:
            out.append(n)
    _save(ctx, "skipped_folder_names", out)
    return out
