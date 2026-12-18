"""The copy beside a photo whose EXIF was stripped: Mylio's "<name>_display.jpeg" (CC-057).

What: sibling_of() finds "<stem>_display.jpeg" (or .jpg, any case) in the photo's own folder;
evidence() turns the copy's EXIF dates into MetadataEvidence lines (origin sidecar, group
"Sibling", no Sidecars row) with the copy's name (tag SiblingFile), which core.dates scores as
"Date from a copy beside the original".
Why: an iPhone's Apple Photos export through Mylio keeps the original with no EXIF at all, so
only its file date (the export day) is left; Mylio's display copy beside it still carries the
camera's DateTimeOriginal.
Outcome: the copy is only read, never filed or changed; it is imported as its own photo exactly as
before (it is a .jpeg). A .myb beside the photo stays a sidecar; its dates are edit times, never
used for the taken date.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from core.contracts.errors import invalid
from core.db.connection import utc_now
from core.imports._read import Evidence
from core.shared import exiftool, runtime, storage

GROUP = "Sibling"
"""core.dates._evidence.SIBLING_GROUP: the group the scorer reads."""
SUFFIXES = ("_display.jpeg", "_display.jpg")
DATE_TAGS = ("DateTimeOriginal", "CreateDate", "OffsetTimeOriginal")
EXIF_GROUPS = ("ExifIFD", "IFD0", "EXIF")
MAX_IDS = 10_000
SKIPPED_STATUSES = ("Unpaired", "Skipped", "Filtered")


class Folders:
    """Folder listings by lower-case name, each folder listed once (a folder that cannot be listed
    has no siblings)."""

    def __init__(self) -> None:
        self._names: dict[Path, dict[str, str]] = {}

    def names(self, folder: Path) -> dict[str, str]:
        if folder not in self._names:
            try:
                self._names[folder] = {n.lower(): n for n in os.listdir(folder)}
            except OSError:
                self._names[folder] = {}
        return self._names[folder]


def sibling_of(path: Path, folders: Folders) -> Path | None:
    """The display copy beside the file, or None (a display copy has none of its own)."""
    stem = path.stem
    if any(path.name.lower().endswith(s) for s in SUFFIXES):
        return None
    names = folders.names(path.parent)
    for suffix in SUFFIXES:
        found = names.get((stem + suffix).lower())
        if found is not None:
            return path.parent / found
    return None


def evidence(tags: dict[str, Any], sibling: Path) -> list[Evidence]:
    """The copy's EXIF dates as evidence lines; empty when it has no taken date."""
    found: dict[str, str] = {}
    for key, value in tags.items():
        group, _, name = key.rpartition(":")
        if name in DATE_TAGS and group in EXIF_GROUPS and value not in (None, "") and name not in found:
            found[name] = str(value)
    if "DateTimeOriginal" not in found and "CreateDate" not in found:
        return []
    return [Evidence("sidecar", GROUP, name, value, sidecar_path=str(sibling))
            for name, value in [*found.items(), ("SiblingFile", sibling.name)]]


# -- photos imported before (imports.run_read_siblings) --------------------------------


def _path(db: Any, row: sqlite3.Row, roots: dict[int, Path | None]) -> Path:
    """Where the file was imported from: its source root on this machine, else the path it was found at."""
    rid = row["source_root_id"] if "source_root_id" in row.keys() else None
    rel = row["source_relative_path"] if "source_relative_path" in row.keys() else None
    if rid is not None and rel:
        if rid not in roots:
            try:
                roots[rid] = storage.root_location(db, rid)
            except Exception:  # noqa: BLE001 - a root with no place here: fall back on the path found
                roots[rid] = None
        if roots[rid] is not None:
            return storage.resolve(db, rid, rel)
    return Path(row["source_path"])


def read_for_photos(photo_ids: Any) -> list[int]:
    if not isinstance(photo_ids, list) or len(photo_ids) > MAX_IDS or any(
            not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise invalid("photo_ids", f"a list of at most {MAX_IDS:,} photo IDs")
    db = runtime.db()
    ids = list(dict.fromkeys(photo_ids))
    rows: list[sqlite3.Row] = []
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        rows += db.query(
            f"SELECT s.*, EXISTS (SELECT 1 FROM MetadataEvidence e WHERE e.staging_id = s.id AND e.tag_group = ?) "
            f"AS has_sibling FROM ImportStaging s WHERE s.photo_id IN ({','.join('?' * len(chunk))}) "
            f"AND s.step != 'failed' AND s.status NOT IN ({','.join('?' * len(SKIPPED_STATUSES))}) ORDER BY s.id",
            [GROUP, *chunk, *SKIPPED_STATUSES])
    done = {r["photo_id"] for r in rows if r["has_sibling"]}
    folders, roots = Folders(), {}
    todo: list[tuple[sqlite3.Row, Path]] = []
    for r in rows:
        if r["has_sibling"] or r["photo_id"] in done:
            continue
        sibling = sibling_of(_path(db, r, roots), folders)
        if sibling is not None:
            todo.append((r, sibling))
    if not todo:
        return sorted(done)
    tags = exiftool.read_tags([s for _, s in todo])
    now = utc_now()
    lines = []
    for (r, sibling), t in zip(todo, tags):
        for e in evidence(t, sibling):
            lines.append((r["session_id"], r["id"], r["photo_id"], r["source_path"], r["file_hash"], e.origin,
                          e.sidecar_path, e.tag_group, e.tag_name, e.value, now))
            done.add(r["photo_id"])
    if lines:
        db.write(lambda conn: conn.executemany(
            "INSERT INTO MetadataEvidence (session_id, staging_id, photo_id, source_path, file_hash, origin, "
            "sidecar_path, tag_group, tag_name, value, read_timestamp) VALUES (?,?,?,?,?,?,?,?,?,?,?)", lines))
    return sorted(done)
