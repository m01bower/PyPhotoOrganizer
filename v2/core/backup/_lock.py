"""One computer at a time in a backup folder (D-45, rule 5).

What: lock.json in the backup folder names the computer and run holding it, with a heartbeat
counter it raises every HEARTBEAT seconds. Another run finding it waits a little: a counter that
moves means someone is backing up now (refused, try later). A lock whose bytes stay unchanged for
STALE seconds, measured by this computer's own clock across runs (never by comparing clocks of two
machines), is stale: it is set aside (renamed, kept) and taken. The holder re-reads the lock before
every step that changes what a reader sees (the pointer, pruning, removing files) and stops if it
is no longer its own, so two computers never interleave those steps.
Why: two machines writing one backup, or one machine running twice, must never interleave.
Outcome: Lock.acquire() / held() / release(); LockBusy carries plain words.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any

from core.backup import _journal
from core.backup._fs import FS
from core.backup._safe import TargetError, nonce, target_error
from core.db.connection import utc_now
from core.shared.jobs import process_start

def awake_clock() -> float:
    """Seconds on a clock that keeps counting while the computer sleeps or hibernates (CLOCK_BOOTTIME on
    Linux; CLOCK_MONOTONIC on macOS and the BSDs, which counts sleep there; time.monotonic elsewhere). The
    heartbeat's age is measured on it: Linux's monotonic clock stops while the laptop is suspended, so a run
    woken after an hour would think its heartbeat went out a moment ago, while another computer has
    rightly taken the lock as stale."""
    for name in ("CLOCK_BOOTTIME", "CLOCK_MONOTONIC"):
        clock = getattr(time, name, None)
        if clock is not None:
            try:
                return time.clock_gettime(clock)
            except OSError:
                continue
    return time.monotonic()


HEARTBEAT = 15.0
WAIT = 40.0
STALE = 600.0


class LockBusy(Exception):
    def __init__(self, words: str, holder: dict[str, Any] | None):
        super().__init__(words)
        self.words = words
        self.holder = holder or {}


class LockLost(Exception):
    """The lock is no longer this run's: stop before changing anything a reader sees."""


class Lock:
    def __init__(self, fs: FS, root: Path, journal: _journal.Journal, machine_id: str, library_id: str,
                 *, heartbeat: float | None = None, wait: float | None = None, stale: float | None = None):
        self.fs, self.root, self.journal = fs, root, journal
        self.path = root / "lock.json"
        self.machine_id, self.library_id = machine_id, library_id
        self.nonce = nonce()
        self.heartbeat = HEARTBEAT if heartbeat is None else heartbeat
        self.wait = WAIT if wait is None else wait
        self.stale = STALE if stale is None else stale
        self.counter = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lost = False
        self._last_beat = awake_clock()
        self._io = threading.Lock()

    def _content(self) -> bytes:
        return json.dumps({"nonce": self.nonce, "machine_id": self.machine_id, "host": socket.gethostname(),
                           "pid": os.getpid(), "pid_start": process_start(os.getpid()), "library_id": self.library_id,
                           "started": utc_now(), "counter": self.counter}).encode()

    def _read(self) -> bytes | None:
        try:
            return self.fs.read_bytes(self.path)
        except FileNotFoundError:
            return None

    @staticmethod
    def _parse(raw: bytes | None) -> dict[str, Any] | None:
        try:
            data = json.loads(raw or b"")
            return data if isinstance(data, dict) else None
        except ValueError:
            return None

    def _mine_dead(self, holder: dict[str, Any] | None) -> bool:
        """The lock of a run of this computer that no longer runs (a crash, kill -9, power loss)."""
        if not holder or holder.get("machine_id") != self.machine_id:
            return False
        pid = holder.get("pid")
        if not isinstance(pid, int):
            return True
        return process_start(pid) != holder.get("pid_start") or (pid == os.getpid() and holder.get("nonce") != self.nonce
                                                                  and not _live_in_process(holder.get("nonce")))

    def _stale(self, raw: bytes) -> bool:
        """True once these exact bytes were seen unchanged for STALE seconds by this computer's clock."""
        digest = hashlib.sha256(raw).hexdigest()
        seen = self.journal.get("lock_seen") or {}
        now = time.time()
        if seen.get("digest") != digest:
            self.journal.put("lock_seen", {"digest": digest, "since": now})
            return self.stale <= 0
        return now - float(seen.get("since", now)) >= self.stale

    def acquire(self) -> None:
        deadline = time.monotonic() + self.wait
        first = self._read()
        tries = 0
        while True:
            tries += 1
            if tries > 50:                   # a folder where creating or moving the lock never takes effect
                raise TargetError("unsafe", "The backup folder does not keep its lock file as written (creating or "
                                            "renaming it did not take effect), so it cannot be used safely.")
            raw = self._read()
            if raw is None:
                if self._create():
                    return
                time.sleep(0.01 * tries)
                continue
            holder = self._parse(raw)
            if self._mine_dead(holder) or self._stale(raw):
                if not self._set_aside(raw):
                    raise LockBusy("Another backup took over this folder a moment ago.", holder)
                if self._read() == raw:
                    raise TargetError("unsafe", "A file renamed in the backup folder is not there afterwards (the "
                                                "old lock file): this folder does not keep renames safely.")
                continue
            if raw != first or time.monotonic() >= deadline:
                host = (holder or {}).get("host") or "another computer"
                same = (holder or {}).get("machine_id") == self.machine_id
                words = ("A backup is already running on this computer." if same else
                         f"{host} is backing up into this folder now." if raw != first else
                         f"{host} was backing up into this folder and has not finished; if it stopped, "
                         f"the folder is taken over after {int(self.stale // 60)} minutes without news from it.")
                raise LockBusy(words, holder)
            time.sleep(min(self.heartbeat / 3, 1.0))

    def _create(self) -> bool:
        try:
            f = self.fs.create_new(self.path)
        except FileExistsError:
            return False
        except OSError as exc:
            if exc.errno == errno.EEXIST:
                return False
            raise target_error(exc, "lock.json") from exc
        try:
            with f:
                self.fs.write(f, self._content())
                self.fs.fsync(f)
        except OSError as exc:
            # This process made the file a moment ago and nobody else may write it: a half-written lock
            # of ours is removed, so it does not look like another computer's for the stale time.
            try:
                self.fs.unlink(self.path)
            except OSError:
                pass
            raise target_error(exc, "lock.json") from exc
        if not self._is_mine():          # a share whose "create only if new" is not reliable
            return False
        _LIVE.add(self.nonce)
        self._last_beat = awake_clock()
        self._thread = threading.Thread(target=self._beat, name="backup-lock", daemon=True)
        self._thread.start()
        return True

    def _set_aside(self, raw: bytes) -> bool:
        """Move the stale lock (these bytes) aside. False when what was moved was not it (another run took the
        lock over in between): it is put back, and that run keeps the lock."""
        holder = self._parse(raw) or {}
        aside = self.root / f"lock.stale-{str(holder.get('nonce', 'unknown'))[:12]}-{nonce()[:6]}.json"
        try:
            self.fs.rename(self.path, aside)
        except FileNotFoundError:
            return True
        except OSError as exc:
            raise target_error(exc, "lock.json") from exc
        self.journal.put("lock_seen", {})
        try:
            moved = self.fs.read_bytes(aside)
        except FileNotFoundError:
            moved = None
        except OSError as exc:
            raise target_error(exc, "lock.json") from exc
        if moved is None or moved == raw:
            return True
        try:                                   # not the stale lock: another run's fresh one; give it back
            if not self.fs.exists(self.path):
                self.fs.rename(aside, self.path)
        except OSError as exc:
            raise target_error(exc, "lock.json") from exc
        return False

    def _is_mine(self) -> bool:
        holder = self._parse(self._read())
        return bool(holder) and holder.get("nonce") == self.nonce

    def _beat(self) -> None:
        while not self._stop.wait(self.heartbeat):
            with self._io:
                if self._stop.is_set():   # released (or the run ended) while this beat waited: write nothing more
                    return
                try:
                    if not self._is_mine():
                        self._lost = True
                        return
                    self.counter += 1
                    tmp = self.root / f".lock.{self.nonce[:12]}.part"
                    with self.fs.create_new(tmp) as f:
                        self.fs.write(f, self._content())
                        self.fs.fsync(f)
                    self.fs.replace(tmp, self.path)
                    self._last_beat = awake_clock()
                except OSError:
                    pass                  # the folder went away: the run finds out at its next step

    def held(self) -> None:
        """Raise LockLost unless the lock is still this run's (called before every visible change)."""
        with self._io:
            try:
                mine = self._is_mine()
            except OSError as exc:
                raise target_error(exc, "lock.json") from exc
        if self._lost or not mine:
            raise LockLost("another run took over the backup folder")
        # A heartbeat that has not got through for half the stale time: another computer may already count
        # this lock as stale, so nothing more is made visible.
        if self.stale > 0 and awake_clock() - self._last_beat > max(self.stale / 2, self.heartbeat * 2):
            raise LockLost("the lock's heartbeat could not be written for too long")

    def release(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        _LIVE.discard(self.nonce)
        with self._io:
            try:
                if self._is_mine():
                    self.fs.unlink(self.path)
            except (OSError, TargetError):
                pass


_LIVE: set[str] = set()
"""Lock nonces held by runs of this process (a same-process lock that is not in it is a crashed run's)."""


def _live_in_process(lock_nonce: Any) -> bool:
    return lock_nonce in _LIVE
