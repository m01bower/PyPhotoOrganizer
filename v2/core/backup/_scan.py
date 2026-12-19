"""What the library holds on this computer: every file of the archive, video, prior-revision and
delete-vault disks, with the SHA-256 the database records for it (D-45, rule 4).

What: walks each such disk this computer knows (every file, known to the database or not; links
are not followed) and joins the database's records: UniquePhotos (root, path, file_hash) and the
delete vault's unpurged DeletedFiles. A recorded file's SHA-256 is its record (never re-read when
it is already in the backup); a file the database does not know is hashed once and cached by size,
modified time and inode in the journal.
Why: rule 7, a copy is good only when its bytes equal the archive file's recorded hash; and a
disk that is not connected must not make the backup forget its files.
Outcome: Scan with files (what is on this computer now), records and roots.
"""
from __future__ import annotations

import os
import sqlite3
import stat as stat_mod
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from core.backup._fs import FS
from core.shared import storage

KINDS = ("archive", "video", "prior_revision", "delete_vault")
JUNK = {".DS_Store", "Thumbs.db", "desktop.ini", ".localized"}


@dataclass
class Root:
    root_id: int
    kind: str
    name: str
    status: str
    path: Path | None              # on this computer; None when it does not know where


@dataclass
class Local:
    path: Path
    size: int
    mtime_ns: int
    ino: int
    raw: str = ""                  # the name as the disk gives it (Unicode form as it is)
    ctime_ns: int = 0              # changes on every write, even one that keeps size and mtime


@dataclass
class Scan:
    roots: dict[int, Root]
    records: dict[tuple[int, str], tuple[str, int]]          # (root, rel) -> (sha256, size)
    files: dict[tuple[int, str], Local] = field(default_factory=dict)
    reachable: set[int] = field(default_factory=set)
    unreadable_dirs: list[tuple[int, str, str]] = field(default_factory=list)   # (root, rel folder, why)
    links: list[tuple[int, str]] = field(default_factory=list)


def read_roots(conn: sqlite3.Connection, machine_id: str) -> dict[int, Root]:
    rows = conn.execute(
        "SELECT r.id, r.kind, r.name, r.status, l.path FROM StorageRoots r LEFT JOIN RootLocations l "
        "ON l.root_id = r.id AND l.machine_id = ? WHERE r.kind IN ('archive', 'video', 'prior_revision', "
        "'delete_vault') ORDER BY r.id", (machine_id,)).fetchall()
    return {int(r[0]): Root(int(r[0]), r[1], r[2], r[3], Path(r[4]) if r[4] else None) for r in rows}


def read_records(conn: sqlite3.Connection, roots: dict[int, Root]) -> dict[tuple[int, str], tuple[str, int]]:
    out: dict[tuple[int, str], tuple[str, int]] = {}
    vault = conn.execute(
        "SELECT vault_root_id, relative_vault_path, file_hash, COALESCE(file_size, -1) FROM DeletedFiles "
        "WHERE purged_timestamp IS NULL AND COALESCE(is_restored, 0) = 0 AND vault_root_id IS NOT NULL "
        "AND relative_vault_path IS NOT NULL").fetchall()
    photos = conn.execute(
        "SELECT u.root_id, u.relative_path, u.file_hash, u.file_size FROM UniquePhotos u "
        "WHERE u.root_id IS NOT NULL AND u.relative_path IS NOT NULL AND NOT EXISTS (SELECT 1 FROM DeletedFiles d "
        "WHERE d.file_hash = u.file_hash AND COALESCE(d.is_restored, 0) = 0)").fetchall()   # in the vault: its
    #   archive path is history (the vault's own record names where the file is)
    for root_id, rel, sha, size in [*vault, *photos]:       # a photo's own record wins over the vault's
        if int(root_id) in roots and isinstance(sha, str) and len(sha) == 64:
            out[(int(root_id), unicodedata.normalize("NFC", rel))] = (sha.lower(), int(size))
    return out


def walk(fs: FS, scan: Scan, excluded: set[Path]) -> None:
    """Fill scan.files with every regular file of every root this computer can reach."""
    root_paths = {r.path.resolve() for r in scan.roots.values() if r.path}
    for root in scan.roots.values():
        if root.path is None:
            continue
        try:
            if not stat_mod.S_ISDIR(fs.stat(root.path).st_mode):
                continue
        except OSError:
            continue
        base = root.path.resolve()
        found: dict[tuple[int, str], Local] = {}
        stack = [(base, "")]
        while stack:
            folder, prefix = stack.pop()
            try:
                entries = fs.scandir(folder)
            except OSError as exc:
                scan.unreadable_dirs.append((root.root_id, prefix, exc.strerror or str(exc)))
                continue
            for e in entries:
                p = Path(e.path)
                rel_raw = f"{prefix}{e.name}"
                try:
                    if e.is_symlink():
                        scan.links.append((root.root_id, rel_raw))
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if p in root_paths or p in excluded:
                            continue        # another disk's folder inside this one, or the journal
                        stack.append((p, rel_raw + "/"))
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    if e.name in JUNK or (e.name.startswith(".") and e.name.endswith(".part")) or p in excluded \
                            or storage.is_app_file(e.name):       # the folder's mark, ExifTool's temporary file
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError as exc:
                    scan.unreadable_dirs.append((root.root_id, rel_raw, exc.strerror or str(exc)))
                    continue
                rel = unicodedata.normalize("NFC", rel_raw)
                here = Local(p, st.st_size, st.st_mtime_ns, st.st_ino, rel_raw, st.st_ctime_ns)
                other = found.get((root.root_id, rel))
                if other is not None:              # two names that differ only by Unicode form (Linux):
                    if rel_raw == rel:             # the NFC name keeps the NFC key, the other its own
                        found[(root.root_id, other.raw)] = other
                    else:
                        rel = rel_raw
                found[(root.root_id, rel)] = here
        scan.files.update(found)
        scan.reachable.add(root.root_id)


def scan(fs: FS, conn: sqlite3.Connection, machine_id: str, excluded: set[Path]) -> Scan:
    roots = read_roots(conn, machine_id)
    s = Scan(roots=roots, records=read_records(conn, roots))
    walk(fs, s, {p.resolve() for p in excluded})
    return s


def excluded_paths(database_path: Path, journal_dir: Path) -> set[Path]:
    """The live database's own files and this computer's journal: never backed up as files."""
    out = {journal_dir}
    for suffix in ("", "-wal", "-shm", "-journal"):
        out.add(Path(str(database_path) + suffix))
    return {Path(os.path.abspath(p)) for p in out}
