"""Exported copies coming back through an import, known by their birth certificate (CC-080).

What: every copy export writes carries the private XMP-pyphoto PhotoID, LibraryID and Exported
(in the image, or in the .xmp beside a RAW file or video). The read step keeps them as
MetadataEvidence of the file (origin file or sidecar). A file whose certificate names THIS library
(DatabaseMetadata.library_id) and an archived photo N is a copy of photo N:
- exported_copy: its bytes or its pixels are still as the app wrote them for photo N (ExportLog
  exported_checksum or pixel_hash, the copy's import content hash);
- edited_elsewhere: its pixels changed since (edited in another program): offered as "Keep as a new
  version of this photo" (checkout.approve_new_version);
- new_version: it was kept as the photo's new version (it is a check_in revision of photo N now).
A certificate from another library, one naming no archived photo, or none at all (removed by
another program: "then it's on them") is ignored, and the file is matched as any other.
Why: an exported edited copy is never a new photo and never a mystery duplicate.
Outcome: marker() and kind() for the group step; find() for screens' shapes and checkout.
No column holds any of this: it is worked out again from MetadataEvidence and ExportLog.
"""
from __future__ import annotations

import sqlite3
from typing import Any

PRIVATE = "XMP-pyphoto"


def library_id(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT library_id FROM DatabaseMetadata WHERE id = 1").fetchone()
    return str(row[0]) if row and row[0] else None


def marker(conn: sqlite3.Connection, staging_id: int, library: str | None) -> tuple[int, str | None] | None:
    """(photo ID, export time) from the file's birth certificate when it names this library and an
    archived photo; else None. The file's own tags come before its sidecar's."""
    if not library:
        return None
    rows = conn.execute(
        "SELECT origin, tag_name, value FROM MetadataEvidence WHERE staging_id = ? AND tag_group = ? "
        "AND tag_name IN ('PhotoID', 'LibraryID', 'Exported') AND origin IN ('file', 'sidecar') "
        "ORDER BY origin = 'file' DESC, id", (staging_id, PRIVATE)).fetchall()
    for origin in ("file", "sidecar"):
        tags: dict[str, Any] = {}
        for r in rows:
            if r["origin"] == origin:
                tags.setdefault(r["tag_name"], r["value"])
        if tags.get("LibraryID") != library:
            continue
        try:
            pid = int(str(tags.get("PhotoID")).strip())
        except ValueError:
            continue
        archived = conn.execute("SELECT 1 FROM UniquePhotos WHERE photo_id = ? LIMIT 1", (pid,)).fetchone()
        if archived is not None:
            return pid, tags.get("Exported")
    return None


def current_hash(conn: sqlite3.Connection, pid: int) -> str | None:
    """The photo's current archive file (its newest revision)."""
    row = conn.execute("SELECT u.file_hash FROM UniquePhotos u WHERE u.photo_id = ? AND NOT EXISTS "
                       "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
                       "ORDER BY u.revision_timestamp DESC, u.rowid DESC LIMIT 1", (pid,)).fetchone()
    return str(row[0]) if row else None


def kind(conn: sqlite3.Connection, pid: int, file_hash: str | None, content_hash: str | None) -> str:
    """exported_copy, edited_elsewhere or new_version (see the module notes)."""
    if file_hash and conn.execute("SELECT 1 FROM UniquePhotos WHERE photo_id = ? AND file_hash = ? "
                                  "AND revision_reason = 'check_in'", (pid, file_hash)).fetchone():
        return "new_version"
    same = conn.execute(
        "SELECT 1 FROM ExportLog WHERE photo_id = ? AND (exported_checksum = ? OR (? IS NOT NULL AND pixel_hash = ?)) "
        "LIMIT 1", (pid, file_hash, content_hash, content_hash)).fetchone()
    return "exported_copy" if same else "edited_elsewhere"


def find(conn: sqlite3.Connection, file_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Each of these import files that is an exported copy of this library's photo it is filed with:
    file_id -> {file_id, photo_id, kind, exported}."""
    library = library_id(conn)
    out: dict[int, dict[str, Any]] = {}
    if not library:
        return out
    for fid in dict.fromkeys(file_ids):
        row = conn.execute("SELECT id, photo_id, file_hash, content_hash FROM ImportStaging WHERE id = ?",
                           (fid,)).fetchone()
        if row is None or row["photo_id"] is None:
            continue
        m = marker(conn, row["id"], library)
        if m is None or m[0] != row["photo_id"]:
            continue
        out[fid] = {"file_id": fid, "photo_id": m[0], "kind": kind(conn, m[0], row["file_hash"], row["content_hash"]),
                    "exported": m[1]}
    return out
