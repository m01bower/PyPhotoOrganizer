"""Restore: a snapshot into a new folder, proven; and one damaged file of this computer (D-45, rule 10).

What: restore() copies a checked snapshot's database and every file it names into an empty folder
(never over the library in use), each file checked by its SHA-256 as it is written and read back.
Names this folder cannot hold as they were (two names that differ only by capital letters on a
case-insensitive disk, Unicode forms a disk merges, characters a disk refuses, names too long) get a
safe name and are listed in renamed. The copy is then proven: integrity check, the row counts,
photos, albums and the dates digest equal those recorded when the snapshot was made, and every
file's hash re-read from the new folder. Finally the restored database is told where its disks are
on this computer (RootLocations), so it opens and finds its photos.
restore_file() brings back one file of this computer whose bytes no longer match its record, from
the backup's copy that matches the record; the damaged file is kept beside it, renamed.
Why: a backup that has never been restored is not trusted; the operator restores, the app never
copies back by itself.
"""
from __future__ import annotations

import errno
import hashlib
import os
import sqlite3
import unicodedata
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.backup import _layout, _snapshot
from core.backup._fs import FS
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import storage


class _Names:
    """Which names this disk treats as the same, and the safe names given so far."""

    def __init__(self, fs: FS, folder: Path):
        probe = folder / f"probe-{uuid.uuid4().hex[:6]}-Aa"
        probe.write_bytes(b"")
        self.fold_case = (folder / probe.name.replace("-Aa", "-aA")).exists()
        probe.unlink()
        nfd = unicodedata.normalize("NFD", "é")
        p2 = folder / f"probe-{uuid.uuid4().hex[:6]}-{nfd}"
        try:
            p2.write_bytes(b"")
            back = [n for n in os.listdir(folder) if n.startswith(p2.name[:12])]
            self.merge_forms = bool(back) and back[0] != p2.name or (folder / unicodedata.normalize(
                "NFC", p2.name)).exists()
            p2.unlink()
        except OSError:
            self.merge_forms = True
        self.seen: set[str] = set()

    def key(self, rel: str) -> str:
        k = unicodedata.normalize("NFC", rel) if self.merge_forms else rel
        return k.casefold() if self.fold_case else k

    def free(self, rel: str) -> str:
        if self.key(rel) not in self.seen:
            self.seen.add(self.key(rel))
            return rel
        folder, _, name = rel.rpartition("/")
        stem, dot, ext = name.rpartition(".")
        stem, ext = (stem, "." + ext) if dot and stem else (name, "")
        n = 2
        while True:
            cand = f"{folder + '/' if folder else ''}{stem} ({n}){ext}"
            if self.key(cand) not in self.seen:
                self.seen.add(self.key(cand))
                return cand
            n += 1


def _safe_rel(rel: str) -> str:
    parts = [storage.safe_name(p)[:200] or "_" for p in rel.split("/")]
    return "/".join(parts)


class BackupSideError(ServiceError):
    """The backup's own bytes: they do not match their checksum, or the backup folder could not be read."""


UNREACHABLE = {errno.ENOTCONN, errno.ENODEV, errno.ESTALE, errno.EHOSTDOWN, errno.ETIMEDOUT, errno.EHOSTUNREACH,
               errno.ENETDOWN, errno.ENETUNREACH, errno.ECONNRESET, errno.ECONNABORTED, errno.ENXIO}
"""Errors of a backup disk or share that dropped away (not of its bytes)."""


class BackupUnreachable(ServiceError):
    """The backup folder cannot be reached right now: nothing is known to be wrong with what it holds."""


def _unreachable(root: Path) -> BackupUnreachable:
    folder = root.parent if root.name == _layout.FOLDER_NAME else root
    return BackupUnreachable(ErrorCode.EXTERNAL_FAILED, f"The backup folder {folder} can't be reached right now. "
                             "Reconnect it and restore again.", {"reason": "backup_unreachable", "folder": str(folder)})


def _backup_side(exc: OSError, root: Path, sha: str) -> ServiceError:
    """A failed read on the backup's side: unreachable when the disk or share dropped away (or the backup folder
    itself is gone), else the backup's own trouble."""
    if exc.errno in UNREACHABLE or (exc.errno == errno.ENOENT and not _reachable(root)):
        return _unreachable(root)
    return BackupSideError(ErrorCode.EXTERNAL_FAILED, f"the backup could not be read: {exc.strerror or exc}",
                           {"sha256": sha})


def _reachable(root: Path) -> bool:
    try:
        return os.path.isdir(root) and os.path.isfile(root / "BACKUP.json")
    except OSError:
        return False


class DestinationError(ServiceError):
    """The folder restored into: the copy written there read back different."""


def root_of(src: Path) -> Path:
    """The backup folder (the one holding BACKUP.json) a file of the backup is in: any folder name (CC-078),
    or the old layout's "PyPhotoOrganizer Backup"."""
    for p in src.parents:
        if p.name == _layout.FOLDER_NAME or os.path.isfile(p / "BACKUP.json"):
            return p
    return src.parent


def _copy_checked(fs: FS, src: Path, dest: Path, sha: str) -> None:
    """Copy src (in the backup) to dest, checked. A trouble on the backup's side raises BackupSideError; one on
    the destination's side raises the OSError of the write (a name the disk refuses, a full or read-only disk)
    or DestinationError (the written copy read back different)."""
    tmp = dest.with_name(f".{uuid.uuid4().hex[:8]}.part")
    h = hashlib.sha256()
    try:
        try:
            fs.drop_cache(src)
            f = fs.open_read(src)
        except OSError as exc:
            raise _backup_side(exc, root_of(src), sha) from exc
        with f, open(tmp, "xb") as out:
            chunks = iter(fs.read_chunks(f, src))
            while True:
                try:
                    chunk = next(chunks)
                except StopIteration:
                    break
                except OSError as exc:
                    raise _backup_side(exc, root_of(src), sha) from exc
                h.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if h.hexdigest() != sha:
            raise BackupSideError(ErrorCode.EXTERNAL_FAILED, "the backup's copy failed its checksum", {"sha256": sha})
        got, _ = FS().hash_file(tmp, fresh=True)
        if got != sha:
            raise DestinationError(ErrorCode.EXTERNAL_FAILED, "the restored copy read back different",
                                   {"sha256": sha})
        _place(tmp, dest)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _place(tmp: Path, dest: Path) -> None:
    """Give tmp its final name, never over a file that is there (EEXIST instead)."""
    try:
        os.link(tmp, dest)                  # fails when dest exists, on every disk that has links
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EXDEV, errno.EMLINK, errno.ENOSYS):
            raise
        if os.path.lexists(dest):           # a disk without links (FAT, some shares): only this restore writes here
            raise FileExistsError(errno.EEXIST, "File exists", str(dest)) from exc
        os.rename(tmp, dest)
        return
    os.unlink(tmp)


def find_snapshot(fs: FS, root: Path, snapshot_id: str) -> _layout.SnapshotRef:
    for line in _layout.list_lines(fs, root):
        for s in _layout.list_snapshots(fs, root, line):
            if s.snapshot_id == snapshot_id:
                return s
    raise ServiceError(ErrorCode.NOT_FOUND, f"snapshot {snapshot_id} was not found", {"kind": "snapshot",
                                                                                      "id": snapshot_id})


def _when(made: Any) -> str:
    try:
        when = datetime.strptime(str(made), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone()
    except ValueError:
        return "at an unknown time"
    return when.strftime("%Y-%m-%d %H:%M")


def _database_damaged(fs: FS, root: Path, snap: _layout.SnapshotRef) -> ServiceError:
    """The plain-words error when the chosen backup's database copy fails its checksum: choose the previous
    backup, which is named (the newest older one in the same line)."""
    older = [s for s in _layout.list_snapshots(fs, root, snap.line) if s.generation < snap.generation]
    made = _when(snap.checked.get("made"))
    if older:
        prev = older[0]
        return ServiceError(ErrorCode.EXTERNAL_FAILED,
                            f"The library's database in the backup made {made} is damaged, so that backup cannot "
                            f"be restored. Choose the previous backup, made {_when(prev.checked.get('made'))}, "
                            "and restore again.",
                            {"reason": "database_damaged", "snapshot_id": snap.snapshot_id,
                             "previous": {"snapshot_id": prev.snapshot_id, "made": prev.checked.get("made")}})
    return ServiceError(ErrorCode.EXTERNAL_FAILED,
                        f"The library's database in the backup made {made} is damaged, and there is no earlier "
                        "backup to choose. The files can still be restored with restore_without_the_app.py in the "
                        "backup folder.", {"reason": "database_damaged", "snapshot_id": snap.snapshot_id,
                                           "previous": None})


def _destination_failed(dest: Path, snap: _layout.SnapshotRef, exc: BaseException) -> ServiceError:
    """The plain-words error when the folder restored into fails (full, read-only, gone, or a copy written there
    reads back different): the backup is not to blame."""
    if isinstance(exc, OSError):
        why = exc.strerror or str(exc)
    elif isinstance(exc, DestinationError):
        why = "the copy written there read back different"
    else:
        why = str(exc)
    return ServiceError(ErrorCode.EXTERNAL_FAILED,
                        f"Couldn't write the restored library to {dest}: {why}. The backup itself is fine; choose a "
                        "folder on a disk with room that this computer may write to, and restore again.",
                        {"reason": "destination_failed", "snapshot_id": snap.snapshot_id, "folder": str(dest)})


def restore(fs: FS, root: Path, snapshot_id: str, dest: Path, machine_id: str,
            progress: Callable[[int, int, str], None], should_stop: Callable[[], bool]) -> dict[str, Any]:
    if not _reachable(root):
        raise _unreachable(root)
    snap = find_snapshot(fs, root, snapshot_id)
    shas = snap.checked["sha256"]
    try:
        raw = fs.read_bytes(snap.folder / "files.json.gz")
    except OSError as exc:
        err = _backup_side(exc, root, shas.get("files.json.gz", ""))
        if isinstance(err, BackupUnreachable):
            raise err from exc
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the snapshot's file list cannot be read in the backup") from exc
    if hashlib.sha256(raw).hexdigest() != shas["files.json.gz"]:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the snapshot's file list is damaged in the backup")
    manifest = _layout.read_manifest(raw)
    meta = _layout.read_sealed(fs, snap.folder / "snapshot.json") or {}
    expected = meta.get("database") or {}
    try:
        (dest / "database").mkdir(parents=True, exist_ok=True)
        (dest / "files").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise _destination_failed(dest, snap, exc) from exc
    name = storage.safe_name(str(meta.get("library_name") or "library"))[:80] or "library"
    db_path = dest / "database" / f"{name}.db"
    try:
        _copy_checked(fs, snap.folder / "library.db", db_path, shas["library.db"])
    except BackupUnreachable:
        raise
    except BackupSideError as exc:
        raise _database_damaged(fs, root, snap) from exc
    except (OSError, DestinationError) as exc:
        raise _destination_failed(dest, snap, exc) from exc
    facts = _snapshot.facts(db_path)
    names = _Names(fs, dest / "files")
    root_dirs: dict[int, Path] = {}
    for rid, info in sorted(manifest["roots"].items(), key=lambda kv: int(kv[0])):
        folder = dest / "files" / f"{int(rid)} {storage.safe_name(str(info.get('name') or 'disk'))[:60]}"
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise _destination_failed(dest, snap, exc) from exc
        root_dirs[int(rid)] = folder
    renamed: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []
    restored = 0
    files = manifest["files"]
    for i, (rid, rel, sha, size, flag) in enumerate(files):
        if should_stop():
            raise ServiceError(ErrorCode.CONFLICT, "the restore was stopped; restore again into a new folder")
        progress(i, len(files), f"Restoring {i + 1:,} of {len(files):,} files")
        base = root_dirs[int(rid)]
        attempt = names.free(rel)
        for tries in range(4):
            target = base.joinpath(*attempt.split("/"))
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                _copy_checked(fs, _layout.object_path(root, sha), target, sha)
                if attempt != rel:
                    renamed.append({"from": f"{rid}/{rel}", "to": f"{rid}/{attempt}"})
                restored += 1
                break
            except OSError as exc:
                if tries == 3 or exc.errno not in (errno.EINVAL, errno.ENAMETOOLONG, errno.EILSEQ, errno.EEXIST):
                    failed.append({"path": f"{rid}/{rel}", "reason": exc.strerror or str(exc)})
                    break
                # A name this disk refuses, or one taken: a safe name, itself registered as taken, so it can
                # never land on another restored file.
                attempt = names.free(_safe_rel(attempt))
            except BackupUnreachable:
                raise                                      # the disk or share went away: stop, say so
            except ServiceError as exc:
                failed.append({"path": f"{rid}/{rel}", "reason": exc.message})
                break
    # Proof: the database as backed up, and every file read back from the new folder.
    hashes_ok = not failed
    moved_to = {r["from"]: r["to"].split("/", 1)[1] for r in renamed}
    for rid, rel, sha, size, flag in files:
        moved = moved_to.get(f"{rid}/{rel}", rel)
        path = root_dirs[int(rid)].joinpath(*moved.split("/"))
        if not path.exists() or FS().hash_file(path, fresh=True)[0] != sha:
            hashes_ok = False
    counts_match = (facts["integrity"] and facts["counts"] == expected.get("counts")
                    and facts["dates_digest"] == expected.get("dates_digest"))
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("DELETE FROM RootLocations WHERE machine_id = ?", (machine_id,))
        for rid, folder in root_dirs.items():
            if conn.execute("SELECT 1 FROM StorageRoots WHERE id = ?", (rid,)).fetchone():
                conn.execute("INSERT OR REPLACE INTO RootLocations (root_id, machine_id, path, verified_timestamp) "
                             "VALUES (?, ?, ?, ?)", (rid, machine_id, str(folder),
                                                     datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        conn.commit()
    finally:
        conn.close()
    from core.db.connection import open_database
    opened = open_database(db_path)
    try:
        photos = opened.query_one("SELECT COUNT(*) FROM PhotoIds")[0]
        albums = opened.query_one("SELECT COUNT(*) FROM Albums")[0]
    finally:
        opened.close()
    ok = facts["integrity"] and counts_match and hashes_ok
    words = (f"Restored {restored:,} files and the database. Every file's checksum matches, and the database opened "
             f"with {photos:,} photos and {albums:,} albums, as backed up." if ok else
             f"Restored {restored:,} files; {len(failed):,} could not be restored and the proof did not pass: see "
             "the list.")
    if renamed:
        words += f" {len(renamed):,} names were changed because this disk cannot hold them as they were."
    return {"folder": str(dest), "database": str(db_path), "files_restored": restored, "files_failed": len(failed),
            "renamed": renamed, "integrity": bool(facts["integrity"]), "counts_match": bool(counts_match),
            "hashes_match": hashes_ok, "photos": int(photos), "albums": int(albums), "words": words,
            "failed": failed[:200]}


def restore_file(fs: FS, root: Path, local: Path, expected: str) -> str | None:
    """Put the backup's copy of expected at local; the damaged file is kept beside it. Returns the
    damaged copy's name, or None when there was no file."""
    src = _layout.object_path(root, expected)
    if not fs.exists(src):
        raise ServiceError(ErrorCode.NOT_FOUND, "the backup holds no copy that matches this file's record",
                           {"kind": "backup_copy"})
    if local.exists():
        got, _ = fs.hash_file(local, fresh=False)
        if got == expected:
            raise ServiceError(ErrorCode.CONFLICT, "this file matches its record: there is nothing to restore")
    incoming = local.with_name(f".{uuid.uuid4().hex[:8]}.restoring")
    _copy_checked(fs, src, incoming, expected)
    damaged = None
    if local.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        stem, dot, ext = local.name.rpartition(".")
        damaged = f"{stem}.damaged-{stamp}.{ext}" if dot and stem else f"{local.name}.damaged-{stamp}"
        os.rename(local, local.with_name(damaged))
    os.rename(incoming, local)
    return damaged
