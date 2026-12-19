"""The ExifTool tags one photo's pending kinds turn into, read from the database as it is now.

Where each value comes from (any module may read any table):
- tags and album tags: PhotoTags (rows not removed); album IDs from origin 'album' rows
- rating and colour label: PhotoMarks
- date: PhotoFields.taken_local and taken_utc_offset, at its precision; and when a person set or decided
  it (UniquePhotos.date_source), the private marker that brings the decision back at a later import
  (CC-081, CC-082)
- orientation, title and caption: PhotoFields
- favourite: TriageActions (action 'favorite', still set)
- original folder: PhotoFolders (is_original)
- edits: PhotoEdits (active, in order)
- place: the approved PhotoGPS row
The photo ID is always written into the private section.

Files that hold only XMP (videos and .xmp sidecars) get the XMP form of every
field; EXIF and IPTC are written only into images that carry them. The orientation
flag is never written into a HEIC, HEIF or AVIF (see _orientation).
"""
from __future__ import annotations

import json
from typing import Any

from core.db.connection import Database, utc_now
from core.shared import date_unknown, heif

PRIVATE = "XMP-pyphoto"
ALBUM_ROOT = "Albums"
_IPTC_SUFFIXES = (".jpg", ".jpeg", ".tif", ".tiff")
_EXIF_DATES = ("EXIF:DateTimeOriginal", "EXIF:CreateDate")
_XMP_DATES = ("XMP-photoshop:DateCreated", "XMP-xmp:CreateDate", "XMP-exif:DateTimeOriginal")


class Target:
    """What kind of tags a file can hold."""

    def __init__(self, relative_path: str, media_kind: str, sidecar: bool):
        lower = relative_path.lower()
        self.xmp_only = sidecar or media_kind == "video"
        self.iptc = not self.xmp_only and lower.endswith(_IPTC_SUFFIXES)
        self.exif = not self.xmp_only
        self.heif = heif.is_heif(lower)


def _keywords(paths: list[str]) -> list[str]:
    """Every level of every tag path, each once, in order; the reserved Albums root is left out."""
    out: dict[str, None] = {}
    for path in paths:
        for i, level in enumerate(path.split("|")):
            if level and not (i == 0 and level == ALBUM_ROOT and "|" in path):
                out[level] = None
    return list(out)


def _tags(db: Database, pid: int, t: Target) -> dict[str, Any]:
    rows = db.query("SELECT tag_path, origin, album_id FROM PhotoTags WHERE photo_id = ? AND removed_timestamp IS NULL "
                    "ORDER BY tag_path", (pid,))
    paths = [r["tag_path"] for r in rows]
    words = _keywords(paths)
    albums = [r for r in rows if r["origin"] == "album" and r["album_id"] is not None]
    out: dict[str, Any] = {"XMP-lr:HierarchicalSubject": paths or None, "XMP-dc:Subject": words or None,
                           f"{PRIVATE}:AlbumIDs": [r["album_id"] for r in albums] or None,
                           f"{PRIVATE}:AlbumPaths": [r["tag_path"] for r in albums] or None}
    if t.iptc:
        out["IPTC:Keywords"] = words or None
    return out


def _marks(db: Database, pid: int, t: Target) -> dict[str, Any]:
    row = db.query_one("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (pid,))
    rating, label = (row["rating"], row["color_label"]) if row else (0, None)
    return {"XMP-xmp:Rating": rating or None, "XMP-xmp:Label": label}


def _decided(db: Database, pid: int, value: str | None) -> dict[str, Any]:
    """The private marker of a date a person set or decided (CC-081, CC-082); None removes an older one.

    DateDecided and DateDecidedPrecision: the date written (a date given, accepted or corrected by a person,
    or 1900 for Before 1900 and Old photo). DateUnknown: the Date unknown answer. DateDecidedFields (No idea
    at all, whose date fields are left alone): the file's date fields as they were read, so a later change
    by another program is seen. DateDecidedAt: when it was written (UTC)."""
    up = db.query_one("SELECT date_source, date_precision FROM UniquePhotos WHERE photo_id = ? "
                      "ORDER BY rowid DESC LIMIT 1", (pid,))
    source = up["date_source"] if up else None
    keys = [f"{PRIVATE}:{n}" for n in date_unknown.MARKER_TAGS]
    out: dict[str, Any] = dict.fromkeys(keys)
    if source not in date_unknown.PERSON_SOURCES:
        return out
    kind = date_unknown.kind_of(source)
    if value:
        precision = up["date_precision"] or {4: "year", 7: "month", 10: "day"}.get(len(value), "time")
        out[f"{PRIVATE}:DateDecided"] = value
        out[f"{PRIVATE}:DateDecidedPrecision"] = precision
    elif kind is None:
        return out
    else:
        rows = db.query("SELECT tag_group, tag_name, value FROM MetadataEvidence WHERE photo_id = ? AND "
                        "origin = 'file' AND value IS NOT NULL AND staging_id = (SELECT MAX(s.id) FROM ImportStaging "
                        "s WHERE s.photo_id = ? AND s.is_kept = 1)", (pid, pid))
        fields = sorted(date_unknown.date_fields({(r[0] or "", r[1]): r[2] for r in rows}))  # as read at import
        out[f"{PRIVATE}:DateDecidedFields"] = ",".join(fields) or "none"
    out[f"{PRIVATE}:DateUnknown"] = kind
    out[f"{PRIVATE}:DateDecidedAt"] = utc_now()
    return out


def _date(db: Database, pid: int, t: Target) -> dict[str, Any]:
    """The approved date into every taken-date field the file holds, so they agree, with the private
    marker when a person set or decided it.

    A full date and time fills EXIF, IPTC and XMP. A date without a time, or only a
    month or year, has no EXIF form: EXIF dates are removed so no older value
    disagrees, XMP keeps the date at its precision and IPTC uses 00 for unknown parts.
    No idea at all (a decided unknown date) leaves the date fields as they are: only the marker.
    """
    row = db.query_one("SELECT taken_local, taken_utc_offset FROM PhotoFields WHERE photo_id = ?", (pid,))
    if row is None or not row["taken_local"]:
        return _decided(db, pid, None)
    value, offset = row["taken_local"], row["taken_utc_offset"] or ""
    day, _, time = value.partition("T")
    parts = day.split("-")
    out: dict[str, Any]
    if time:
        exif = f"{day.replace('-', ':')} {time[:8]}"
        out = {k: exif + offset for k in _XMP_DATES}
        if t.exif:
            out.update({k: exif for k in _EXIF_DATES})
            out["EXIF:OffsetTimeOriginal"] = offset or None
    else:
        out = {k: ":".join(parts) for k in _XMP_DATES}
        if t.exif:
            out.update({k: None for k in (*_EXIF_DATES, "EXIF:OffsetTimeOriginal")})
    if t.iptc:
        out["IPTC:DateCreated"] = ":".join((parts + ["00", "00"])[:3])
        out["IPTC:TimeCreated"] = (time[:8] + offset) if time else None
    out.update(_decided(db, pid, value))
    return out


def _orientation(db: Database, pid: int, t: Target) -> dict[str, Any]:
    """The orientation flag, into files that are shown by it. Not into a HEIC, HEIF or AVIF: other apps show
    those by their container's turn (irot) and ignore the EXIF flag, and ExifTool can change an irot box
    only where the file already has one, so a turn would reach some files and not others. Their turn
    stays in the archive: this app and every copy made "as you see them" show it."""
    if not t.exif or t.heif:
        return {}
    row = db.query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (pid,))
    return {"EXIF:Orientation": row["orientation"] if row else 1}


def _favourite(db: Database, pid: int, t: Target) -> dict[str, Any]:
    row = db.query_one("SELECT 1 FROM TriageActions WHERE photo_id = ? AND action_type = 'favorite' "
                       "AND unmarked_timestamp IS NULL", (pid,))
    return {f"{PRIVATE}:Favourite": True if row else None}


def _original_folder(db: Database, pid: int, t: Target) -> dict[str, Any]:
    row = db.query_one("SELECT folder_path FROM PhotoFolders WHERE photo_id = ? AND is_original = 1", (pid,))
    return {f"{PRIVATE}:OriginalFolder": row["folder_path"] if row else None}


def _edits(db: Database, pid: int, t: Target) -> dict[str, Any]:
    rows = db.query("SELECT kind, params FROM PhotoEdits WHERE photo_id = ? AND state = 'active' ORDER BY position",
                    (pid,))
    edits = [{"kind": r["kind"], "params": json.loads(r["params"] or "{}")} for r in rows]
    return {f"{PRIVATE}:Edits": json.dumps(edits, separators=(",", ":")) if edits else None}


def _gps(db: Database, pid: int, t: Target) -> dict[str, Any]:
    """The approved position: coordinates when there are any, place names only for an area
    position, and how a position not from the camera was set (private section)."""
    row = db.query_one("SELECT * FROM PhotoGPS WHERE photo_id = ? AND status = 'approved'", (pid,))
    lat = lon = None
    if row is not None and row["precision"] != "area":
        lat, lon = row["latitude"], row["longitude"]
    out: dict[str, Any] = {"XMP-exif:GPSLatitude": lat, "XMP-exif:GPSLongitude": lon}
    if t.exif:
        out.update({"EXIF:GPSLatitude": None if lat is None else abs(lat),
                    "EXIF:GPSLatitudeRef": None if lat is None else ("N" if lat >= 0 else "S"),
                    "EXIF:GPSLongitude": None if lon is None else abs(lon),
                    "EXIF:GPSLongitudeRef": None if lon is None else ("E" if lon >= 0 else "W")})
    if row is not None and row["precision"] == "area":
        out.update({"XMP-photoshop:Country": row["country"], "XMP-photoshop:State": row["region"],
                    "XMP-photoshop:City": row["city"]})
        if t.iptc:
            out.update({"IPTC:Country-PrimaryLocationName": row["country"], "IPTC:Province-State": row["region"],
                        "IPTC:City": row["city"]})
    assigned = row is not None and row["method"] != "camera"
    out[f"{PRIVATE}:PositionMethod"] = row["method"] if assigned else None
    out[f"{PRIVATE}:PositionBasedOn"] = row["based_on_photo_id"] if assigned else None
    return out


def _title_caption(db: Database, pid: int, t: Target) -> dict[str, Any]:
    row = db.query_one("SELECT title, caption FROM PhotoFields WHERE photo_id = ?", (pid,))
    title, caption = (row["title"], row["caption"]) if row else (None, None)
    # CC-073: XMP-dc:Title is the master; the same text goes to IPTC Object Name and Windows' XPTitle (Explorer's
    # Title box), so every program reads one title. Written only when the operator edits the title or caption.
    out = {"XMP-dc:Title": title, "XMP-dc:Description": caption}
    if t.iptc:
        out.update({"IPTC:ObjectName": title, "IPTC:Caption-Abstract": caption})
    if t.exif and not t.heif:
        out["EXIF:XPTitle"] = title
    return out


_BUILDERS = {"tags": _tags, "albums": _tags, "rating": _marks, "colour_label": _marks, "date": _date,
             "orientation": _orientation, "favourite": _favourite, "original_folder": _original_folder,
             "edits": _edits, "gps": _gps, "title_caption": _title_caption}


def build(db: Database, pid: int, kinds: list[str], target: Target) -> dict[str, Any]:
    """Every tag to write for these kinds; None deletes a tag."""
    tags: dict[str, Any] = {f"{PRIVATE}:PhotoID": pid, f"{PRIVATE}:Written": utc_now()}
    for kind in sorted({k for k in kinds if k != "photo_id"}):
        tags.update(_BUILDERS[kind](db, pid, target))
    if "date" not in kinds:  # a decision not yet in the file (the start-up 1900 change) rides along: CC-082
        row = db.query_one("SELECT taken_local FROM PhotoFields WHERE photo_id = ?", (pid,))
        tags.update({k: v for k, v in _decided(db, pid, row["taken_local"] if row else None).items()
                     if v is not None})
    return tags
