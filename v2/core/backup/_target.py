"""The backup folder as the backup run sees it: bound to one library, its files listed, each file
made present and checked, damaged ones set aside (D-45).

What: Target.open() finds or makes the app's folder and checks BACKUP.json (rule 5: one library
per folder); probe() checks the folder keeps files (a rename really moves, bytes read back equal);
listing() lists objects/ (256 folder listings, not one call per file); ensure() makes one file's
bytes present and checked: already checked, found unchecked and read back good, taken in from
seed/, or copied from this computer. A file found damaged is moved to quarantine/ (never deleted)
and copied again (rule 8, error correction).
Why: the backup decides by SHA-256 and its own records, never by dates or sizes alone, and never
trusts a file it has not read back (rule 9: never rely on the folder's clocks).
Outcome: Target, with its counters of what it copied, checked and repaired.
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import stat as stat_mod
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.backup import _layout
from core.backup._fs import FS, ctime_is_real, disk_identity, mount_entry, windows_system_partition, write_back_cache
from core.backup._journal import Journal
from core.backup._safe import Copied, RateLimit, TargetError, Unsafe, is_temp, put_bytes, put_file, target_error
from core.db.connection import utc_now

MIN_FREE = 64 * 1024 * 1024
"""Room the backup always leaves in the folder: a copy that would go below it is not started."""
CHANGING_TRIES = 3


class Refused(Exception):
    def __init__(self, kind: str, words: str, what_to_do: str, can_start_new_line: bool = False,
                 details: dict[str, Any] | None = None):
        super().__init__(words)
        self.kind, self.words, self.what_to_do = kind, words, what_to_do
        self.can_start_new_line = can_start_new_line
        self.details = details or {}

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "words": self.words, "what_to_do": self.what_to_do,
                "can_start_new_line": self.can_start_new_line}


@dataclass
class Candidate:
    path: Path
    root_id: int
    rel: str
    recorded: bool


WINDOWS_SYSTEM_NOTES = (
    "This folder is on this laptop's own Windows partition. It is inside this laptop, so it does not protect "
    "against theft, fire or the laptop dying: keep a backup on another disk or the home server too.",
    "Turn off Windows Fast Startup (Control Panel › Power Options › Choose what the power buttons do). With it "
    "on, Windows leaves this partition half-closed, and this computer can then only read it.",
    "Windows tools such as “Reset this PC” or reinstalling Windows may wipe this partition, and the backup "
    "with it.")
"""Warnings only (Settings › Backup): backing up there is allowed."""


@dataclass
class Target:
    fs: FS
    root: Path
    journal: Journal
    target_id: str = ""
    present: dict[str, int] = field(default_factory=dict)     # objects in the folder now: sha -> size
    checked: dict[str, int] = field(default_factory=dict)     # read back good (journal), and present
    ctimes: dict[str, int] = field(default_factory=dict)      # their ctime as listed (a copy has new ones)
    limit: RateLimit | None = None
    copied_files: int = 0
    copied_bytes: int = 0
    verified: int = 0
    repaired: int = 0
    seeded: int = 0
    warnings: list[str] = field(default_factory=list)
    write_back: str | None = None                             # a share that caches writes here (why)
    quarantined: set[str] = field(default_factory=set)
    _seed: dict[int, list[Path]] | None = None

    # -- binding -----------------------------------------------------------------
    @staticmethod
    def find_root(fs: FS, chosen: Path) -> Path:
        return _layout.backup_folder(chosen, fs)

    def open(self, library_id: str, library_name: str, machine_id: str, *, create: bool) -> None:
        """Read BACKUP.json, or write it in a new or empty folder. Refused for another library."""
        info = self.read_info()
        if info is None:
            if self.fs.exists(self.root) and any(e.name not in ("seed",) and not e.name.startswith(".")
                                                 for e in self._scandir(self.root)):
                raise Refused("other_library", "The backup folder holds files that are not a backup of this "
                              "library, and no record of whose they are.",
                              "Choose an empty folder for this library's backup.")
            if not create:
                raise TargetError("gone", "The backup folder has not been set up yet.")
            try:
                self.fs.mkdirs(self.root)
            except OSError as exc:
                raise target_error(exc, "making the backup folder") from exc
            info = {"format": _layout.FORMAT, "kind": _layout.KIND, "library_id": library_id,
                    "library_name": library_name, "target_id": uuid.uuid4().hex, "created": utc_now(),
                    "created_on": socket.gethostname(), "created_by_machine": machine_id}
            put_bytes(self.fs, self.root / "BACKUP.json", _layout.sealed(info))
            put_bytes(self.fs, self.root / "README.txt", _layout.README.encode("utf-8"))
            script = Path(__file__).with_name("restore_without_the_app.py").read_bytes()
            put_bytes(self.fs, self.root / "restore_without_the_app.py", script)
        if info.get("library_id") != library_id:
            name = info.get("library_name") or "another library"
            raise Refused("other_library", f"This backup folder holds the backup of another library "
                          f"(“{name}”, started {str(info.get('created', ''))[:10]}). "
                          "One folder keeps one library's backup.",
                          "Choose another folder (an empty one) for this library's backup.",
                          details={"library_name": name})
        self.target_id = str(info["target_id"])

    def refresh_script(self) -> None:
        """The folder's restore_without_the_app.py as this version of the app has it (fixes reach old backups)."""
        script = Path(__file__).with_name("restore_without_the_app.py").read_bytes()
        try:
            same = self.fs.read_bytes(self.root / "restore_without_the_app.py") == script
        except OSError:
            same = False
        if not same:
            try:
                put_bytes(self.fs, self.root / "restore_without_the_app.py", script, replace=True)
            except (OSError, TargetError, Unsafe):
                pass                                       # the run finds out at its next write

    def read_info(self) -> dict[str, Any] | None:
        raw: bytes | None
        try:
            raw = self.fs.read_bytes(self.root / "BACKUP.json")
        except (FileNotFoundError, NotADirectoryError):
            return None
        except OSError as exc:
            raise target_error(exc, "reading BACKUP.json") from exc
        info = _layout.unseal(raw)
        if info is None or info.get("kind") != _layout.KIND:
            raise Refused("other_library", "The backup folder's BACKUP.json is damaged, so it is not certain "
                          "whose backup the folder holds. Nothing was written.",
                          "Choose another folder, or look at the folder's contents before using it.")
        return info

    def _scandir(self, path: Path) -> list[os.DirEntry[str]]:
        try:
            return self.fs.scandir(path)
        except (FileNotFoundError, NotADirectoryError):
            return []
        except OSError as exc:
            raise target_error(exc, "listing the backup folder") from exc

    # -- the folder keeps files ---------------------------------------------------
    def probe(self) -> float | None:
        """Write, rename, read back and remove a small file; Unsafe when the folder does not keep it.
        Notes case-insensitive names and Unicode changes (harmless for the backup's own names).
        Returns the measured write speed in bytes per second."""
        data = os.urandom(1 << 20)
        name = self.root / f".probe-{uuid.uuid4().hex[:8]}"
        start = time.monotonic()
        put_bytes(self.fs, name, data)
        took = max(time.monotonic() - start, 1e-6)
        try:
            upper = name.with_name(name.name.upper())
            if self.fs.exists(upper):
                self._warn("Names that differ only by capital letters are the same file in this folder "
                           "(harmless: the backup's own names never differ that way).")
        finally:
            try:
                self.fs.unlink(name)
            except OSError:
                pass
        return len(data) / took

    def check_cache(self) -> str | None:
        """Note a share that keeps writes in a cache here: what is read back may be that cache, so "checked"
        then means checked on this computer, not yet on the server."""
        reason = write_back_cache(self.root)
        if reason:
            self._warn(reason + " Backups are read back here, but whether the server got them is only known "
                       "once the cache has sent them. Mount it without a write cache, or use SMB or NFS with "
                       "default options, to have every file checked on the server.")
        self.write_back = reason
        if windows_system_partition(self.root):
            for words in WINDOWS_SYSTEM_NOTES:
                self._warn(words)
        return reason

    def _warn(self, words: str) -> None:
        if words not in self.warnings:
            self.warnings.append(words)

    # -- listing ------------------------------------------------------------------
    def listing(self) -> None:
        """objects/ as it is now (and remove temporary files a crashed run left: we hold the lock)."""
        present: dict[str, int] = {}
        ctimes: dict[str, int] = {}
        same_times = 0
        for e in self._scandir(_layout.objects(self.root) / ".incoming"):
            try:
                self.fs.unlink(Path(e.path))
            except OSError:
                pass
        for shard in self._scandir(_layout.objects(self.root)):
            if not shard.is_dir(follow_symlinks=False) or len(shard.name) != 2:
                continue
            for e in self._scandir(Path(shard.path)):
                if is_temp(e.name):
                    try:
                        self.fs.unlink(Path(e.path))
                    except OSError:
                        pass
                    continue
                if _layout.HEX64.match(e.name) and e.name.startswith(shard.name):
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    present[e.name] = st.st_size
                    ctimes[e.name] = st.st_ctime_ns
                    same_times += st.st_ctime_ns == st.st_mtime_ns
        self.present = present
        self.ctimes = ctimes
        # Known good only while the file is the very one read back: same size and same ctime. A copy of the
        # folder (by hand, rsync, another disk) has new ctimes, which no copy can keep, so its files are read
        # back again before they count; a remount keeps them (the server's own change times).
        known = self.journal.checked_objects(self.target_id)
        fstype = (mount_entry(self.root) or ("", "", set()))[0]
        if not ctime_is_real(fstype) or (len(present) >= 3 and same_times == len(present)):
            # Change times here are only the modified times (rclone, sshfs and other user-space file systems),
            # which a copy keeps. Checked files then count only on the disk they were read back on: another
            # disk (a copy by hand, another server path, another size) has every file read back again.
            disk = disk_identity(self.root) or ["unknown"]
            key = f"disk:{self.target_id}"
            if self.journal.get(key) != disk:
                self.journal.forget_checked(self.target_id)
                self.journal.put(key, disk)
                known = {}
        self.checked = {h: s for h, (s, c) in known.items() if present.get(h) == s and ctimes.get(h) == c}

    # -- one file present and checked ---------------------------------------------
    def quarantine(self, final: Path) -> None:
        dest = self.root / "quarantine" / f"{final.name}.{uuid.uuid4().hex[:8]}"
        try:
            self.fs.mkdirs(dest.parent)
            self.fs.rename(final, dest)
        except OSError as exc:
            raise target_error(exc, "setting a damaged file aside") from exc
        self.present.pop(final.name, None)
        self.checked.pop(final.name, None)
        self.quarantined.add(final.name)
        self.journal.object_gone(self.target_id, final.name)

    def verify(self, sha: str) -> bool:
        """Read one present file back and compare; a damaged one goes to quarantine. True when good."""
        final = _layout.object_path(self.root, sha)
        try:
            got, size = self.fs.hash_file(final, fresh=True)
        except FileNotFoundError:
            self.present.pop(sha, None)
            self.checked.pop(sha, None)
            self.journal.object_gone(self.target_id, sha)
            return False
        except OSError as exc:
            raise target_error(exc, "reading a backup file back") from exc
        if got == sha:
            self.checked[sha] = size
            self.present[sha] = size
            self.journal.object_checked(self.target_id, sha, size, self._ctime(final))
            self.verified += 1
            return True
        self.quarantine(final)
        return False

    def _ctime(self, path: Path) -> int:
        try:
            c = self.fs.stat(path).st_ctime_ns
        except OSError:
            c = -1
        self.ctimes[path.name] = c
        return c

    def room_for(self, size: int) -> None:
        try:
            free = self.fs.disk_free(self.root)
        except OSError as exc:
            raise target_error(exc, "reading the free space") from exc
        if free - size < MIN_FREE:
            raise TargetError("full", f"The backup folder is full: {_gb(size + MIN_FREE)} more is needed "
                              f"and {_gb(max(free, 0))} is free.")

    def ensure(self, sha: str, size: int, candidates: list[Candidate]) -> Copied:
        """Make sha present and checked. Copied.outcome ok, or the last candidate's reason (changing,
        mismatch with the bytes found, unreadable, none)."""
        if sha in self.checked:
            return Copied("ok", sha, self.checked[sha])
        if sha in self.present and self.verify(sha):
            return Copied("ok", sha, self.checked[sha])
        damaged = sha in self.quarantined
        if self._take_seed(sha, size):
            return Copied("ok", sha, self.checked[sha])
        last = Copied("none", words="no copy of it on this computer")
        for cand in candidates:
            for _ in range(CHANGING_TRIES):
                self.room_for(size)
                result = put_file(self.fs, cand.path, _layout.object_path(self.root, sha), sha, limit=self.limit,
                                  quarantine=self.quarantine)
                if result.outcome != "changing":
                    break
                time.sleep(0.05)
            if result.outcome == "ok":
                self.present[sha] = self.checked[sha] = result.size
                self.journal.object_checked(self.target_id, sha, result.size,
                                            self._ctime(_layout.object_path(self.root, sha)))
                self.copied_files += 1
                self.copied_bytes += result.size
                self.repaired += int(damaged)
                return result
            last = result
        return last

    def store_as_found(self, cand: Candidate) -> Copied:
        """Copy a file as it is now (its bytes differ from its record and the backup holds nothing
        better): the only copy there is must not be lost."""
        st = self.fs.stat(cand.path)
        self.room_for(st.st_size)
        tmp_final = self.root / "objects" / ".incoming" / uuid.uuid4().hex
        result = put_file(self.fs, cand.path, tmp_final, None, limit=self.limit)
        if result.outcome != "ok":
            return result
        final = _layout.object_path(self.root, result.sha256)
        # The copy just made (read back good) is removed only once the one already there is known good;
        # a damaged one there goes to quarantine and this copy takes its place.
        have = result.sha256 in self.checked or (result.sha256 in self.present and self.verify(result.sha256))
        try:
            if have:
                self.fs.unlink(tmp_final)
            else:
                self.fs.mkdirs(final.parent)
                if self.fs.exists(final):
                    self.quarantine(final)
                self.fs.rename(tmp_final, final)
                self.fs.fsync_dir(final.parent)
                if not self.fs.exists(final):
                    raise Unsafe("A file renamed in the backup folder is not there afterwards.")
        except OSError as exc:
            raise target_error(exc, "storing a file") from exc
        if not have and not self.verify(result.sha256):
            return Copied("unreadable", words="it could not be stored")
        self.copied_files += 1
        self.copied_bytes += result.size
        return result

    # -- seed: copies put in the folder by hand -------------------------------------
    def _seed_index(self) -> dict[int, list[Path]]:
        if self._seed is None:
            index: dict[int, list[Path]] = {}
            stack = [self.root / "seed"]
            while stack:
                folder = stack.pop()
                for e in self._scandir(folder):
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(Path(e.path))
                        elif e.is_file(follow_symlinks=False):
                            index.setdefault(e.stat(follow_symlinks=False).st_size, []).append(Path(e.path))
                    except OSError:
                        continue
            self._seed = index
        return self._seed

    def _take_seed(self, sha: str, size: int) -> bool:
        paths = self._seed_index().get(size)
        if not paths:
            return False
        cache = self.journal.local_hashes()
        for path in list(paths):
            try:
                st = self.fs.stat(path)
                if not stat_mod.S_ISREG(st.st_mode):
                    continue
                key = (-1, str(path))
                hit = cache.get(key)
                if hit and (hit[0], hit[1], hit[4]) == (st.st_size, st.st_mtime_ns, st.st_ctime_ns):
                    got = hit[3]
                else:
                    got, _ = self.fs.hash_file(path, fresh=True)
                    self.journal.put_local_hashes([(-1, str(path), st.st_size, st.st_mtime_ns, 0, got,
                                                    st.st_ctime_ns)])
                if got != sha:
                    continue
                final = _layout.object_path(self.root, sha)
                self.fs.mkdirs(final.parent)
                if self.fs.exists(final):
                    self.quarantine(final)
                self.fs.rename(path, final)
                self.fs.fsync_dir(final.parent)
            except OSError as exc:
                raise target_error(exc, "taking in a seeded file") from exc
            paths.remove(path)
            if not self.verify(sha):           # read back where it is now: a moved file must still be good
                return False
            self.seeded += 1
            return True
        return False

    def info_json(self) -> dict[str, Any]:
        return json.loads(json.dumps(self.read_info() or {}))


def _gb(n: int) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{max(n, 0) / 1e6:.0f} MB"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
