"""C1 step 2: read every value of every media file and its sidecars (Spec 3, Step 2).

What: ExifTool reads each batch of files and their paired sidecars; every tag
with a value is kept verbatim with its group and origin (file, sidecar,
filename, folder, os) in MetadataEvidence; binary values (thumbnails,
previews) as length and SHA-256 only. Picasa's .picasa.ini is read from its
stored bytes. An iPhone edit (CC-058) gives evidence too: the edited copy's EXIF
dates (IMG_E1234.*, or FullSizeRender inside a Mylio .myb) as a copy beside the
original (group "Sibling", which dates scores), and the edit record's own times
(group "iPhoneEdit": AdjustmentTimestamp is an edit time, never a taken date). Event clues (folder words, keywords, XMP events, Picasa albums
and events) go to EventClues. A sidecar that disagrees with its photo on many
fields is marked stale.
Why: duplicates are often the same picture with different metadata, so
everything is read before anything is filtered or hashed, and kept raw.
Outcome: read_batch() turns files into rows without touching the database
(it runs on worker threads); write_results() stores them in one transaction
and moves each file to step 'read' (or 'failed' when the file has gone).
"""
from __future__ import annotations

import base64
import configparser
import hashlib
import io
import json
import plistlib
import re
import sqlite3
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.db.connection import utc_now
from core.shared import damage, exiftool, sidecars as sidecar_rules

SKIP_GROUPS = frozenset({"ExifTool", "System"})
NOT_EXIFTOOL = frozenset({"picasa_ini", "myb", "iphone_render", "aae"})
"""Sidecars ExifTool does not read: Picasa's and Apple's records are parsed here, a .myb is a zip of
pictures, and an edited copy is read only for its dates (as a copy beside the original)."""
SIDECAR_SKIP_GROUPS = SKIP_GROUPS | {"File"}
BINARY = re.compile(r"^\(Binary data (\d+) bytes")
STALE_FIELDS = frozenset({"DateTimeOriginal", "CreateDate", "Rating", "Title", "Description", "Subject", "Make",
                          "Model", "GPSLatitude", "GPSLongitude", "Label", "Headline"})
STALE_MIN_DIFFERENCES = 3
KEYWORD_TAGS = frozenset({"Subject", "Keywords", "HierarchicalSubject", "TagsList", "CatalogSets", "LastKeywordXMP"})
MONTHS = frozenset({"jan", "january", "feb", "february", "mar", "march", "apr", "april", "may", "jun", "june",
                    "jul", "july", "aug", "august", "sep", "sept", "september", "oct", "october", "nov", "november",
                    "dec", "december"})
CAMERA_FOLDERS = frozenset({"dcim", "camera", "pictures", "my pictures", "photos", "images", "img", "misc",
                            "100media", "new folder", "export", "exports", "import", "imports"})
CAMERA_FOLDER = re.compile(r"^\d{3}[A-Za-z0-9_]{5}$")       # DCIM/100CANON, 101APPLE
DATE_WORD = re.compile(r"^\d+(st|nd|rd|th)?$", re.I)
SPLIT_WORDS = re.compile(r"[\s_\-.,;()\[\]]+")


@dataclass
class Evidence:
    origin: str
    tag_group: str | None
    tag_name: str
    value: str | None
    binary_length: int | None = None
    binary_sha256: str | None = None
    sidecar_id: int | None = None
    sidecar_path: str | None = None


@dataclass
class FileToRead:
    staging_id: int
    path: Path
    folder_words: list[str]                         # folders from the source root down, as found
    os_created: str | None
    os_modified: str | None
    size: int | None
    sidecars: list[tuple[int, str, Path, bytes | None]]    # (sidecar_id, kind, path, content: picasa, myb, aae)


@dataclass
class ReadResult:
    staging_id: int
    path: Path
    evidence: list[Evidence] = field(default_factory=list)
    clues: list[tuple[str, str, str]] = field(default_factory=list)   # (clue_type, value, origin)
    stale: dict[int, bool] = field(default_factory=dict)
    read_error: str | None = None
    problem: str | None = None


# -- values ------------------------------------------------------------------------


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _items(value: Any) -> list[Any]:
    """A tag's values: lists give one line per item; empty values none."""
    values = value if isinstance(value, list) else [value]
    return [v for v in values if v is not None and not (isinstance(v, str) and not v.strip())]


def _split_key(key: str) -> tuple[str | None, str]:
    group, _, name = key.rpartition(":")
    return (group or None), name


def _binary_keys(tags: dict[str, Any]) -> list[str]:
    return [k for k, v in tags.items() if isinstance(v, str) and BINARY.match(v)]


def binary_hashes(tags_by_path: dict[str, dict[str, Any]]) -> dict[str, dict[str, str]]:
    """SHA-256 of every binary tag's bytes in a batch, from one extra ExifTool call with -b for just
    those tags (read_tags only reports their length)."""
    wanted = {p: _binary_keys(t) for p, t in tags_by_path.items()}
    wanted = {p: keys for p, keys in wanted.items() if keys}
    exe = exiftool.executable()
    if exe is None or not wanted:
        return {}
    keys = sorted({k for ks in wanted.values() for k in ks})
    try:
        out = subprocess.run([exe, "-json", "-G1", "-a", "-b", "-charset", "filename=utf8",
                              *(f"-{k}" for k in keys), *wanted], capture_output=True, timeout=600, check=False).stdout
        rows = json.loads(out.decode("utf-8", "replace") or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    hashes: dict[str, dict[str, str]] = {}
    for row in rows:
        for k, v in row.items():
            if isinstance(v, str) and v.startswith("base64:"):
                hashes.setdefault(str(Path(row.get("SourceFile", ""))), {})[k] = \
                    hashlib.sha256(base64.b64decode(v[7:])).hexdigest()
    return hashes


def tag_evidence(tags: dict[str, Any], path: Path, origin: str, skip: frozenset[str],
                 sidecar_id: int | None = None, hashes: dict[str, str] | None = None) -> list[Evidence]:
    """Every tag with a value, verbatim; binary values as length and hash only (the placeholder text
    stays as the value when the hash could not be read)."""
    out: list[Evidence] = []
    side_path = str(path) if sidecar_id else None
    for key, value in tags.items():
        if key in ("SourceFile", "Error", "Warning"):
            continue
        group, name = _split_key(key)
        if group in skip:
            continue
        m = BINARY.match(value) if isinstance(value, str) else None
        if m:
            sha = (hashes or {}).get(key)
            out.append(Evidence(origin, group, name, None if sha else value, int(m.group(1)), sha, sidecar_id,
                                side_path))
            continue
        out += [Evidence(origin, group, name, _text(item), sidecar_id=sidecar_id, sidecar_path=side_path)
                for item in _items(value)]
    return out


# -- Picasa ------------------------------------------------------------------------


def _picasa(content: bytes, photo_name: str) -> tuple[list[tuple[str, str, str]], list[tuple[str, str]]]:
    """(evidence lines (group, name, value), clues (type, value)) for one photo from a .picasa.ini."""
    parser = configparser.RawConfigParser(strict=False, interpolation=None)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    try:
        parser.read_string(content.decode("utf-8", "replace"))
    except configparser.Error:
        return [], []
    sections = {s.lower(): s for s in parser.sections()}
    lines: list[tuple[str, str, str]] = []
    clues: list[tuple[str, str]] = []
    albums = {s.split(":", 1)[1]: parser.get(s, "name", fallback="") for s in parser.sections()
              if s.lower().startswith(".album:")}
    own = sections.get(photo_name.lower())
    if own:
        for key, value in parser.items(own):
            if value.strip():
                lines.append(("Picasa", key, value.strip()))
        for word in parser.get(own, "keywords", fallback="").split(","):
            if word.strip():
                clues.append(("keyword", word.strip()))
        for album_id in parser.get(own, "albums", fallback="").split(","):
            name = albums.get(album_id.strip(), "").strip()
            if name:
                lines.append(("Picasa", "Album", name))
                clues.append(("album", name))
    folder = sections.get("picasa")
    if folder:
        for key, value in parser.items(folder):
            if value.strip():
                lines.append(("Picasa-Folder", key, value.strip()))
                if key.lower() in ("name", "category"):
                    clues.append(("picasa_event", value.strip()))
    return lines, clues


# -- clues and stale sidecars --------------------------------------------------------


def folder_clues(folders: list[str]) -> list[str]:
    """Words of each folder left after removing date parts; camera folders (DCIM, 100CANON) give none."""
    out: list[str] = []
    for name in folders:
        if name.lower() in CAMERA_FOLDERS or CAMERA_FOLDER.match(name):
            continue
        words = [w for w in SPLIT_WORDS.split(name) if w and not DATE_WORD.match(w) and w.lower() not in MONTHS]
        text = " ".join(words)
        if text and text not in out:
            out.append(text)
    return out


def tag_clues(lines: list[Evidence]) -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    for e in lines:
        if e.value is None:
            continue
        if e.tag_name in KEYWORD_TAGS:
            out.append(("keyword", e.value.split("|")[-1].strip(), e.origin))
        elif e.tag_name == "Event" and (e.tag_group or "").startswith("XMP"):
            out.append(("xmp_event", e.value.strip(), e.origin))
    return out


def _comparable(lines: list[Evidence]) -> dict[str, str]:
    values: dict[str, list[str]] = {}
    for e in lines:
        if e.tag_name in STALE_FIELDS and e.value is not None:
            values.setdefault(e.tag_name, []).append(" ".join(e.value.lower().split()))
    return {k: "|".join(sorted(v)) for k, v in values.items()}


def is_stale(file_lines: list[Evidence], sidecar_lines: list[Evidence]) -> bool:
    """A sidecar that disagrees with its photo on many fields is out of date."""
    mine, theirs = _comparable(file_lines), _comparable(sidecar_lines)
    return sum(1 for k in mine.keys() & theirs.keys() if mine[k] != theirs[k]) >= STALE_MIN_DIFFERENCES


# -- iPhone edits (CC-058) ------------------------------------------------------------

IPHONE_GROUP = "iPhoneEdit"
"""MetadataEvidence group of an iPhone edit record's own fields (none of them is a taken date)."""
RECORD_FIELDS = {"adjustmentTimestamp": "AdjustmentTimestamp", "adjustmentFormatIdentifier": "AdjustmentFormat",
                 "adjustmentEditorBundleID": "AdjustmentEditor"}
RENDER_LIMIT = 64 * 1024 * 1024
"""Largest edited copy inside a bundle read for its EXIF dates."""


def record_evidence(record: bytes, sidecar_id: int, path: Path) -> list[Evidence]:
    """An Apple edit record's own fields (its time, format and editor); empty when it is not one."""
    try:
        d = plistlib.loads(record)
    except (plistlib.InvalidFileException, ValueError, TypeError, OverflowError):
        return []
    if not isinstance(d, dict):
        return []
    out = []
    for key, name in RECORD_FIELDS.items():
        value = d.get(key)
        if value not in (None, ""):
            text = value.isoformat() if hasattr(value, "isoformat") else str(value)
            out.append(Evidence("sidecar", IPHONE_GROUP, name, text, sidecar_id=sidecar_id, sidecar_path=str(path)))
    return out


def _exif_dates(data: bytes) -> dict[str, str]:
    """DateTimeOriginal, CreateDate and OffsetTimeOriginal of a picture's EXIF (as ExifTool names them)."""
    from PIL import Image
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:  # pragma: no cover - installed with the app
        pass
    try:
        with Image.open(io.BytesIO(data)) as img:
            exif = img.getexif().get_ifd(0x8769)
    except Exception:  # noqa: BLE001 - a picture PIL cannot read has no dates to give
        return {}
    names = {36867: "DateTimeOriginal", 36868: "CreateDate", 36881: "OffsetTimeOriginal"}
    return {"ExifIFD:" + n: str(exif[t]).strip("\x00 ") for t, n in names.items() if exif.get(t)}


def bundle_evidence(path: Path, content: bytes | None, sidecar_id: int) -> tuple[list[Evidence], dict[str, str]]:
    """A Mylio .myb's evidence: its edit record's fields (from the kept parts), and the EXIF dates of the
    iPhone's edited copy inside it (streamed from the bundle at its source, then thrown away)."""
    lines: list[Evidence] = []
    for name, data in sidecar_rules.kept_parts(content).items():
        if name.lower().endswith(("adjustments.plist", ".aae")):
            lines += record_evidence(data, sidecar_id, path)
    try:
        render = sidecar_rules.read_part(path, "FullSizeRender", RENDER_LIMIT)
    except OSError:
        render = None
    return lines, (_exif_dates(render) if render else {})


# -- one batch --------------------------------------------------------------------


NOTES_UNREAD = ("The photo was read, but its notes file {name} could not be: stars, tags, dates or captions in it are "
                "missing.")


def suffix_is_photo(path: Path) -> bool:
    from core.imports import _settings
    return path.suffix.lower() not in _settings.VIDEO_ENDINGS


def _cannot_read(path: Path) -> str | None:
    """Why nothing can be read from a file, or None. Asked of the file itself, before anything is concluded from
    what ExifTool does not say."""
    try:
        if not path.is_file():
            return damage.GONE
        with path.open("rb") as f:
            return None if f.read(1) else damage.EMPTY
    except OSError as exc:
        return damage.why(exc)


def read_batch(files: list[FileToRead]) -> list[ReadResult]:
    """Read a batch with one ExifTool call (runs on a worker thread; no database). A display copy beside a
    file ("<name>_display.jpeg", core.imports._siblings) is read too, for its dates only."""
    from core.imports import _siblings
    unread = {f.staging_id: p for f in files if (p := _cannot_read(f.path)) is not None}
    present = [f for f in files if f.staging_id not in unread]
    paths: list[Path] = [f.path for f in present]
    for f in present:   # a bundle is opened here, not by ExifTool; an edited copy is read for its dates
        paths += [p for _, kind, p, _ in f.sidecars if kind not in NOT_EXIFTOOL and p.is_file()]
    folders = _siblings.Folders()
    beside = {f.staging_id: s for f in present if (s := _siblings.sibling_of(f.path, folders)) is not None}
    for f in present:
        render = next((p for _, kind, p, _ in f.sidecars if kind == "iphone_render" and p.is_file()), None)
        if render is not None and f.staging_id not in beside:
            beside[f.staging_id] = render
    paths += [s for s in beside.values() if s not in paths]
    tags = {str(p): t for p, t in zip(paths, exiftool.read_tags(paths))}
    hashes = binary_hashes(tags)
    results = []
    for f in files:
        r = ReadResult(f.staging_id, f.path)
        results.append(r)
        if f.staging_id in unread:
            r.problem = unread[f.staging_id]
            continue
        own = tags.get(str(f.path), {})
        if "Error" in own:
            r.read_error = damage.CANNOT_SHOW if suffix_is_photo(f.path) else damage.CUT_OFF_VIDEO
        elif suffix_is_photo(f.path) and damage.details_damage(own):
            r.read_error = damage.DETAILS_UNREAD     # CC-103; the picture step says so instead if it is cut off too
        file_lines = tag_evidence(own, f.path, "file", SKIP_GROUPS, hashes=hashes.get(str(f.path)))
        r.evidence += file_lines
        r.evidence += [Evidence("filename", None, "FileName", f.path.name),
                       Evidence("folder", None, "Directory", str(f.path.parent))]
        r.evidence += [Evidence("os", None, name, value) for name, value in
                       (("FileCreateDate", f.os_created), ("FileModifyDate", f.os_modified),
                        ("FileSize", None if f.size is None else str(f.size))) if value]
        r.clues += [("folder_word", w, "folder") for w in folder_clues(f.folder_words)]
        r.clues += tag_clues(file_lines)
        render_dates: dict[str, str] = {}
        for sidecar_id, kind, path, content in f.sidecars:
            if kind == "iphone_render":
                continue                                     # read above as the copy beside the original
            if kind == "myb":
                lines, dates = bundle_evidence(path, content, sidecar_id)
                r.evidence += lines
                render_dates = render_dates or dates
                continue
            if kind == "aae" and content is not None:
                r.evidence += record_evidence(content, sidecar_id, path)
                continue
            if kind == "picasa_ini":
                lines, clues = _picasa(content or b"", f.path.name)
                r.evidence += [Evidence("sidecar", g, n, v, sidecar_id=sidecar_id, sidecar_path=str(path))
                               for g, n, v in lines]
                r.clues += [(t, v, "sidecar") for t, v in clues]
                continue
            side_tags = tags.get(str(path), {})
            if "Error" in side_tags and r.read_error is None:
                r.read_error = NOTES_UNREAD.format(name=path.name)
            side_lines = tag_evidence(side_tags, path, "sidecar", SIDECAR_SKIP_GROUPS, sidecar_id,
                                      hashes.get(str(path)))
            r.evidence += side_lines
            r.clues += tag_clues(side_lines)
            r.stale[sidecar_id] = is_stale(file_lines, side_lines)
        if f.staging_id in beside:
            r.evidence += _siblings.evidence(tags.get(str(beside[f.staging_id]), {}), beside[f.staging_id])
        elif render_dates:
            r.evidence += _siblings.evidence(render_dates, Path(f"FullSizeRender in {f.path.stem}.myb"))
        r.clues = list(dict.fromkeys((t, v, o) for t, v, o in r.clues if v))
    return results


def write_results(conn: sqlite3.Connection, session_id: str, results: list[ReadResult]) -> None:
    """Store a batch's evidence and clues and move each file on (to 'failed' when it has gone)."""
    now = utc_now()
    for r in results:
        if r.problem:
            conn.execute("UPDATE ImportStaging SET step = 'failed', problem = ?, status_timestamp = ? WHERE id = ?",
                         (r.problem, now, r.staging_id))
            conn.execute("INSERT INTO FileProcessingLog (session_id, source_path, operation, status, "
                         "process_timestamp, error_message) VALUES (?, ?, 'read', 'failed', ?, ?)",
                         (session_id, str(r.path), now, r.problem))
            continue
        conn.executemany(
            "INSERT INTO MetadataEvidence (session_id, staging_id, source_path, origin, sidecar_id, sidecar_path, "
            "tag_group, tag_name, value, binary_length, binary_sha256, read_timestamp) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [(session_id, r.staging_id, str(r.path), e.origin, e.sidecar_id, e.sidecar_path, e.tag_group,
              e.tag_name, e.value, e.binary_length, e.binary_sha256, now) for e in r.evidence])
        conn.executemany(
            "INSERT INTO EventClues (staging_id, source_path, clue_type, value, origin) VALUES (?,?,?,?,?)",
            [(r.staging_id, str(r.path), t, v, o) for t, v, o in r.clues])
        conn.executemany("UPDATE Sidecars SET is_stale = ? WHERE id = ?",
                         [(int(stale), sid) for sid, stale in r.stale.items() if stale])
        conn.execute("UPDATE ImportStaging SET step = 'read', read_error = COALESCE(?, read_error) WHERE id = ?",
                     (r.read_error, r.staging_id))
        if r.read_error:
            conn.execute("INSERT INTO FileProcessingLog (session_id, source_path, operation, status, "
                         "process_timestamp, error_message) VALUES (?, ?, 'read', 'read_error', ?, ?)",
                         (session_id, str(r.path), now, r.read_error))
