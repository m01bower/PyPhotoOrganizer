"""The backup folder's layout, and how a reader finds the newest checked snapshot (D-45).

    <chosen folder>/                   the folder chosen IS the backup folder (CC-078); a backup made
                                       before in "<chosen>/PyPhotoOrganizer Backup/" is still found
      BACKUP.json                      which library this folder belongs to (written once)
      README.txt                       what this is, in plain words
      restore_without_the_app.py       a stand-alone restore (Python 3, nothing else needed)
      lock.json                        the computer backing up now, with its heartbeat
      objects/<ab>/<sha256>            every file's bytes, named by their SHA-256 (never changed)
      quarantine/                      backup files found damaged (kept, never deleted)
      seed/                            copies put here by hand; taken in by their contents
      lines/<line>/latest.json         the newest checked snapshot of the line
      lines/<line>/snapshots/<id>/     library.db, files.json.gz, snapshot.json, CHECKED.json
                                       (and FULLCHECK.json after a whole-backup check)
      lines/<line>/snapshots/.incoming-<id>/   a snapshot being written (never read)

Every name the app writes is plain ASCII (hex, digits, dashes), so case-insensitive shares, Unicode
normalisation, characters Windows or SMB refuse and long paths cannot change or clash with them; the
library's own names (any language, any length) are kept only inside files.json.gz, exactly as they
are, and come back exactly on restore.

A reader (Restore…, the server's viewer of 4.0) calls find_latest(): it trusts latest.json only
when its own checksum and the CHECKED.json it names agree, and otherwise looks for the newest
snapshot with a valid CHECKED.json. A folder without CHECKED.json, or starting with a dot, is never
a snapshot. So a reader never sees a half-written snapshot.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.backup._fs import FS

FOLDER_NAME = "PyPhotoOrganizer Backup"
FORMAT = 1
KIND = "pyphotoorganizer-backup"
MAIN_LINE = "main"
SNAPSHOT_RE = re.compile(r"^(\d{8}T\d{6}Z)-g(\d+)-([0-9a-f]{8})$")
LINE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def backup_folder(chosen: Path, fs: FS) -> Path:
    """The backup's folder for a chosen folder: the chosen folder itself (CC-078). Only a backup made
    before, in the old layout "<chosen>/PyPhotoOrganizer Backup", is still found there; that folder is
    never made again."""
    if not fs.exists(chosen / "BACKUP.json") and fs.exists(chosen / FOLDER_NAME / "BACKUP.json"):
        return chosen / FOLDER_NAME
    return chosen


def objects(root: Path) -> Path:
    return root / "objects"


def object_path(root: Path, sha: str) -> Path:
    return root / "objects" / sha[:2] / sha


def line_dir(root: Path, line: str) -> Path:
    return root / "lines" / line


def snapshots_dir(root: Path, line: str) -> Path:
    return line_dir(root, line) / "snapshots"


def canonical(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def sealed(data: dict[str, Any]) -> bytes:
    """JSON with its own checksum ("self"), so a torn or changed file is recognised."""
    body = {k: v for k, v in data.items() if k != "self"}
    return canonical({**body, "self": hashlib.sha256(canonical(body)).hexdigest()})


def unseal(raw: bytes) -> dict[str, Any] | None:
    try:
        data = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    body = {k: v for k, v in data.items() if k != "self"}
    if data.get("self") != hashlib.sha256(canonical(body)).hexdigest():
        return None
    return body


def read_sealed(fs: FS, path: Path) -> dict[str, Any] | None:
    try:
        return unseal(fs.read_bytes(path))
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return None


def manifest_bytes(manifest: dict[str, Any]) -> bytes:
    return gzip.compress(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode("utf-8"), mtime=0)


def read_manifest(raw: bytes) -> dict[str, Any]:
    return json.loads(gzip.decompress(raw).decode("utf-8"))


@dataclass
class SnapshotRef:
    line: str
    snapshot_id: str
    generation: int
    folder: Path
    checked: dict[str, Any]        # CHECKED.json
    full_check: bool


def parse_id(name: str) -> tuple[str, int] | None:
    m = SNAPSHOT_RE.match(name)
    return (m.group(1), int(m.group(2))) if m else None


def made_from_id(name: str) -> str | None:
    """The UTC time a snapshot's folder name carries, as "made" is written."""
    m = SNAPSHOT_RE.match(name)
    if not m:
        return None
    t = m.group(1)
    return f"{t[0:4]}-{t[4:6]}-{t[6:8]}T{t[9:11]}:{t[11:13]}:{t[13:15]}Z"


def read_checked(fs: FS, folder: Path) -> dict[str, Any] | None:
    data = read_sealed(fs, folder / "CHECKED.json")
    if data is None or data.get("snapshot_id") != folder.name:
        return None
    return data


def list_lines(fs: FS, root: Path) -> list[str]:
    try:
        return sorted(e.name for e in fs.scandir(root / "lines") if e.is_dir() and LINE_RE.match(e.name))
    except (FileNotFoundError, NotADirectoryError):
        return []


def list_snapshots(fs: FS, root: Path, line: str) -> list[SnapshotRef]:
    """The line's checked snapshots, newest (highest generation) first. Folders without a valid
    CHECKED.json are not snapshots."""
    out = []
    try:
        entries = fs.scandir(snapshots_dir(root, line))
    except (FileNotFoundError, NotADirectoryError):
        return []
    for e in entries:
        parsed = parse_id(e.name)
        if not parsed or not e.is_dir():
            continue
        folder = Path(e.path)
        checked = read_checked(fs, folder)
        if checked is None:
            continue
        full = read_sealed(fs, folder / "FULLCHECK.json") is not None
        out.append(SnapshotRef(line, e.name, parsed[1], folder, checked, full))
    out.sort(key=lambda s: (s.generation, s.snapshot_id), reverse=True)
    return out


def snapshot_names(fs: FS, root: Path, line: str) -> list[str]:
    """Every folder named like a snapshot, sealed or not."""
    try:
        return [e.name for e in fs.scandir(snapshots_dir(root, line)) if parse_id(e.name)]
    except (FileNotFoundError, NotADirectoryError):
        return []


def read_pointer(fs: FS, root: Path, line: str) -> dict[str, Any] | None:
    return read_sealed(fs, line_dir(root, line) / "latest.json")


def find_latest(fs: FS, root: Path, line: str = MAIN_LINE) -> SnapshotRef | None:
    """The line's newest checked snapshot, for a reader. The pointer is used when it is whole and
    names a snapshot whose CHECKED.json matches it; otherwise the newest checked snapshot found."""
    pointer = read_pointer(fs, root, line)
    if pointer:
        folder = snapshots_dir(root, line) / str(pointer.get("snapshot_id", ""))
        checked = read_checked(fs, folder) if parse_id(folder.name) else None
        if checked is not None and hashlib.sha256(sealed(checked)).hexdigest() == pointer.get("checked_sha256"):
            parsed = parse_id(folder.name)
            assert parsed is not None
            return SnapshotRef(line, folder.name, parsed[1], folder, checked,
                               read_sealed(fs, folder / "FULLCHECK.json") is not None)
    found = list_snapshots(fs, root, line)
    return found[0] if found else None


README = """PyPhotoOrganizer Backup
=======================

This folder is the backup of one PyPhotoOrganizer library. It was written by the app on
the library's computer, one way only: nothing here is ever copied back by itself.

- lines/main/latest.json names the newest snapshot that was fully checked.
- Each snapshot (lines/<line>/snapshots/<time>-g<generation>-<id>/) holds the library's
  database (library.db), the list of every file with its folder and name (files.json.gz),
  and CHECKED.json, written only after every part was read back and checked.
- objects/ holds each file's bytes once, named by its SHA-256 checksum.

Please do not change, rename or delete anything here by hand.

Every file is read back after it is written. On a share that keeps writes in a cache on the
laptop and sends them to the server later (an rclone, s3fs or similar FUSE mount with a write
cache, SMB mounted with cache=loose, NFS with nocto), that read-back can only prove the laptop's
cached copy; the app then says so instead of "everything checked". Use a share without a write
cache (SMB or NFS with default options, or a disk) to have every file checked on the server.

To restore without the app: run, with Python 3,
    python3 restore_without_the_app.py "<this folder>" "<an empty folder>"
It restores the newest checked snapshot and checks every file's checksum.

To seed a first backup by hand (to save copying a large archive over the network), copy the
archive into the "seed" folder here; the app takes in each file whose contents it needs and
leaves the rest.
"""
