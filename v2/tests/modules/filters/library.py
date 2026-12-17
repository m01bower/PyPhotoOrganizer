"""Builds a photo library directly in the database for the filter engine's tests: add_photo() writes one
photo with any facts, for the rule tests and the speed test. (The shared sample library comes from
tests/sample_library.py.)
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

NOW = "2026-12-16T10:00:00Z"
def add_session(conn: sqlite3.Connection, session_id: str, start: str, device: str | None = None) -> None:
    conn.execute("INSERT OR IGNORE INTO ImportSession (session_id, start_timestamp, status, source_device) "
                 "VALUES (?, ?, 'completed', ?)", (session_id, start, device))


def add_photo(conn: sqlite3.Connection, photo_id: int, *, taken: str | None = None, media_kind: str = "photo",
              camera: str | None = None, folder: str = "D:/Photos", other_folders: tuple[str, ...] = (),
              session: str | None = None, rating: int = 0, label: str | None = None, favourite: bool = False,
              red_x: bool = False, tags: tuple[str, ...] = (), place: tuple[str, str, str] | None = None,
              latlon: tuple[float, float] | None = None, gps_precision: str = "exact", date_level: int | None = 1,
              date_score: int | None = 90, review: str | None = None, issues: tuple[str, ...] = (),
              stage: str = "archived", title: str | None = None, caption: str | None = None,
              file_name: str | None = None, file_size: int = 1000, in_vault: bool = False) -> None:
    """One photo with the facts given. stage 'queued' makes it wait for approval (ImportStaging only)."""
    file_hash = f"{photo_id:064x}"
    name = file_name or f"IMG_{photo_id:05d}.jpg"
    conn.execute("INSERT INTO PhotoIds (photo_id, first_hash, created_timestamp) VALUES (?, ?, ?)",
                 (photo_id, file_hash, NOW))
    conn.execute("INSERT INTO PhotoFields (photo_id, media_kind, camera_model, taken_local, title, caption) "
                 "VALUES (?, ?, ?, ?, ?, ?)", (photo_id, media_kind, camera, taken, title, caption))
    if stage == "archived":
        conn.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, "
                     "date_level, date_score, import_session_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (file_hash, file_size, name, f"{(taken or '0000')[:4]}/{name}", photo_id, date_level,
                      date_score, session))
    else:
        conn.execute("INSERT INTO ImportStaging (session_id, source_path, original_filename, media_kind, file_size, "
                     "file_hash, photo_id, is_kept, date_level, date_score, status, status_timestamp, step) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, 'Queued', ?, 'filed')",
                     (session, f"{folder}/{name}", name, media_kind, file_size, file_hash, photo_id, date_level,
                      date_score, NOW))
    conn.execute("INSERT INTO PhotoFolders (photo_id, folder_path, is_original, added_timestamp) VALUES (?, ?, 1, ?)",
                 (photo_id, folder, NOW))
    for other in other_folders:
        conn.execute("INSERT INTO PhotoFolders (photo_id, folder_path, is_original, added_timestamp) "
                     "VALUES (?, ?, 0, ?)", (photo_id, other, NOW))
    if rating or label:
        conn.execute("INSERT INTO PhotoMarks (photo_id, rating, color_label, changed_timestamp) VALUES (?, ?, ?, ?)",
                     (photo_id, rating, label, NOW))
    for action, on in (("favorite", favourite), ("delete", red_x)):
        if on and stage == "archived":
            conn.execute("INSERT INTO TriageActions (file_hash, action_type, marked_timestamp, photo_id) "
                         "VALUES (?, ?, ?, ?)", (file_hash, action, NOW, photo_id))
    for tag in tags:
        conn.execute("INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, added_timestamp) "
                     "VALUES (?, ?, ?, 'operator', ?)", (photo_id, tag.split("|")[-1], tag, NOW))
    if place or latlon:
        conn.execute("INSERT INTO PhotoGPS (photo_id, latitude, longitude, precision, status, method, country, "
                     "region, city, created_timestamp) VALUES (?, ?, ?, ?, 'approved', ?, ?, ?, ?, ?)",
                     (photo_id, latlon[0] if latlon else None, latlon[1] if latlon else None,
                      gps_precision if latlon else "area", "camera" if latlon else "place_name",
                      *(place or (None, None, None)), NOW))
    if review and stage == "archived":
        conn.execute("INSERT INTO UnreliableDates (file_hash, source_path, photo_id, date_level, review_status) "
                     "VALUES (?, ?, ?, ?, ?)", (file_hash, f"{folder}/{name}", photo_id, date_level, review))
    for issue in issues:
        conn.execute("INSERT INTO PhotoIssues (photo_id, issue, created_timestamp) VALUES (?, ?, ?)",
                     (photo_id, issue, NOW))
    if in_vault:
        conn.execute("INSERT INTO DeletedFiles (file_hash, deletion_timestamp, photo_id) VALUES (?, ?, ?)",
                     (file_hash, NOW, photo_id))


def add_album(conn: sqlite3.Connection, album_id: int, name: str, *, parent_id: int | None = None,
              membership: str = "hand_picked", rules: dict[str, Any] | None = None,
              members: tuple[int, ...] = (), suggest_filter_id: int | None = None) -> None:
    """A smart album (membership "filter") carries its own rules (CC-018)."""
    conn.execute("INSERT INTO Albums (id, album_name, created_timestamp, parent_id, membership, rules_json, "
                 "suggest_filter_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (album_id, name, NOW, parent_id, membership, json.dumps(rules) if rules is not None else None,
                  suggest_filter_id))
    for photo_id in members:
        conn.execute("INSERT INTO AlbumMembers (album_id, photo_id, added_timestamp) VALUES (?, ?, ?)",
                     (album_id, photo_id, NOW))


def add_saved_filter(conn: sqlite3.Connection, filter_id: int, name: str, f: dict[str, Any],
                     is_system: bool = False) -> None:
    conn.execute("INSERT INTO SavedQueries (id, name, query_json, is_system, created_date) VALUES (?, ?, ?, ?, ?)",
                 (filter_id, name, json.dumps(f), int(is_system), NOW))
