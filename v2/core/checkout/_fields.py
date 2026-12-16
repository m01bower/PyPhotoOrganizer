"""The fields an export writes and a check-in compares: Date, Keywords, Rating and Place.

Each field is a plain string (or None), so what went out, what came back and the
archive's approved value compare directly:
- Date: 'YYYY', 'YYYY-MM' or 'YYYY-MM-DD' (a check-in compares days, as the spec's
  "Date: 2013-07-20 -> 2014-07-20")
- Keywords: tag paths, '|' between levels, sorted and joined with '; '
- Rating: '1' to '5'; None for no stars
- Place: 'lat, lon' to 5 decimals

Approved values (only these are written, Spec 3): the taken date of a photo not waiting
in Needs review, every tag, the rating, and the approved position with coordinates.
Title and caption are written too; they come back unread (no owner call can set them).
"""
from __future__ import annotations

import re
from typing import Any

from core.db.connection import Database

FIELDS = ("Date", "Keywords", "Rating", "Place")
ALBUM_ROOT = "Albums"
_XMP_DATES = ("XMP-photoshop:DateCreated", "XMP-xmp:CreateDate", "XMP-exif:DateTimeOriginal")
_EXIF_DATES = ("EXIF:DateTimeOriginal", "EXIF:CreateDate")
_IPTC = (".jpg", ".jpeg", ".tif", ".tiff")


# -- the archive's approved values ----------------------------------------------------------

def approved(db: Database, pid: int) -> dict[str, Any]:
    """The archive's approved values, with the full taken date and title and caption for writing."""
    f = db.query_one("SELECT taken_local, taken_utc_offset, title, caption, orientation FROM PhotoFields "
                     "WHERE photo_id = ?", (pid,))
    pending = db.query_one("SELECT 1 FROM UnreliableDates WHERE photo_id = ? AND review_status = 'Pending' LIMIT 1",
                           (pid,))
    taken = f["taken_local"] if f is not None and f["taken_local"] and pending is None else None
    tags = [r[0] for r in db.query("SELECT tag_path FROM PhotoTags WHERE photo_id = ? AND removed_timestamp IS NULL "
                                   "ORDER BY tag_path", (pid,))]
    mark = db.query_one("SELECT rating FROM PhotoMarks WHERE photo_id = ?", (pid,))
    gps = db.query_one("SELECT latitude, longitude FROM PhotoGPS WHERE photo_id = ? AND status = 'approved' "
                       "AND latitude IS NOT NULL AND longitude IS NOT NULL ORDER BY id DESC LIMIT 1", (pid,))
    return {"Date": _day(taken), "Keywords": _join(tags), "Rating": str(mark[0]) if mark and mark[0] else None,
            "Place": _place(gps[0], gps[1]) if gps else None,
            "taken": taken, "offset": f["taken_utc_offset"] if f is not None and taken else None,
            "title": f["title"] if f is not None else None, "caption": f["caption"] if f is not None else None,
            "orientation": f["orientation"] if f is not None else 1, "tags": tags,
            "gps": (gps[0], gps[1]) if gps else None}


def compared(values: dict[str, Any]) -> dict[str, str | None]:
    return {k: values.get(k) for k in FIELDS}


# -- what is written ------------------------------------------------------------------------

def tags_to_write(a: dict[str, Any], target_name: str, xmp_only: bool, document_id: str) -> dict[str, Any]:
    """ExifTool tags carrying the approved values. A value the archive has not approved is left
    out, so the copy keeps what it was imported with. xmp_only: a sidecar or companion .xmp."""
    exif = not xmp_only
    iptc = exif and target_name.lower().endswith(_IPTC)
    out: dict[str, Any] = {"XMP-xmpMM:DocumentID": document_id}
    if a["taken"]:
        day, _, time = a["taken"].partition("T")
        parts = day.split("-")
        offset = a["offset"] or ""
        if time:
            stamp = f"{day.replace('-', ':')} {time[:8]}"
            out.update({k: stamp + offset for k in _XMP_DATES})
            if exif:
                out.update({k: stamp for k in _EXIF_DATES})
        else:
            out.update({k: ":".join(parts) for k in _XMP_DATES})
            if exif:
                out.update({k: None for k in _EXIF_DATES})
        if iptc:
            out["IPTC:DateCreated"] = ":".join((parts + ["00", "00"])[:3])
        out["XMP-xmp:MetadataDate"] = "now"
    if a["tags"]:
        words = keywords(a["tags"])
        out["XMP-lr:HierarchicalSubject"] = a["tags"]
        out["XMP-dc:Subject"] = words
        if iptc:
            out["IPTC:Keywords"] = words
    if a["Rating"]:
        out["XMP-xmp:Rating"] = int(a["Rating"])
    if a["gps"]:
        lat, lon = a["gps"]
        out.update({"XMP-exif:GPSLatitude": lat, "XMP-exif:GPSLongitude": lon})
        if exif:
            out.update({"EXIF:GPSLatitude": abs(lat), "EXIF:GPSLatitudeRef": "N" if lat >= 0 else "S",
                        "EXIF:GPSLongitude": abs(lon), "EXIF:GPSLongitudeRef": "E" if lon >= 0 else "W"})
    if a["title"]:
        out["XMP-dc:Title"] = a["title"]
    if a["caption"]:
        out["XMP-dc:Description"] = a["caption"]
    if exif and a["orientation"]:
        out["EXIF:Orientation"] = a["orientation"]       # quarter turns stay the orientation flag
    return out


def keywords(paths: list[str]) -> list[str]:
    """Every level of every tag path, each once; the reserved Albums root is left out."""
    out: dict[str, None] = {}
    for path in paths:
        for i, level in enumerate(path.split("|")):
            if level and not (i == 0 and level == ALBUM_ROOT and "|" in path):
                out[level] = None
    return list(out)


# -- what is read back ----------------------------------------------------------------------

def read(tag_sets: list[dict[str, Any]]) -> dict[str, str | None]:
    """The fields of a copy from its ExifTool tags: the image first, then its .xmp sidecar,
    which wins where it has a value (as editors read them)."""
    merged: dict[str, Any] = {}
    for tags in tag_sets:
        merged.update({k: v for k, v in tags.items() if v not in (None, "")})
    return {"Date": _read_date(merged), "Keywords": _read_keywords(merged), "Rating": _read_rating(merged),
            "Place": _read_place(merged)}


def document_id(tag_sets: list[dict[str, Any]]) -> str | None:
    for tags in reversed(tag_sets):
        if tags.get("XMP-xmpMM:DocumentID"):
            return str(tags["XMP-xmpMM:DocumentID"])
    return None


def _read_date(t: dict[str, Any]) -> str | None:
    for key in (*_XMP_DATES, *_EXIF_DATES, "IPTC:DateCreated"):
        if key in t:
            return _day(str(t[key]))
    return None


def _read_keywords(t: dict[str, Any]) -> str | None:
    paths = _list(t.get("XMP-lr:HierarchicalSubject"))
    levels = set(keywords(paths))
    words = _list(t.get("XMP-dc:Subject")) or _list(t.get("IPTC:Keywords"))
    return _join(sorted(set(paths) | {w for w in words if w not in levels}))


def _read_rating(t: dict[str, Any]) -> str | None:
    try:
        value = int(float(t.get("XMP-xmp:Rating") or 0))
    except (TypeError, ValueError):
        return None
    return str(value) if 1 <= value <= 5 else None


def _read_place(t: dict[str, Any]) -> str | None:
    lat, lon = _num(t.get("XMP-exif:GPSLatitude")), _num(t.get("XMP-exif:GPSLongitude"))
    if lat is None or lon is None:
        lat, lon = _num(t.get("EXIF:GPSLatitude")), _num(t.get("EXIF:GPSLongitude"))
        if lat is None or lon is None:
            return None
        lat = -abs(lat) if str(t.get("EXIF:GPSLatitudeRef", "N")).upper().startswith("S") else abs(lat)
        lon = -abs(lon) if str(t.get("EXIF:GPSLongitudeRef", "E")).upper().startswith("W") else abs(lon)
    return _place(lat, lon)


# -- small helpers --------------------------------------------------------------------------

def _day(value: str | None) -> str | None:
    """'2019:06:14 10:08:00+02:00', '2019-06-14T10:08', '2019:06' -> '2019-06-14', '2019-06'."""
    if not value:
        return None
    m = re.match(r"^(\d{4})(?:[:-](\d{2}))?(?:[:-](\d{2}))?", value.strip())
    if not m:
        return None
    parts = [p for p in m.groups() if p and p != "00"]
    return "-".join(parts)


def _join(paths: list[str]) -> str | None:
    return "; ".join(sorted(paths)) if paths else None


def split(value: str | None) -> set[str]:
    return {p for p in (value or "").split("; ") if p}


def _list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def _num(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _place(lat: float, lon: float) -> str:
    return f"{lat:.5f}, {lon:.5f}"


def parse_place(value: str) -> tuple[float, float]:
    lat, lon = (float(p) for p in value.split(","))
    return lat, lon
