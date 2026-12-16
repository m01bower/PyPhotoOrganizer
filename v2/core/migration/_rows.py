"""Turning one row of today's database into its version 2 row.

What: copy the columns both schemas share, leave out the dropped ones, and
fill what version 2 adds: photo IDs, storage roots, relative paths, review
status and the album settings that keep today's behaviour.
Why: Spec 2 copies every table with its names and meanings; only the changes
it lists (rows 3 to 6, 9 and 11) and the new columns differ.
Outcome: transform(table, row) gives the values to insert and notes for the
report (a name made unique, a path that could not be made relative, ...).
"""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from core.migration import _plan

DATE_TIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}):(\d{2}))?")


def norm(path: str) -> str:
    return unicodedata.normalize("NFC", path.replace("\\", "/")).rstrip("/")


def relative_to(path: str | None, base: str | None) -> str | None:
    """path relative to base, forward slashes; None when path is not inside base.
    Windows-style paths (a drive letter) compare without case, as Windows does."""
    if not path or not base:
        return None
    p, b = norm(path), norm(base)
    windows = bool(re.match(r"^[A-Za-z]:/", b))
    if (p.lower() if windows else p).startswith((b.lower() if windows else b) + "/"):
        rel = p[len(b) + 1:]
        if rel and all(part not in ("", ".", "..") for part in rel.split("/")):
            return rel
    return None


def taken_local(value: str | None) -> tuple[str | None, str | None]:
    """Today's create_datetime as version 2's taken date and its precision. Year 1000 is today's "no date"."""
    m = DATE_TIME.match(value or "")
    if not m or m.group(1) == _plan.NO_DATE_YEAR:
        return None, None
    if m.group(4) is None:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}", "day"
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}T{m.group(4)}:{m.group(5)}:{m.group(6)}", "time"


def review_status(row: dict[str, Any]) -> str:
    """D-02: today's corrected date and reorganize flag say where the review is."""
    if not row.get("corrected_date"):
        return "Pending"
    return "Corrected" if row.get("needs_reorganization") else "Reorganized"


def media_kind(name: str | None, storage_type: str | None) -> str:
    if storage_type == "video_archive":
        return "video"
    return "video" if os.path.splitext(name or "")[1].lower() in _plan.VIDEO_ENDINGS else "photo"


@dataclass
class Context:
    """What the transforms need: roots made in the prepare step, photo IDs, and names made unique."""
    kinds: dict[str, int]                         # root kind -> root ID (archive, video, ...)
    locations: dict[int, str]                     # root ID -> its place on this computer
    source_roots: dict[int, int]                  # SourceDirectories.id -> root ID
    album_roots: dict[int, int]                   # Albums.id -> root ID
    album_parent: dict[int, int]                  # sub-album ID -> parent album ID
    renamed: dict[str, dict[int, str]]            # table -> rowid -> new name
    photo_id: dict[str, int] = field(default_factory=dict)
    session_of: dict[str, str] = field(default_factory=dict)
    photo_root: dict[str, int | None] = field(default_factory=dict)

    def locate(self, path: str | None, kinds: tuple[str, ...]) -> tuple[int | None, str | None]:
        """The root (of the given kinds, in that order) holding a full path, and the path relative to it."""
        for kind in kinds:
            rid = self.kinds.get(kind)
            rel = relative_to(path, self.locations.get(rid)) if rid else None
            if rel:
                return rid, rel
        return None, None


FILE_KINDS = ("prior_revision", "video", "archive")
"""Today's PathResolver order: prior revisions, then videos, then the archive."""


def transform(table: str, row: dict[str, Any], keep: list[str], cx: Context) -> tuple[dict[str, Any], list[str]]:
    """The version 2 values for one row (only the columns in keep are copied) and notes for the report."""
    out = {c: row[c] for c in keep}
    notes: list[str] = []
    fn = _SPECIAL.get(table)
    if fn is not None:
        fn(row, out, notes, cx)
    name_col = _plan.UNIQUE_NAMES.get(table)
    if name_col and row["_rowid_"] in cx.renamed.get(table, {}):
        out[name_col] = cx.renamed[table][row["_rowid_"]]
        notes.append(f"name {row[name_col]!r} is already used with other capitals; renamed {out[name_col]!r}")
    return out, notes


def _unique_photos(row: dict[str, Any], out: dict[str, Any], notes: list[str], cx: Context) -> None:
    h = row["file_hash"]
    out["photo_id"] = cx.photo_id[h]
    out["import_session_id"] = cx.session_of.get(h)
    kind = _plan.STORAGE_TYPE_KIND.get(row.get("storage_type") or "")
    if row.get("relative_path"):
        out["root_id"] = cx.kinds.get(kind) if kind else None
        if out["root_id"] is None:
            notes.append(f"storage type {row.get('storage_type')!r} has no storage root; the file cannot be found")
        return
    rid, rel = cx.locate(row.get("file_name"), FILE_KINDS)
    if rid is None:
        out["root_id"] = None
        notes.append(f"no relative path, and {row.get('file_name')!r} is outside every archive; the file "
                     "cannot be found")
        return
    kind_of = {v: k for k, v in cx.kinds.items()}[rid]
    out["root_id"], out["relative_path"] = rid, rel
    out["storage_type"] = {"video": "video_archive"}.get(kind_of, kind_of)
    notes.append(f"relative path {rel!r} made from the full file name")


def _albums(row: dict[str, Any], out: dict[str, Any], notes: list[str], cx: Context) -> None:
    rid = cx.album_roots.get(row["id"])
    out.update(storage_root_id=rid, parent_id=cx.album_parent.get(row["id"]), membership="hand_picked",
               export_enabled=1 if rid else 0, target_type="folder" if rid else None,
               target_ref=str(rid) if rid else None, copy_name_mode="archive")
    if rid is None:
        notes.append("the album has no copy folder; it is kept without export settings")


def _source_directories(row: dict[str, Any], out: dict[str, Any], notes: list[str], cx: Context) -> None:
    out["root_id"] = cx.source_roots[row["id"]]


def _album_photos(row: dict[str, Any], out: dict[str, Any], notes: list[str], cx: Context) -> None:
    out["photo_id"] = cx.photo_id.get(row["file_hash"])
    out["copied_version"] = row["file_hash"]
    if not row.get("relative_album_path"):
        rid = cx.album_roots.get(row["album_id"])
        rel = relative_to(row.get("album_file_path"), cx.locations.get(rid)) if rid else None
        out["relative_album_path"] = rel
        notes.append(f"relative album path {rel!r} made from the full path" if rel else
                     f"the copy {row.get('album_file_path')!r} is outside the album's folder")


def _unreliable_dates(row: dict[str, Any], out: dict[str, Any], notes: list[str], cx: Context) -> None:
    h = row["file_hash"]
    out["photo_id"] = cx.photo_id.get(h)
    out["review_status"] = review_status(row)
    rid, _ = cx.locate(row.get("archive_path"), FILE_KINDS)
    out["root_id"] = rid or cx.photo_root.get(h)
    if row.get("original_archive_path"):
        orid, rel = cx.locate(row["original_archive_path"], FILE_KINDS)
        if rel and orid == out["root_id"]:
            out["original_archive_path"] = rel
        else:
            out["original_archive_path"] = None
            notes.append(f"original archive path {row['original_archive_path']!r} is not inside the photo's "
                         "storage root; not kept")
    if not row.get("relative_archive_path") and row.get("archive_path"):
        out["relative_archive_path"] = cx.locate(row["archive_path"], FILE_KINDS)[1]


def _deleted_files(row: dict[str, Any], out: dict[str, Any], notes: list[str], cx: Context) -> None:
    out["photo_id"] = cx.photo_id.get(row["file_hash"])
    kind = _plan.STORAGE_TYPE_KIND.get(row.get("archive_storage_type") or "")
    arid, arel = cx.locate(row.get("original_archive_path"), (kind,) if kind else FILE_KINDS)
    out["archive_root_id"] = arid or (cx.kinds.get(kind) if kind else None)
    out["vault_root_id"] = cx.kinds.get("delete_vault")
    if not row.get("relative_archive_path"):
        out["relative_archive_path"] = arel
    if not row.get("relative_vault_path"):
        out["relative_vault_path"] = relative_to(row.get("delete_vault_path"),
                                                 cx.locations.get(out["vault_root_id"] or 0))
        if out["relative_vault_path"] is None:
            notes.append(f"the vault copy {row.get('delete_vault_path')!r} is outside the delete vault")


def _triage(row: dict[str, Any], out: dict[str, Any], notes: list[str], cx: Context) -> None:
    out["photo_id"] = cx.photo_id.get(row["file_hash"])


_SPECIAL = {"UniquePhotos": _unique_photos, "Albums": _albums, "SourceDirectories": _source_directories,
            "AlbumPhotos": _album_photos, "UnreliableDates": _unreliable_dates, "DeletedFiles": _deleted_files,
            "TriageActions": _triage}


def unique_names(rows: list[tuple[int, str]]) -> dict[int, str]:
    """Rowid -> new name for names that clash ignoring case (the first keeps its name): 'Italy (2)'."""
    used = {n.lower() for _, n in rows}
    seen: set[str] = set()
    out: dict[int, str] = {}
    for rowid, name in rows:
        if name.lower() not in seen:
            seen.add(name.lower())
            continue
        n = 2
        while f"{name} ({n})".lower() in used or f"{name} ({n})".lower() in seen:
            n += 1
        out[rowid] = f"{name} ({n})"
        seen.add(out[rowid].lower())
    return out
