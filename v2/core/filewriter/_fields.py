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
The photo ID and the library's ID are always written into the private section: a byte-for-byte copy
(an Original export) that another program changes later still says which photo it is (CC-084).

A value that is empty in the library takes nothing out of a file unless a person (or a merge) emptied it
(CC-089): _empty() asks the change history. Nobody touched it: the field is left out, so the file keeps its own.
Changed and undone: the file gets back what it held at import. Emptied: it is taken out. A tag of the file the
library has never had stays, a title edit leaves the caption fields alone, and the other way round.

Files that hold only XMP (videos and .xmp sidecars) get the XMP form of every
field; EXIF and IPTC are written only into images that carry them. The orientation
flag is never written into a HEIC, HEIF or AVIF (see _orientation).
"""
from __future__ import annotations

import json
from typing import Any

from core.db.connection import Database, utc_now
from core.shared import date_unknown, file_values, heif

PRIVATE = "XMP-pyphoto"
ALBUM_ROOT = "Albums"
_IPTC_SUFFIXES = (".jpg", ".jpeg", ".tif", ".tiff")
_EXIF_DATES = ("EXIF:DateTimeOriginal", "EXIF:CreateDate")
_EXIF_GROUPS = ("ExifIFD", "IFD0", "EXIF")
_XMP_DATES = ("XMP-photoshop:DateCreated", "XMP-xmp:CreateDate", "XMP-exif:DateTimeOriginal")


class Target:
    """What kind of tags a file can hold."""

    def __init__(self, relative_path: str, media_kind: str, sidecar: bool):
        lower = relative_path.lower()
        self.xmp_only = sidecar or media_kind == "video"
        self.iptc = not self.xmp_only and lower.endswith(_IPTC_SUFFIXES)
        self.exif = not self.xmp_only
        self.heif = heif.is_heif(lower)


Current = dict[str, Any]
"""What the file holds now, as exiftool.read_tags gives it ("XMP-dc:Subject": ...)."""


def _keywords(paths: list[str]) -> list[str]:
    """Every level of every tag path, each once, in order; the reserved Albums root is left out."""
    out: dict[str, None] = {}
    for path in paths:
        for i, level in enumerate(path.split("|")):
            if level and not (i == 0 and level == ALBUM_ROOT and "|" in path):
                out[level] = None
    return list(out)


def _items(value: Any) -> list[str]:
    values = value if isinstance(value, list) else [] if value is None else [value]
    return [t for t in (str(v).strip() for v in values) if t]


def _tags(db: Database, pid: int, t: Target, now: Current) -> dict[str, Any]:
    """The photo's tags, and with them every tag and word of the file the library has never had (a tag a person
    took off leaves its row, so it is known and goes)."""
    rows = db.query("SELECT tag_path, origin, album_id, removed_timestamp FROM PhotoTags WHERE photo_id = ? "
                    "ORDER BY tag_path", (pid,))
    active = [r for r in rows if r["removed_timestamp"] is None]
    known = {r["tag_path"].casefold() for r in rows}
    paths = [r["tag_path"] for r in active]
    paths += [p for p in dict.fromkeys(_items(now.get("XMP-lr:HierarchicalSubject"))) if p.casefold() not in known]
    words = _keywords(paths)
    seen = {w.casefold() for w in words} | {level for path in known for level in path.split("|")} | known
    for word in [*_items(now.get("XMP-dc:Subject")), *_items(now.get("IPTC:Keywords"))]:
        if word.casefold() not in seen:
            seen.add(word.casefold())
            words.append(word)
    albums = [r for r in active if r["origin"] == "album" and r["album_id"] is not None]
    out: dict[str, Any] = {"XMP-lr:HierarchicalSubject": paths or None, "XMP-dc:Subject": words or None,
                           f"{PRIVATE}:AlbumIDs": [r["album_id"] for r in albums] or None,
                           f"{PRIVATE}:AlbumPaths": [r["tag_path"] for r in albums] or None}
    if t.iptc:
        out["IPTC:Keywords"] = words or None
    return out


def _own(db: Database, pid: int, keys: list[str]) -> dict[str, Any]:
    """These fields as the file held them at import (None: it had none, so the app's own value comes out).
    When nothing was read from the file at import, the fields are left out: what it held is not known."""
    tags = file_values.as_read(db.connection(), pid)
    if not tags:
        return {}
    read: dict[tuple[str, str], str] = {}
    for (group, name), value in tags.items():
        read.setdefault(("EXIF" if group in _EXIF_GROUPS else group, name), value)
    return {k: read.get(tuple(k.split(":", 1))) for k in keys}  # type: ignore[call-overload]


def _empty(db: Database, pid: int, keys: list[str], *fields: str) -> dict[str, Any]:
    """What to write where the library has no value: nothing at all when nobody decided it (the file's own stays),
    the file's own value at import when a change was undone, None (take it out) when a person emptied it."""
    how = file_values.decision(db.connection(), pid, *fields)
    if how == "decided":
        return dict.fromkeys(keys)
    return _own(db, pid, keys) if how == "undone" else {}


def _marks(db: Database, pid: int, t: Target, now: Current) -> dict[str, Any]:
    row = db.query_one("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (pid,))
    rating, label = (row["rating"], row["color_label"]) if row else (0, None)
    return {**({"XMP-xmp:Rating": rating} if rating else _empty(db, pid, ["XMP-xmp:Rating"], "rating")),
            **({"XMP-xmp:Label": label} if label else _empty(db, pid, ["XMP-xmp:Label"], "colour_label"))}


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
        fields = sorted(date_unknown.date_fields(file_values.as_read(db.connection(), pid)))     # the fields _date puts back
        out[f"{PRIVATE}:DateDecidedFields"] = ",".join(fields) or "none"
    out[f"{PRIVATE}:DateUnknown"] = kind
    out[f"{PRIVATE}:DateDecidedAt"] = utc_now()
    return out


def _not_accepted(db: Database, pid: int) -> bool:
    """The photo's date is only the app's suggestion (or there is none): not accepted at import, and neither
    given nor decided by a person."""
    up = db.query_one("SELECT date_source, date_reliable FROM UniquePhotos WHERE photo_id = ? "
                      "ORDER BY rowid DESC LIMIT 1", (pid,))
    return up is not None and not up["date_reliable"] and up["date_source"] not in date_unknown.PERSON_SOURCES


def _own_dates(db: Database, pid: int, t: Target) -> dict[str, Any] | None:
    """Every taken-date field the app writes, with the value the file had when it was imported (None: it had
    none). None when nothing was read from the file (an older library): its own dates are not known."""
    if not file_values.as_read(db.connection(), pid):
        return None
    fields = list(_XMP_DATES)
    if t.exif:
        fields += [*_EXIF_DATES, "EXIF:OffsetTimeOriginal"]
    if t.iptc:
        fields += ["IPTC:DateCreated", "IPTC:TimeCreated"]
    return _own(db, pid, fields)


def _own_offset(db: Database, pid: int, value: str) -> str | None:
    """The file's own time zone, when the photo still has the date and time the file had: a confirmed date says
    nothing about the zone, so the file's stays. With another date or time the old zone goes with the old time."""
    own = _own(db, pid, ["EXIF:DateTimeOriginal", "EXIF:OffsetTimeOriginal"])
    stamp, offset = own.get("EXIF:DateTimeOriginal"), own.get("EXIF:OffsetTimeOriginal")
    return offset if stamp and offset and stamp[:19].replace(":", "-", 2).replace(" ", "T") == value[:19] else None


def _stamped_same_day(db: Database, pid: int, day: str) -> bool:
    """The time was dropped only because a tool stamped one time on many files (batch_stamped_time) and the day is
    the file's own: the file keeps its date and time as they are; the app only ignores that time for sorting."""
    if db.query_one("SELECT 1 FROM PhotoIssues WHERE photo_id = ? AND issue = 'batch_stamped_time'", (pid,)) is None:
        return False
    stamp = _own(db, pid, ["EXIF:DateTimeOriginal"]).get("EXIF:DateTimeOriginal")
    return bool(stamp) and str(stamp)[:10].replace(":", "-") == day


def _date(db: Database, pid: int, t: Target, now: Current) -> dict[str, Any]:
    """The approved date into every taken-date field the file holds, so they agree, with the private
    marker when a person set or decided it.

    A full date and time fills EXIF, IPTC and XMP. A date without a time, or only a
    month or year, has no EXIF form: EXIF dates are removed so no older value
    disagrees, XMP keeps the date at its precision and IPTC uses 00 for unknown parts.
    No idea at all (a decided unknown date) leaves the file's own date fields: only the marker is added, and a
    date this app wrote before is taken out again.
    A date nobody accepted is never written (CC-088): a photo in that state gets the file's own date fields
    back as they were read at import, which is what Undo of a decision needs.
    """
    row = db.query_one("SELECT taken_local, taken_utc_offset FROM PhotoFields WHERE photo_id = ?", (pid,))
    dated = row is not None and bool(row["taken_local"])
    if not dated or _not_accepted(db, pid):
        own, marker = _own_dates(db, pid, t), _decided(db, pid, None)
        if own is not None:
            return {**own, **marker}
        if not dated:                       # nothing was read from the file (an older library)
            return marker
    if row is None or not row["taken_local"]:
        return _decided(db, pid, None)
    value = row["taken_local"]
    offset = row["taken_utc_offset"] or (_own_offset(db, pid, value) if "T" in value else None) or ""
    day, _, time = value.partition("T")
    if not time and _stamped_same_day(db, pid, day):
        own = _own_dates(db, pid, t)
        if own is not None:                 # the stamped time stays in the file (audit decision 1, 24 Dec 2026)
            return {**own, **_decided(db, pid, value)}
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


def _orientation(db: Database, pid: int, t: Target, now: Current) -> dict[str, Any]:
    """The orientation flag, into files that are shown by it. Not into a HEIC, HEIF or AVIF: other apps show
    those by their container's turn (irot) and ignore the EXIF flag, and ExifTool can change an irot box
    only where the file already has one, so a turn would reach some files and not others. Their turn
    stays in the archive: this app and every copy made "as you see them" show it."""
    if not t.exif or t.heif:
        return {}
    row = db.query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (pid,))
    return {"EXIF:Orientation": row["orientation"]} if row and row["orientation"] else {}


def _favourite(db: Database, pid: int, t: Target, now: Current) -> dict[str, Any]:
    rows = db.query("SELECT unmarked_timestamp FROM TriageActions WHERE photo_id = ? AND action_type = 'favorite'",
                    (pid,))                       # a favourite taken off keeps its row
    return {f"{PRIVATE}:Favourite": True if any(r[0] is None for r in rows) else None} if rows else {}


def _original_folder(db: Database, pid: int, t: Target, now: Current) -> dict[str, Any]:
    row = db.query_one("SELECT folder_path FROM PhotoFolders WHERE photo_id = ? AND is_original = 1", (pid,))
    return {f"{PRIVATE}:OriginalFolder": row["folder_path"]} if row else {}


def _edits(db: Database, pid: int, t: Target, now: Current) -> dict[str, Any]:
    rows = db.query("SELECT kind, params FROM PhotoEdits WHERE photo_id = ? AND state = 'active' ORDER BY position",
                    (pid,))
    edits = [{"kind": r["kind"], "params": json.loads(r["params"] or "{}")} for r in rows]
    key = f"{PRIVATE}:Edits"
    return {key: json.dumps(edits, separators=(",", ":"))} if edits else _empty(db, pid, [key], "edits")


def _gps(db: Database, pid: int, t: Target, now: Current) -> dict[str, Any]:
    """The approved position: coordinates when there are any, place names only for an area
    position, and how a position not from the camera was set (private section)."""
    row = db.query_one("SELECT * FROM PhotoGPS WHERE photo_id = ? AND status = 'approved'", (pid,))
    if row is None and file_values.decision(db.connection(), pid, "place") == "untouched":
        return {}                                 # no position in the library and nobody took one off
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


def _title_caption(db: Database, pid: int, t: Target, now: Current) -> dict[str, Any]:
    row = db.query_one("SELECT title, caption FROM PhotoFields WHERE photo_id = ?", (pid,))
    # CC-073: XMP-dc:Title is the master; the same text goes to IPTC Object Name and Windows' XPTitle (Explorer's
    # Title box), so every program reads one title. Title and caption are written each on its own (CC-089).
    keys = {"title": ["XMP-dc:Title"], "caption": ["XMP-dc:Description"]}
    if t.iptc:
        keys["title"].append("IPTC:ObjectName")
        keys["caption"].append("IPTC:Caption-Abstract")
    if t.exif and not t.heif:
        keys["title"].append("EXIF:XPTitle")
    names = {"title": ("Title", "ObjectName", "XPTitle"), "caption": ("Description", "ImageDescription",
                                                                      "Caption-Abstract")}
    out: dict[str, Any] = {}
    for field, fields in keys.items():
        value = row[field] if row else None
        how = file_values.decision(db.connection(), pid, field)
        if value and how != "decided" and value == _in_file(now, names[field]) == _in_file(_flat(db, pid), names[field]):
            continue                              # the file says it already, each field in its own words
        if value and how == "undone" and value == _in_file(_flat(db, pid), names[field]):
            out.update(_own(db, pid, fields))     # Undo: each field its own words again
        elif value:
            out.update(dict.fromkeys(fields, value))
        else:
            out.update(_empty(db, pid, fields, field))
    return out


def _flat(db: Database, pid: int) -> Current:
    return {f"{g}:{n}": v for (g, n), v in file_values.as_read(db.connection(), pid).items()}


def _in_file(tags: Current, names: tuple[str, ...]) -> str | None:
    """The text a file shows under the first of these names it holds."""
    for name in names:
        for key, value in tags.items():
            if key.rpartition(":")[2] == name and str(value).strip():
                return str(value).strip()
    return None


_BUILDERS = {"tags": _tags, "albums": _tags, "rating": _marks, "colour_label": _marks, "date": _date,
             "orientation": _orientation, "favourite": _favourite, "original_folder": _original_folder,
             "edits": _edits, "gps": _gps, "title_caption": _title_caption}


def build(db: Database, pid: int, kinds: list[str], target: Target, now: Current) -> dict[str, Any]:
    """Every tag to write for these kinds, given what the file holds now; None deletes a tag."""
    library = db.query_one("SELECT library_id FROM DatabaseMetadata WHERE id = 1")
    tags: dict[str, Any] = {f"{PRIVATE}:PhotoID": pid, f"{PRIVATE}:Written": utc_now()}
    if library and library[0]:
        tags[f"{PRIVATE}:LibraryID"] = library[0]
    for kind in sorted({k for k in kinds if k != "photo_id"}):
        tags.update(_BUILDERS[kind](db, pid, target, now))
    if "date" not in kinds:  # a decision not yet in the file (the start-up 1900 change) rides along: CC-082
        row = db.query_one("SELECT taken_local FROM PhotoFields WHERE photo_id = ?", (pid,))
        tags.update({k: v for k, v in _decided(db, pid, row["taken_local"] if row else None).items()
                     if v is not None})
    return tags


def holds(now: Current, tags: dict[str, Any], kinds: list[str]) -> bool:
    """The file already says all of this, so it need not be written: no file is written again only for the
    library's ID or the time of writing (CC-089)."""
    skip = {f"{PRIVATE}:Written", f"{PRIVATE}:DateDecidedAt", f"{PRIVATE}:LibraryID"}
    if "photo_id" not in kinds:
        skip.add(f"{PRIVATE}:PhotoID")
    return all(_same(_now(now, key), value) for key, value in tags.items() if key not in skip)


def _now(now: Current, key: str) -> Any:
    group, name = key.split(":", 1)
    if group != "EXIF":
        return now.get(key)
    return next((now[f"{g}:{name}"] for g in (*_EXIF_GROUPS, "GPS") if f"{g}:{name}" in now), None)


def _same(there: Any, value: Any) -> bool:
    if value is None or there is None:
        return there is None and value is None
    if isinstance(value, (list, tuple)):
        return sorted(_items(there)) == sorted(str(v) for v in value)
    if isinstance(value, float) and isinstance(there, (int, float)):
        return abs(there - value) < 1e-7
    return str(there) == str(value)
