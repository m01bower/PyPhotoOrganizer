"""The archive records of a filed photo (Spec 3, Steps 8 and 10; D-02 to D-04).

What: PhotoFields and PhotoFolders (written when a photo is filed or staged),
and UniquePhotos and UnreliableDates (written when it reaches the archive).
Why: the same records come from filing with review off and from approving a
waiting photo, so they are made in one place.
Outcome: functions that take the kept copy's ImportStaging row and write the
rows C5 owns, inside the caller's transaction.

Rules:
- Every value comes from what the import already read and scored (ImportStaging,
  MetadataEvidence, MetadataResolutions, DateEvidence); no file is read here.
- A HEIC, HEIF or AVIF photo's orientation is its container's turn (QuickTime:Rotation), not its EXIF
  flag, which the HEIF standard makes informative only (core.shared.heif).
- The original folder is never overwritten: a photo keeps its first original
  folder; every other folder a copy was found in is added as "also found in".
- A suggested date that is only a limit ("taken before 2026-12-19", a file's copy date, Level 5) is never
  the photo's date: the photo is filed undated, in 0000/00/00 (Spec 3, No date at all); the limit stays in
  its Needs review row.
- A photo needs a look when it has no date, a level below Good, or a date
  before 1900; it gets an UnreliableDates row, review status Pending (D-02).
"""
from __future__ import annotations

import json
import random
import sqlite3
import unicodedata
from typing import Any

from core.db.connection import utc_now
from core.shared import date_unknown, heif

# PhotoFields column -> tag names read at import, in order of preference.
_FIELD_TAGS: dict[str, tuple[str, ...]] = {
    "camera_make": ("Make",),
    "camera_model": ("Model",),
    "lens": ("LensModel", "Lens", "LensID"),
    "width": ("ImageWidth", "ExifImageWidth", "SourceImageWidth"),
    "height": ("ImageHeight", "ExifImageHeight", "SourceImageHeight"),
    "software": ("Software",),
    "orientation": ("Orientation",),
    "duration_seconds": ("Duration",),
    # XMP-dc:Title (the master), IPTC ObjectName, Windows' XPTitle (Explorer's Title box), then
    # XMP-photoshop:Headline (IPTC Headline) and XPSubject (Explorer's Subject box) (CC-071, CC-073).
    # When they differ the first wins; the others stay in the file, shown in All file information.
    "title": ("Title", "ObjectName", "XPTitle", "Headline", "XPSubject"),
    "caption": ("Description", "ImageDescription", "Caption-Abstract"),
    "taken_utc_offset": ("OffsetTimeOriginal", "OffsetTime"),
}
PARTIAL_CONFIRMED = (89, 2)
"""Score and level of a month or year a person confirmed: accepted, never Level 1 (D-29)."""
_NUMBERS = {"width": int, "height": int, "orientation": int, "duration_seconds": float}


def folder_of(source_path: str) -> str:
    """The folder a file was found in, as PhotoFolders keeps it (forward slashes, NFC)."""
    folder = unicodedata.normalize("NFC", source_path.replace("\\", "/")).rpartition("/")[0]
    return folder or "/"


def filed_date(row: Any) -> str | None:
    """The date a copy is filed under: its suggested date, or None when that is only a limit ("taken before")."""
    return None if row["date_is_limit"] else row["suggested_date"]


def needs_look(row: Any) -> bool:
    value, level = row["suggested_date"], row["date_level"]
    if person_decided(row):
        return False
    return not value or level is None or level >= 2 or value[:4] < "1900"


def person_decided(row: Any) -> bool:
    """A person decided the date: the one way an undated photo, a month or year, or a date before 1900 has
    score 100 at Level 1 (Date unknown, CC-082; a date given while the photo waited, CC-088). It is settled."""
    value = row["suggested_date"]
    return row["date_level"] == 1 and row["date_score"] == 100 and (
        not value or value[:4] < "1900" or row["date_precision"] in ("year", "month"))


def flag_reason(row: Any) -> str:
    value = row["suggested_date"]
    if value and value[:4] < "1900":
        return "before_1900"
    return f"date_level_{row['date_level'] or 5}" if value else "date_level_5"


def reason_text(row: Any) -> str | None:
    """Why a waiting photo needs a look, in plain words (None when it does not)."""
    value = filed_date(row)
    if person_decided(row):
        return None
    if not value:
        return "no date"
    if value[:4] < "1900":
        return "date before 1900"
    if row["conflicts"]:
        return "dates disagree"
    if row["sidecar_conflict"]:
        return "file and sidecar disagree"
    if row["date_precision"] in ("year", "month"):
        return "partial date"
    if row["date_level"] is None or row["date_level"] >= 2:
        return "date needs a look"
    return None


def date_family(conn: sqlite3.Connection, row: Any) -> str | None:
    """Where the suggested date came from; a Date unknown answer brought back by its marker (CC-082) is its
    own source (unknown_before_1900, unknown_before_1950, unknown), and so is what a person decided while the
    photo waited for approval (CC-088)."""
    given = date_unknown.given(conn, row["photo_id"])
    if given is not None and row["date_level"] == 1:
        return date_unknown.given_source(given[2])
    if row["date_level"] == 1:
        for (label,) in conn.execute("SELECT source_label FROM DateEvidence WHERE photo_id = ? AND family = 'operator' "
                                     "AND role = 'candidate'", (row["photo_id"],)).fetchall():
            kind = date_unknown.KIND_OF_LABEL.get(label)
            if kind:
                return date_unknown.SOURCE[kind]
    if not row["suggested_date"]:
        return None
    r = conn.execute("SELECT family FROM DateEvidence WHERE photo_id = ? AND date_value = ? AND role != 'ignored' "
                     "ORDER BY points DESC LIMIT 1", (row["photo_id"], row["suggested_date"])).fetchone()
    return r[0] if r else None


def fields(conn: sqlite3.Connection, row: Any) -> dict[str, Any]:
    """The PhotoFields values read for a copy (its MetadataEvidence), with the merge's resolutions."""
    tags: dict[str, str] = {}
    for r in conn.execute("SELECT tag_name, value FROM MetadataEvidence WHERE staging_id = ? AND value IS NOT NULL "
                          "ORDER BY origin != 'file', id", (row["id"],)):
        tags.setdefault(r[0], r[1])
    out: dict[str, Any] = {}
    for col, names in _FIELD_TAGS.items():
        value = next((tags[n] for n in names if tags.get(n) not in (None, "")), None)
        if value is not None and col in _NUMBERS:
            try:
                value = _NUMBERS[col](float(value))
            except ValueError:
                value = None
        out[col] = value
    for r in conn.execute("SELECT field, value_taken FROM MetadataResolutions WHERE photo_id = ? ORDER BY id",
                          (row["photo_id"],)):
        if r[0] in out and r[1] is not None:
            out[r[0]] = json.loads(r[1])
    if not out["orientation"] or not 1 <= out["orientation"] <= 8:
        out["orientation"] = 1
    if heif.is_heif(row["source_path"] or ""):
        # a HEIC is shown by its container's turn (the irot box, ExifTool's QuickTime:Rotation): its EXIF
        # flag is informative only, and wrong in a file that keeps its turn only in the container
        rot = conn.execute("SELECT value FROM MetadataEvidence WHERE staging_id = ? AND tag_group = 'QuickTime' "
                           "AND tag_name = 'Rotation' AND value IS NOT NULL ORDER BY origin != 'file', id LIMIT 1",
                           (row["id"],)).fetchone()
        out["orientation"] = heif.rotation_flag(rot[0] if rot else 0)
    return out


def write_photo_info(conn: sqlite3.Connection, row: Any, source_device: str | None) -> None:
    """PhotoFields and the source's owner (if the photo has no PhotoFields yet) and the kept copy's folder
    in PhotoFolders."""
    if conn.execute("SELECT 1 FROM PhotoFields WHERE photo_id = ?", (row["photo_id"],)).fetchone() is None:
        f = fields(conn, row)
        conn.execute(
            "INSERT INTO PhotoFields (photo_id, media_kind, title, caption, camera_make, camera_model, lens, width, "
            "height, software, orientation, duration_seconds, taken_local, taken_utc_offset) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (row["photo_id"], row["media_kind"] or "photo", f["title"], f["caption"], f["camera_make"],
             f["camera_model"], f["lens"], f["width"], f["height"], f["software"], f["orientation"],
             f["duration_seconds"], filed_date(row), f["taken_utc_offset"]))
        owner = conn.execute("SELECT owner_id FROM SourceDirectories WHERE root_id = ?",
                             (row["source_root_id"],)).fetchone() if row["source_root_id"] is not None else None
        if owner is not None:      # a new photo belongs to its source's owner (CC-004, D-39)
            conn.execute("UPDATE PhotoIds SET owner_id = ? WHERE photo_id = ?", (owner[0], row["photo_id"]))
    add_folder(conn, row, source_device, original=True)


def add_folder(conn: sqlite3.Connection, row: Any, source_device: str | None, original: bool) -> None:
    """Record a folder the photo was found in; it becomes the original folder only if it has none."""
    pid, folder = row["photo_id"], folder_of(row["source_path"])
    has_original = conn.execute("SELECT 1 FROM PhotoFolders WHERE photo_id = ? AND is_original = 1",
                                (pid,)).fetchone() is not None
    is_original = 1 if original and not has_original else 0
    existing = conn.execute("SELECT is_original FROM PhotoFolders WHERE photo_id = ? AND folder_path = ?",
                            (pid, folder)).fetchone()
    if existing is None:
        conn.execute("INSERT INTO PhotoFolders (photo_id, folder_path, source_device, is_original, "
                     "import_session_id, added_timestamp) VALUES (?,?,?,?,?,?)",
                     (pid, folder, source_device, is_original, row["session_id"], utc_now()))
    elif is_original and not existing[0]:
        conn.execute("UPDATE PhotoFolders SET is_original = 1 WHERE photo_id = ? AND folder_path = ?", (pid, folder))


def current_hash(conn: sqlite3.Connection, photo_id: int) -> str | None:
    """The file hash of the photo's current revision (the one no newer revision points back to)."""
    r = conn.execute("SELECT u.file_hash FROM UniquePhotos u WHERE u.photo_id = ? AND NOT EXISTS "
                     "(SELECT 1 FROM UniquePhotos v WHERE v.revised_photo = u.file_hash) "
                     "ORDER BY u.revision_timestamp DESC LIMIT 1", (photo_id,)).fetchone()
    return r[0] if r else None


def write_archived(conn: sqlite3.Connection, row: Any, root_id: int, rel: str, kind: str,
                   spot_check_rate: int, flag: bool = True) -> None:
    """UniquePhotos for a photo now in the archive (a new revision when the photo was there with other
    contents), and (flag) UnreliableDates when it needs a look or is picked for the spot check."""
    value = filed_date(row)
    parts = (value or "").split("T")[0].split("-") if value else []
    year, month, day = (parts + [None, None, None])[:3] if parts else ("0000", "00", "00")
    month, day = month or "00", day or "00"
    family = date_family(conn, row)
    previous = current_hash(conn, row["photo_id"])
    now = utc_now()
    look = needs_look(row)
    score, level = row["date_score"], row["date_level"]
    if family == "operator" and row["date_precision"] in ("year", "month") and date_unknown.given(conn, row["photo_id"]):
        score, level = PARTIAL_CONFIRMED
    conn.execute(
        "INSERT INTO UniquePhotos (file_hash, file_size, file_name, source_path, revised_photo, revision_reason, "
        "revision_timestamp, create_datetime, create_year, create_month, create_day, content_hash, relative_path, "
        "storage_type, date_source, date_reliable, photo_id, root_id, date_score, date_level, date_precision, "
        "perceptual_hash, import_session_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (row["file_hash"], row["file_size"] or 0, row["original_filename"], row["source_path"], previous,
         "metadata_upgrade" if previous else None, now, value, year, month, day, row["content_hash"], rel, kind,
         None if row["date_is_limit"] else family, 0 if look else 1, row["photo_id"], root_id, score,
         level, None if row["date_is_limit"] else row["date_precision"], row["perceptual_hash"], row["session_id"]))
    # A favourite or red X given while the photo waited has no file yet (CC-004 item 16): it gets this one.
    conn.execute("UPDATE TriageActions SET file_hash = ? WHERE photo_id = ? AND file_hash IS NULL",
                 (row["file_hash"], row["photo_id"]))
    if not flag:
        return
    if look:
        reason = flag_reason(row)
    elif spot_check_rate and family not in date_unknown.PERSON_SOURCES and not person_decided(row) \
            and random.randrange(spot_check_rate) == 0:
        # The spot check samples dates the app accepted on its own; a date a person set (a marker read back
        # at a new import, CC-081/CC-088) is settled and never drawn (CC-095).
        reason = "spot_check"
    else:
        return
    add_review_row(conn, row, root_id, rel, value, family, reason)


def add_review_row(conn: sqlite3.Connection, row: Any, root_id: int, rel: str, filed_date: str | None,
                   family: str | None, reason: str) -> None:
    """The photo's Needs review row (UnreliableDates, Pending) with its scored suggestion; filed_date is the
    date the archive copy is filed under."""
    conn.execute(
        "INSERT INTO UnreliableDates (file_hash, source_path, original_archive_path, original_date, date_source, "
        "flag_reason, relative_archive_path, photo_id, root_id, date_score, date_level, suggested_date, "
        "suggested_precision, suggested_is_limit, review_status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'Pending')",
        (row["file_hash"], row["source_path"], rel, filed_date, family, reason, rel, row["photo_id"], root_id,
         row["date_score"], row["date_level"], row["suggested_date"], row["date_precision"], row["date_is_limit"]))
