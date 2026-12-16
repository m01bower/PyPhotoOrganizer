"""Reading what a photo, a copy or a sidecar holds, for the merge.

What: the details of an archived photo (from the tables that keep them), of a photo not yet
filed (its kept copy's tags plus the merge decisions already made), of one copy or one sidecar
(their tags as read at import), and the PhotoSummary every list shows.
Why: the merge compares the same details whatever they are kept in (Spec 3, Metadata merge).
Outcome: plain dicts in the shape _fields uses; nothing here writes.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any

from core.contracts.shapes import PhotoSummary
from core.merge import _fields

_DATE_SOURCES = {"camera", "iptc", "xmp", "video", "gps", "sidecar", "filename", "folder", "neighbours", "os",
                 "operator"}


def folder_of(source_path: str) -> str:
    """The folder a file was read from, in the stored form (forward slashes). History only."""
    p = PureWindowsPath(source_path) if "\\" in source_path else PurePosixPath(source_path)
    return str(p.parent).replace("\\", "/")


def file_name_of(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def current_revision(conn: sqlite3.Connection, photo_id: int) -> sqlite3.Row | None:
    """The photo's current archive file (the revision no newer one points back to)."""
    return conn.execute(
        "SELECT * FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS "
        "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) ORDER BY rowid DESC LIMIT 1",
        (photo_id,)).fetchone()


def kept_copy(conn: sqlite3.Connection, photo_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM ImportStaging WHERE photo_id = ? AND is_kept = 1 ORDER BY id DESC LIMIT 1",
                        (photo_id,)).fetchone()


def in_vault(conn: sqlite3.Connection, photo_id: int) -> bool:
    return conn.execute("SELECT 1 FROM DeletedFiles WHERE photo_id = ? AND is_restored = 0 LIMIT 1",
                        (photo_id,)).fetchone() is not None


def copy_details(conn: sqlite3.Connection, staging_id: int) -> dict[str, Any]:
    """What one copy's own file held, as read at import."""
    rows = conn.execute("SELECT tag_group, tag_name, value FROM MetadataEvidence WHERE staging_id = ? "
                        "AND origin = 'file' ORDER BY id", (staging_id,)).fetchall()
    d = _fields.details_from_tags([tuple(r) for r in rows])
    st = conn.execute("SELECT source_path FROM ImportStaging WHERE id = ?", (staging_id,)).fetchone()
    d["folder"] = folder_of(st["source_path"]) if st else None
    d["also_found_in"] = []
    d["size"] = _size_from_tags(rows)
    return d


def sidecar_details(conn: sqlite3.Connection, sidecar_id: int) -> dict[str, Any]:
    rows = conn.execute("SELECT tag_group, tag_name, value FROM MetadataEvidence WHERE sidecar_id = ? "
                        "AND origin = 'sidecar' ORDER BY id", (sidecar_id,)).fetchall()
    d = _fields.details_from_tags([tuple(r) for r in rows])
    d.update(folder=None, also_found_in=[], size=None)
    return d


def sidecars_of_copy(conn: sqlite3.Connection, staging_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT id, source_path FROM Sidecars WHERE staging_id = ? AND version_kind = 'original' "
                        "ORDER BY id", (staging_id,)).fetchall()


def _size_from_tags(rows: list[sqlite3.Row]) -> list[int] | None:
    w = next((r["value"] for r in rows if r["tag_name"] in ("ImageWidth", "ExifImageWidth")), None)
    h = next((r["value"] for r in rows if r["tag_name"] in ("ImageHeight", "ExifImageHeight")), None)
    try:
        return [int(float(w)), int(float(h))] if w and h else None
    except ValueError:
        return None


def latest_resolutions(conn: sqlite3.Connection, photo_id: int) -> dict[str, Any]:
    """The value each field took in the newest merge decision for the photo."""
    out: dict[str, Any] = {}
    for r in conn.execute("SELECT field, value_taken FROM MetadataResolutions WHERE photo_id = ? ORDER BY id",
                          (photo_id,)):
        out[r["field"]] = json.loads(r["value_taken"]) if r["value_taken"] is not None else None
    return out


def photo_details(conn: sqlite3.Connection, photo_id: int) -> dict[str, Any]:
    """Everything the merge compares for one photo.

    Archived photos: the tables that keep each detail. Photos not yet filed: their kept copy's
    tags with the merge decisions already made on top (the archive applies them when it files)."""
    cur = current_revision(conn, photo_id)
    kept = kept_copy(conn, photo_id)
    base = copy_details(conn, kept["id"]) if kept else {f: None for f, _ in _fields.ROWS} | {
        "tags": [], "albums": [], "favourite": False, "other": {}, "private": [], "also_found_in": []}
    base.update({k: v for k, v in latest_resolutions(conn, photo_id).items() if k not in ("folder", "size")})
    if cur is None:
        if kept and kept["file_size"]:
            base["file_bytes"] = kept["file_size"]
        return base
    f = conn.execute("SELECT * FROM PhotoFields WHERE photo_id = ?", (photo_id,)).fetchone()
    if f is not None:
        base.update(taken=f["taken_local"], caption=f["caption"], title=f["title"], lens=f["lens"],
                    camera=_fields.camera_text(f["camera_make"], f["camera_model"]),
                    size=[f["width"], f["height"]] if f["width"] and f["height"] else None)
    m = conn.execute("SELECT rating FROM PhotoMarks WHERE photo_id = ?", (photo_id,)).fetchone()
    base["rating"] = m["rating"] if m and m["rating"] else None
    base["favourite"] = conn.execute(
        "SELECT 1 FROM TriageActions WHERE photo_id = ? AND action_type = 'favorite' AND unmarked_timestamp IS NULL",
        (photo_id,)).fetchone() is not None
    base["tags"] = _fields.tidy_tags([r[0] for r in conn.execute(
        "SELECT tag_path FROM PhotoTags WHERE photo_id = ? AND removed_timestamp IS NULL", (photo_id,))])
    base["albums"] = sorted({r[0] for r in conn.execute(
        "SELECT album_id FROM AlbumMembers WHERE photo_id = ? UNION SELECT album_id FROM AlbumPhotos WHERE photo_id = ?",
        (photo_id, photo_id))})
    g = conn.execute("SELECT * FROM PhotoGPS WHERE photo_id = ? AND status = 'approved'", (photo_id,)).fetchone()
    base["place"] = None if g is None or g["latitude"] is None else {
        "lat": g["latitude"], "lon": g["longitude"], "digits": _fields._digits(repr(g["latitude"])),
        "city": g["city"], "region": g["region"], "country": g["country"]}
    folders = conn.execute("SELECT folder_path, is_original FROM PhotoFolders WHERE photo_id = ? ORDER BY id",
                           (photo_id,)).fetchall()
    base["folder"] = next((r[0] for r in folders if r[1]), base.get("folder"))
    base["also_found_in"] = [r[0] for r in folders if not r[1]]
    base["file_bytes"] = cur["file_size"]
    return base


def album_names(conn: sqlite3.Connection, ids: list[int]) -> list[str]:
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    names = dict(conn.execute(f"SELECT id, album_name FROM Albums WHERE id IN ({marks})", ids).fetchall())
    return [names.get(i, str(i)) for i in ids]


def summary(conn: sqlite3.Connection, photo_id: int) -> PhotoSummary:
    cur = current_revision(conn, photo_id)
    kept = kept_copy(conn, photo_id)
    f = conn.execute("SELECT media_kind, taken_local FROM PhotoFields WHERE photo_id = ?", (photo_id,)).fetchone()
    marks = conn.execute("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (photo_id,)).fetchone()
    actions = {r[0] for r in conn.execute("SELECT action_type FROM TriageActions WHERE photo_id = ? "
                                          "AND unmarked_timestamp IS NULL", (photo_id,))}
    review = conn.execute("SELECT review_status FROM UnreliableDates WHERE photo_id = ? ORDER BY id DESC LIMIT 1",
                          (photo_id,)).fetchone()
    pid = conn.execute("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (photo_id,)).fetchone()
    taken = None
    if f is not None and f["taken_local"]:
        source = cur["date_source"] if cur is not None and cur["date_source"] in _DATE_SOURCES else "camera"
        taken = {"value": f["taken_local"], "precision": (cur["date_precision"] if cur is not None else None) or
                 _precision(f["taken_local"]), "source": source}
    elif kept is not None and kept["suggested_date"]:
        taken = {"value": kept["suggested_date"], "precision": kept["date_precision"] or
                 _precision(kept["suggested_date"]), "source": "camera", "is_limit": bool(kept["date_is_limit"])}
    stage = "in_vault" if in_vault(conn, photo_id) else "archived" if cur is not None else "queued"
    name = file_name_of(cur["relative_path"] or cur["file_name"]) if cur is not None else \
        (kept["original_filename"] if kept is not None else "")
    return {  # type: ignore[typeddict-item]
        "photo_id": photo_id, "file_name": name,
        "media_kind": (f["media_kind"] if f is not None else None) or (kept["media_kind"] if kept else None) or "photo",
        "taken": taken, "rating": marks["rating"] if marks else 0, "colour_label": marks["color_label"] if marks else None,
        "favourite": "favorite" in actions, "red_x": "delete" in actions,
        "review_status": review[0] if review else None,
        "date_level": (cur["date_level"] if cur is not None else None) or (kept["date_level"] if kept else None),
        "stage": stage, "thumbnail_version": pid[0] if pid else 1,
        "file_hash": (cur["file_hash"] if cur is not None else None) or (kept["file_hash"] if kept else "") or "",
    }


def _precision(value: str) -> str:
    return "time" if "T" in value else {4: "year", 7: "month"}.get(len(value), "day")
