"""Rows and files the merge tests need: an import session with copies read by ExifTool, and
archived photos with their details, files on disk and duplicate groups."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from core.shared import exiftool, runtime, storage
from tests.photo_factory import make_photo

NOW = "2026-12-16T10:00:00Z"


def _db():
    return runtime.db()


def session(session_id: str = "2026-12-16_001") -> str:
    _db().write(lambda c: c.execute("INSERT INTO ImportSession (session_id, start_timestamp) VALUES (?, ?)",
                                    (session_id, NOW)))
    return session_id


def photo_id(first_hash: str) -> int:
    return _db().write(lambda c: c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
                                           (first_hash, NOW)).lastrowid)


def _evidence(c, session_id: str, staging_id: int | None, pid: int | None, path: Path, origin: str,
              sidecar_id: int | None = None) -> None:
    [tags] = exiftool.read_tags([path])
    for key, value in tags.items():
        if key == "SourceFile":
            continue
        group, _, name = key.rpartition(":")
        values = value if isinstance(value, list) else [value]
        text = json.dumps([str(v) for v in values]) if isinstance(value, list) else str(value)
        c.execute("INSERT INTO MetadataEvidence (session_id, staging_id, photo_id, source_path, origin, sidecar_id, "
                  "tag_group, tag_name, value, read_timestamp) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (session_id, staging_id, pid, str(path), origin, sidecar_id, group or None, name, text, NOW))


def copy(session_id: str, path: Path, *, pid: int, group: str, score: int, step: str = "scored",
         status: str = "Staged", sidecar: Path | None = None, kept: bool = False, reason: str | None = None) -> int:
    """A staging row for a file made with make_photo, with every tag ExifTool reads as evidence."""
    data = path.read_bytes()

    def write(c) -> int:
        sid = c.execute(
            "INSERT INTO ImportStaging (session_id, source_path, original_filename, media_kind, file_size, file_hash, "
            "group_key, photo_id, own_date_score, status, status_timestamp, step, is_kept, keep_reason) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (session_id, str(path), path.name, "photo", len(data), hashlib.sha256(data).hexdigest(), group, pid, score,
             status, NOW, step, int(kept), reason)).lastrowid
        _evidence(c, session_id, sid, pid, path, "file")
        if sidecar is not None:
            body = sidecar.read_bytes()
            side_id = c.execute(
                "INSERT INTO Sidecars (session_id, staging_id, photo_id, source_path, kind, link_strength, content, "
                "sha256, size, read_timestamp) VALUES (?,?,?,?, 'xmp', 'locked', ?, ?, ?, ?)",
                (session_id, sid, pid, str(sidecar), body, hashlib.sha256(body).hexdigest(), len(body), NOW)).lastrowid
            _evidence(c, session_id, sid, pid, sidecar, "sidecar", side_id)
        return sid
    return _db().write(write)


def roots(tmp: Path) -> tuple[int, int]:
    """An archive root and a delete vault root, both located on this machine."""
    def write(c) -> tuple[int, int]:
        ids = []
        for kind in ("archive", "delete_vault"):
            rid = c.execute("INSERT INTO StorageRoots (kind, name, position, created_timestamp) VALUES (?, ?, 1, ?)",
                            (kind, kind, NOW)).lastrowid
            (tmp / kind).mkdir(parents=True, exist_ok=True)
            c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                      (rid, storage.machine_id(), str(tmp / kind)))
            ids.append(rid)
        return ids[0], ids[1]
    return _db().write(write)


def archived(tmp: Path, root_id: int, name: str, *, size: tuple[int, int] = (1200, 900), caption: str | None = None,
             rating: int = 0, tags: list[str] = (), folder: str = "D:/Cards/2019", taken: str = "2019-06-14T10:00:00",
             gps: tuple[float, float] | None = None, title: str | None = None) -> int:
    """An archived photo: a real file in the archive root plus its UniquePhotos, PhotoFields and detail rows."""
    rel = f"2019/06/14/{name}"
    path = make_photo(tmp / "archive" / rel, size=size, seed=name)
    data = path.read_bytes()
    fh = hashlib.sha256(data).hexdigest()
    pid = photo_id(fh)

    def write(c) -> None:
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, photo_id, root_id, relative_path, "
                  "date_source, date_score) VALUES (?,?,?,?,?,?, 'camera', 95)", (fh, len(data), name, pid, root_id, rel))
        c.execute("INSERT INTO PhotoFields (photo_id, media_kind, caption, title, camera_make, camera_model, width, "
                  "height, taken_local) VALUES (?, 'photo', ?, ?, 'Canon', 'Canon EOS 80D', ?, ?, ?)",
                  (pid, caption, title, size[0], size[1], taken))
        if rating:
            c.execute("INSERT INTO PhotoMarks (photo_id, rating, changed_timestamp) VALUES (?, ?, ?)", (pid, rating, NOW))
        for t in tags:
            c.execute("INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, added_timestamp) "
                      "VALUES (?, ?, ?, 'imported', ?)", (pid, t.split("|")[-1], t, NOW))
        c.execute("INSERT INTO PhotoFolders (photo_id, folder_path, is_original, added_timestamp) VALUES (?, ?, 1, ?)",
                  (pid, folder, NOW))
        if gps:
            c.execute("INSERT INTO PhotoGPS (photo_id, latitude, longitude, precision, status, method, "
                      "created_timestamp) VALUES (?, ?, ?, 'exact', 'approved', 'camera', ?)", (pid, *gps, NOW))
    _db().write(write)
    return pid


def duplicate_group(members: list[int], bits: int = 0, kind: str = "duplicate") -> int:
    def write(c) -> int:
        gid = c.execute("INSERT INTO SimilarGroups (kind, pick_photo_id, created_timestamp) VALUES (?, ?, ?)",
                        (kind, members[0], NOW)).lastrowid
        for m in members:
            c.execute("INSERT INTO SimilarGroupMembers (group_id, photo_id, closeness_bits) VALUES (?, ?, ?)",
                      (gid, m, bits))
        return gid
    return _db().write(write)


def rows(sql: str, args: tuple[Any, ...] = ()) -> list[Any]:
    return _db().query(sql, args)


