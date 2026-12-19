"""All file information (CC-072): every metadata field of a photo's or video's file, in plain groups.

What: the photo's current file (images.find_photo: archive, delete vault or staging copy) read now by the
shared ExifTool process with print conversion (words such as "Rotate 90 CW", not numbers), grouped by
ExifTool's family 0 under plain headings; then one group per sidecar from what the import read
(MetadataEvidence origin 'sidecar'; sidecars are absorbed, never kept beside the archive copy).
Why: the operator inspects everything a file says, not only the dates the details panel shows.
Outcome: get_file_info(); when the file cannot be read now (disk not connected, no location on this
computer, ExifTool missing, a read error) the groups come from MetadataEvidence origin 'file' and the note
says why. Read only: ExifTool only reads; no path of the file or its folder is ever returned.
"""
from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError
from core.contracts.shapes import PhotoId
from core.db.connection import Database
from core.shared import exiftool, runtime, storage

if TYPE_CHECKING:
    from core.images.service import FileInfo, FileInfoGroup, FileInfoRow

ARGS = ("-json", "-G0:1", "-a", "-u", "-charset", "filename=utf8", "-api", "LargeFileSupport=1")
"""Like exiftool.READ_ARGS but with print conversion (no -n), and family 0 and 1 in each key."""
LONGEST = 2000
BINARY = re.compile(r"^\(Binary data (\d+) bytes")
DROPPED = {"SourceFile", "Directory", "ExifToolVersion"}
"""Never shown: the file's full path and folder, and ExifTool's own version."""

ORDER = ("EXIF", "IPTC", "XMP", "GPS", "MakerNotes", "QuickTime", "File", "Composite")
HEADINGS = {"EXIF": "Camera (EXIF)", "IPTC": "IPTC", "XMP": "XMP", "GPS": "GPS", "QuickTime": "Video (QuickTime)",
            "File": "File", "Composite": "Composite (worked out by ExifTool)", "ICC_Profile": "Colour profile (ICC)",
            "ExifTool": "Notes from ExifTool"}
_EXIF_1 = ("IFD0", "IFD1", "IFD2", "ExifIFD", "InteropIFD", "SubIFD", "GlobParamIFD", "PrintIM")
_QUICKTIME_1 = ("QuickTime", "Keys", "ItemList", "UserData", "Track", "Video", "Audio", "Microsoft")
_MAKERS = ("MakerNotes", "Canon", "Nikon", "Sony", "Apple", "Olympus", "Panasonic", "FujiFilm", "Samsung", "Pentax",
           "Ricoh", "Leica", "Sigma", "Casio", "Minolta", "Kodak", "Sanyo", "Motorola", "GoPro", "DJI", "Google")

NOT_CONNECTED = "The disk with this photo is not connected, so this is what was read from the file when it was imported."
NO_EXIFTOOL = "ExifTool is not available on this computer, so this is what was read from the file when it was imported."
NOT_READ = "The file could not be read ({why}), so this is what was read from it when it was imported."


def _family0(group1: str | None) -> str:
    """The family 0 of a family-1 group as MetadataEvidence keeps it ('IFD0' -> 'EXIF', 'XMP-dc' -> 'XMP')."""
    g = group1 or ""
    if g == "GPS":
        return "GPS"
    if g.startswith(_EXIF_1):
        return "EXIF"
    if g.startswith("XMP"):
        return "XMP"
    if g in ("System", "File"):
        return "File"
    if g.startswith(_QUICKTIME_1):
        return "QuickTime"
    if g.startswith(_MAKERS):
        return "MakerNotes"
    if g.startswith("ICC"):
        return "ICC_Profile"
    return g or "Other"


def _value(v: Any) -> str:
    if isinstance(v, list):
        text = ", ".join(_value(x) for x in v)
    elif isinstance(v, dict):
        text = json.dumps(v, ensure_ascii=False)
    elif isinstance(v, bool):
        text = "Yes" if v else "No"
    else:
        text = str(v)
    m = BINARY.match(text)
    if m:
        return f"(binary data, {int(m.group(1)):,} bytes)"
    if _unreadable(text):
        return _binary(len(text.encode("utf-8", "surrogatepass")))
    if len(text) > LONGEST:
        return f"{text[:LONGEST]}… ({len(text):,} characters)"
    return text


def _unreadable(text: str) -> bool:
    """Raw bytes a tag holds as text (a scanner's frequency table, a maker's private block): more than one
    character in twenty is a control character or the replacement character, so it is shown as binary."""
    if len(text) < 8:
        return False
    odd = sum(1 for c in text if (ord(c) < 32 and c not in "\t\n\r") or c == "\ufffd" or 0x7F <= ord(c) < 0xA0)
    return odd * 20 > len(text)


def _binary(n: int | None) -> str:
    return f"(binary data, {int(n or 0):,} bytes)"


class _Groups:
    """Rows gathered per family; a name met twice in a family gets its sub-group in parentheses."""

    def __init__(self) -> None:
        self.rows: dict[str, list[tuple[str, str, str]]] = {}     # family -> [(name, sub-group, value)]
        self.maker: str | None = None
        self.make: str | None = None

    def add(self, family: str, sub: str, name: str, value: str) -> None:
        if name in DROPPED:
            return
        if family == "ExifTool" and name not in ("Warning", "Error"):
            return
        if family == "EXIF" and sub == "GPS":
            family = "GPS"
        if family == "MakerNotes" and sub and sub != "MakerNotes" and not self.maker:
            self.maker = sub
        if family == "EXIF" and name == "Make" and not self.make:
            self.make = value
        self.rows.setdefault(family, []).append((name, sub, value))

    def heading(self, family: str) -> str:
        if family == "MakerNotes":
            who = self.make or self.maker
            return f"Maker notes ({who})" if who else "Maker notes"
        return HEADINGS.get(family, family)

    def build(self) -> list[FileInfoGroup]:
        rest = sorted(f for f in self.rows if f not in ORDER)
        out: list[FileInfoGroup] = []
        for family in [*(f for f in ORDER if f in self.rows), *rest]:
            rows = self.rows[family]
            seen: dict[str, set[str]] = {}
            for name, sub, _ in rows:
                seen.setdefault(name, set()).add(sub)
            shown: list[FileInfoRow] = [
                {"name": f"{name} ({sub})" if len(seen[name]) > 1 and sub else name, "value": value}
                for name, sub, value in rows]
            out.append({"heading": self.heading(family), "family": family, "rows": shown})
        return out


def _from_file(path: Any) -> list[FileInfoGroup]:
    """Every tag of the file, read now. Raises OSError with the reason when it cannot be read."""
    text, _ = exiftool._process().run([*ARGS, str(path)])
    rows = json.loads(text) if text.strip() else []
    if not rows:
        raise OSError("ExifTool gave nothing back")
    tags: dict[str, Any] = rows[0]
    if "ExifTool:Error" in tags and len(tags) < 12:
        raise OSError(str(tags["ExifTool:Error"]))
    groups = _Groups()
    for key, v in tags.items():
        parts = key.split(":")
        if len(parts) == 1:
            continue                                  # SourceFile
        family, sub, name = (parts[0], parts[0], parts[1]) if len(parts) == 2 else (parts[0], parts[1], parts[-1])
        groups.add(family, sub, name, _value(v))
    return groups.build()


def _staging_id(db: Database, photo_id: int, file_hash: str | None) -> int | None:
    """The import copy whose reading stands for the photo: its current file's, else the kept copy."""
    row = db.query_one("SELECT id FROM ImportStaging WHERE photo_id = ? ORDER BY (file_hash = ?) DESC, "
                       "is_kept DESC, id DESC LIMIT 1", (photo_id, file_hash or ""))
    return int(row[0]) if row else None


def _evidence(db: Database, photo_id: int, staging_id: int | None, origin: str) -> list[Any]:
    if staging_id is not None:
        rows = db.query("SELECT tag_group, tag_name, value, binary_length, sidecar_path FROM MetadataEvidence "
                        "WHERE staging_id = ? AND origin = ? ORDER BY id", (staging_id, origin))
        if rows:
            return list(rows)
    return list(db.query("SELECT tag_group, tag_name, value, binary_length, sidecar_path FROM MetadataEvidence "
                         "WHERE photo_id = ? AND origin = ? ORDER BY session_id DESC, id", (photo_id, origin)))


def _stored(rows: list[Any]) -> list[FileInfoGroup]:
    groups = _Groups()
    for r in rows:
        group1 = r["tag_group"] or ""
        value = _binary(r["binary_length"]) if r["value"] is None else _value(r["value"])
        groups.add(_family0(group1), group1, r["tag_name"], value)
    return groups.build()


def _sidecars(rows: list[Any]) -> list[FileInfoGroup]:
    """One group per sidecar, by its file name only (never its folder); the first reading of a name kept."""
    by_name: dict[str, list[FileInfoRow]] = {}
    for r in rows:
        name = re.split(r"[\\/]", r["sidecar_path"] or "")[-1] or "sidecar"
        value = _binary(r["binary_length"]) if r["value"] is None else _value(r["value"])
        group1 = r["tag_group"]
        label = f"{r['tag_name']} ({group1})" if group1 and group1 not in ("XMP", "File") and \
            not group1.startswith("XMP") else r["tag_name"]
        by_name.setdefault(name, []).append({"name": label, "value": value})
    return [{"heading": f"Sidecar: {name} (as read at import)", "family": "Sidecar", "rows": rows}
            for name, rows in by_name.items()]


def get_file_info(ctx: RequestContext, photo_id: PhotoId) -> FileInfo:
    from core.images._images import find_photo
    db = runtime.db()
    photo = find_photo(db, photo_id)
    file_name = photo.relative_path.rsplit("/", 1)[-1]
    staging = _staging_id(db, photo_id, photo.file_hash)
    note: str | None = None
    groups: list[FileInfoGroup] = []
    try:
        path = storage.resolve(db, photo.root_id, photo.relative_path)
        if not path.is_file():
            note = NOT_CONNECTED
    except ServiceError:
        note = NOT_CONNECTED
    if note is None and not exiftool.available():
        note = NO_EXIFTOOL
    if note is None:
        try:
            groups = _from_file(path)
        except (OSError, ValueError, ServiceError) as e:
            why = e.message if isinstance(e, ServiceError) else str(e)
            note = NOT_READ.format(why=why or "no reason given")
    if note is not None:
        groups = _stored(_evidence(db, photo_id, staging, "file"))
    groups += _sidecars(_evidence(db, photo_id, staging, "sidecar"))
    return {"photo_id": photo_id, "file_name": file_name, "from_file": note is None, "note": note, "groups": groups}
