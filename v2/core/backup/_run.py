"""One backup run, step by step (D-45).

What, in order (each step boundary is a point a crash is injected at in the tests):
 1. The backup folder is found (unreachable: the run ends quietly), bound to this library
    (BACKUP.json), locked, and probed (a written file must read back equal after its rename).
 2. The line's newest checked snapshot must be one this database made (its lineage); otherwise
    the run is refused in plain words and nothing is written.
 3. This computer's files are scanned and the live database fingerprinted. Nothing new since the
    last snapshot: every file of that snapshot is made sure present (missing or damaged ones are
    copied again), a sample is read back, and the run ends ("nothing_new"): a second run in a
    row changes nothing.
 4. Otherwise the generation is raised, the database snapshot taken (online backup API) and
    integrity-checked, and every file's bytes made present and checked (copied, or taken from seed/).
 5. The snapshot is written into lines/<line>/snapshots/.incoming-<id>/ (database, files list,
    snapshot.json), the database is read back and test-restored, CHECKED.json is written, the
    folder is renamed to <id>, and only then latest.json is replaced to name it.
 6. Spot check (a rotating sample read back), pruning of old snapshots and removal of files no
    snapshot needs, both after the newer snapshot is checked and only while the lock is held.
Why: rules 2, 3, 4, 6, 7, 8.
Outcome: run(env) returns the job result: outcome checked, nothing_new, stopped, unreachable,
refused or failed, with counts.
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import sqlite3
import stat as stat_mod
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from core.backup import _identity, _layout, _prune, _scan, _snapshot
from core.backup._fs import FS, WINDOWS_READ_ONLY, WINDOWS_READ_ONLY_FIX, point, windows_read_only
from core.backup._journal import Journal
from core.backup._lock import Lock, LockBusy, LockLost
from core.backup._safe import RateLimit, TargetError, Unsafe, hash_local, put_bytes, put_file, target_error
from core.backup._target import Candidate, Refused, Target
from core.db.connection import Database, utc_now
from core.shared import automount

BACKGROUND_RATE = 40 * 1000 * 1000
SPOT_MIN, SPOT_SHARE, SPOT_MAX_BYTES = 20, 100, 1 << 30


class Stop(Exception):
    """Asked to stop (pause, cancel, the app closing): everything done so far is kept."""


@dataclass
class Env:
    db: Database
    journal: Journal
    fs: FS
    machine_id: str
    settings: dict[str, Any]
    should_stop: Callable[[], bool] = lambda: False
    progress: Callable[..., None] = lambda done, total=None, message=None: None
    lock_timing: dict[str, float] = field(default_factory=dict)
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    @property
    def work(self) -> Path:
        p = self.journal.folder / "work"
        p.mkdir(parents=True, exist_ok=True)
        return p


@dataclass
class Plan:
    """What the snapshot holds: (root, rel) -> [sha256, size, flag]; flag "" | carried | differs."""
    entries: dict[tuple[int, str], list[Any]] = field(default_factory=dict)
    cands: dict[str, list[Candidate]] = field(default_factory=dict)
    not_stored: dict[tuple[int, str], str] = field(default_factory=dict)
    missing_here: set[tuple[int, str]] = field(default_factory=set)
    hidden: set[tuple[int, str]] = field(default_factory=set)       # on a disk not connected, or unreadable
    problems: list[dict[str, Any]] = field(default_factory=list)

    def add(self, key: tuple[int, str], sha: str, size: int, flag: str = "", cand: Candidate | None = None) -> None:
        self.entries[key] = [sha, size, flag]
        self.not_stored.pop(key, None)
        if cand is not None:
            self.cands.setdefault(sha, []).append(cand)
        else:
            self.cands.setdefault(sha, [])

    def drop(self, key: tuple[int, str], why: str) -> None:
        self.entries.pop(key, None)
        self.not_stored[key] = why

    def digest(self) -> str:
        body = {"e": sorted([[k[0], k[1], *v] for k, v in self.entries.items()]),
                "n": sorted([[k[0], k[1], v] for k, v in self.not_stored.items()])}
        return hashlib.sha256(_layout.canonical(body)).hexdigest()


def snapshot_name(now: datetime) -> Callable[[int], str]:
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    return lambda gen: f"{stamp}-g{gen}-{uuid.uuid4().hex[:8]}"


def _file_problem(plan: Plan, kind: str, key: tuple[int, str], words: str, what: str, can_restore: bool) -> None:
    plan.problems.append({"key": f"{kind}:{key[0]}:{key[1]}", "kind": kind, "words": words, "what_to_do": what,
                          "root_id": key[0], "rel": key[1], "can_restore": can_restore})


def _name(rel: str) -> str:
    return rel.rsplit("/", 1)[-1]


# -- what the snapshot holds ------------------------------------------------------------------

def build_plan(env: Env, s: _scan.Scan, records: dict[tuple[int, str], tuple[str, int]],
               prev: dict[tuple[int, str], list[Any]]) -> Plan:
    plan = Plan()
    cache = env.journal.local_hashes()
    new_cache: list[tuple[int, str, int, int, int, str]] = []
    by_root: dict[int, list[tuple[int, str]]] = {}
    for key in prev:
        by_root.setdefault(key[0], []).append(key)
    files_by_root: dict[int, int] = {}
    for key in s.files:
        files_by_root[key[0]] = files_by_root.get(key[0], 0) + 1
    unreadable = [(r, p) for r, p, _ in s.unreadable_dirs]
    for root in s.roots.values():
        rid = root.root_id
        reachable = rid in s.reachable
        # A folder that looks empty while the database still names files on it is a disk not mounted
        # (an empty mount point); empty with nothing recorded there (a delete vault just emptied) is empty.
        if reachable and not files_by_root.get(rid) and by_root.get(rid) and any(k[0] == rid for k in records):
            reachable = False
            plan.problems.append({"key": f"disk_not_found:{rid}", "kind": "disk_not_found",
                                  "words": f"{root.name} looks empty on this computer (it held "
                                           f"{len(by_root[rid]):,} files at the last backup).",
                                  "what_to_do": "Connect the disk, or check its folder. Its files are kept from "
                                                "the last backup meanwhile.", "root_id": rid, "rel": None,
                                  "can_restore": False})
        elif not reachable and (by_root.get(rid) or any(k[0] == rid for k in records)):
            plan.problems.append({"key": f"disk_not_found:{rid}", "kind": "disk_not_found",
                                  "words": f"{root.name} is not connected to this computer, so its files were "
                                           "not looked at.",
                                  "what_to_do": "Connect it before the next backup. Its files are kept from the "
                                                "last backup meanwhile.", "root_id": rid, "rel": None,
                                  "can_restore": False})
        keys = {k for k in records if k[0] == rid}
        if reachable:
            keys |= {k for k in s.files if k[0] == rid}
        else:
            keys |= set(by_root.get(rid, []))
        for key in sorted(keys):
            rec = records.get(key)
            loc = s.files.get(key) if reachable else None
            hidden = not reachable or (loc is None and any(r == rid and key[1].startswith(p) for r, p in unreadable))
            if hidden:
                plan.hidden.add(key)
                if rec:
                    plan.add(key, rec[0], rec[1])
                elif key in prev:
                    plan.add(key, prev[key][0], prev[key][1], "carried")
                continue
            if rec:
                plan.add(key, rec[0], loc.size if loc else rec[1], "",
                         Candidate(loc.path, key[0], key[1], True) if loc else None)
                if loc is None:
                    plan.missing_here.add(key)
                continue
            assert loc is not None
            hit = cache.get(key)
            if hit and (hit[0], hit[1], hit[2], hit[4]) == (loc.size, loc.mtime_ns, loc.ino, loc.ctime_ns):
                sha = hit[3]
            else:
                try:
                    got = hash_local(env.fs, loc.path)
                except OSError as exc:
                    got = None
                    _carry_or_drop(plan, key, prev, "unreadable")
                    _file_problem(plan, "unreadable", key, f"{_name(key[1])} could not be read on this computer "
                                  f"({exc.strerror or exc}).", "Check the disk; it is tried again next time.", False)
                    continue
                if got is None:
                    _carry_or_drop(plan, key, prev, "changing")
                    _file_problem(plan, "changing", key, f"{_name(key[1])} kept changing while it was read.",
                                  "Nothing to do: it is tried again at the next backup.", False)
                    continue
                sha = got[0]
                new_cache.append((key[0], key[1], loc.size, loc.mtime_ns, loc.ino, sha, loc.ctime_ns))
            plan.add(key, sha, loc.size, "", Candidate(loc.path, key[0], key[1], False))
            if env.should_stop():
                env.journal.put_local_hashes(new_cache)
                raise Stop()
    env.journal.put_local_hashes(new_cache)
    for root_id, rel in s.links:
        _file_problem(plan, "unreadable", (root_id, rel), f"{_name(rel)} is a link to another place; links are "
                      "not followed or backed up.", "Put the file itself in the archive if it should be kept.", False)
    return plan


def _carry_or_drop(plan: Plan, key: tuple[int, str], prev: dict[tuple[int, str], list[Any]], why: str) -> None:
    if key in prev:
        plan.add(key, prev[key][0], prev[key][1], "carried")
    else:
        plan.drop(key, why)


# -- making the files present ----------------------------------------------------------------

def live_record(env: Env, key: tuple[int, str]) -> str | None:
    row = env.db.query_one("SELECT file_hash FROM UniquePhotos WHERE root_id = ? AND relative_path = ?", key)
    return str(row[0]) if row else None


def suspect(env: Env, plan: Plan | None, key: tuple[int, str], path: Path, actual: str, expected: str,
            stored: bool) -> None:
    """A file of this computer whose bytes differ from its record: damaged when seen twice the same."""
    if live_record(env, key) == actual:
        return                                   # changed by the app after the snapshot: not damage
    st = env.fs.stat(path)
    row = env.journal.q("SELECT size, mtime_ns, sha256 FROM suspect WHERE root_id = ? AND rel = ?", key)
    if row and (row[0][0], row[0][1], row[0][2]) == (st.st_size, st.st_mtime_ns, actual):
        words = (f"{_name(key[1])} no longer matches its record on this computer: it is damaged or was changed "
                 "by another program.")
        what = ("The backup keeps the good copy. Use Restore this file from the backup, or check the disk."
                if stored else "The backup holds no older copy of it, so this computer's file was backed up as "
                               "it is. Check the photo.")
        env.journal.set_problem(f"damaged_here:{key[0]}:{key[1]}", "damaged_here", words, what, "file",
                                root_id=key[0], rel=key[1], can_restore=stored)
        return
    with env.journal.tx() as c:
        c.execute("INSERT INTO suspect VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (root_id, rel) DO UPDATE SET "
                  "size = excluded.size, mtime_ns = excluded.mtime_ns, sha256 = excluded.sha256, "
                  "first_seen = excluded.first_seen", (*key, st.st_size, st.st_mtime_ns, actual, utc_now()))


def cleared(env: Env, key: tuple[int, str]) -> None:
    with env.journal.tx() as c:
        c.execute("DELETE FROM suspect WHERE root_id = ? AND rel = ?", key)
    env.journal.clear_problem(f"damaged_here:{key[0]}:{key[1]}")


def make_present(env: Env, tgt: Target, plan: Plan) -> None:
    """Every entry's bytes present and checked in the folder; entries that cannot be are dropped or
    carried, with the problem said."""
    shas = sorted({v[0] for v in plan.entries.values()})
    keys_of: dict[str, list[tuple[int, str]]] = {}
    for key, v in plan.entries.items():
        keys_of.setdefault(v[0], []).append(key)
    todo = [h for h in shas if h not in tgt.checked]
    total_bytes = sum(plan.entries[keys_of[h][0]][1] for h in todo)
    done_bytes = 0
    for i, sha in enumerate(todo):
        if env.should_stop():
            raise Stop()
        size = plan.entries[keys_of[sha][0]][1]
        env.progress(i, len(todo), f"Copying {i + 1:,} of {len(todo):,} files ({_size(done_bytes)} of "
                                   f"{_size(total_bytes)})")
        result = tgt.ensure(sha, size, plan.cands.get(sha, []))
        done_bytes += size
        if result.outcome == "ok":
            for key in keys_of[sha]:
                plan.entries[key][1] = result.size or size
            continue
        for key in keys_of[sha]:
            cand = next((c for c in plan.cands.get(sha, []) if (c.root_id, c.rel) == key), None)
            if key in plan.hidden:
                plan.drop(key, "disk_not_found")       # told once for the whole disk
                continue
            if result.outcome == "mismatch" and cand is not None and cand.recorded:
                stored = tgt.store_as_found(cand)
                suspect(env, plan, key, cand.path, result.sha256, sha, False)
                if stored.outcome == "ok":
                    plan.add(key, stored.sha256, stored.size, "differs")
                    continue
            if key in plan.missing_here or not plan.cands.get(sha):
                why = "missing"
            else:
                why = result.outcome if result.outcome in ("changing", "unreadable") else "unreadable"
            plan.drop(key, why)
            if why == "changing":
                _file_problem(plan, "changing", key, f"{_name(key[1])} kept changing while it was copied.",
                              "Nothing to do: it is tried again at the next backup.", False)
            elif why == "missing":
                _file_problem(plan, "missing_here", key, f"{_name(key[1])} is missing on this computer and was "
                              "never backed up.", "Look for it on the archive disk; nothing can bring it back "
                              "from the backup.", False)
            else:
                _file_problem(plan, "unreadable", key, f"{_name(key[1])} could not be read on this computer "
                              f"({result.words}).", "Check the disk; it is tried again next time.", False)
    for v in plan.entries.values():                 # the size is the stored bytes' size, whatever was guessed
        if v[0] in tgt.checked:
            v[1] = tgt.checked[v[0]]
    for key in plan.missing_here:
        if key in plan.entries and plan.entries[key][0] in tgt.checked:
            _file_problem(plan, "missing_here", key, f"{_name(key[1])} is missing on this computer; the backup "
                          "holds it.", "Use Restore this file from the backup.", True)
    point("objects_done")


def _size(n: int) -> str:
    for unit, step in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6)):
        if n >= step:
            return f"{n / step:.1f} {unit}"
    return f"{n / 1e3:.0f} KB"


# -- spot check ------------------------------------------------------------------------------

def spot_check(env: Env, tgt: Target, plan: Plan) -> int:
    """Read back the next slice of the folder's files (rotating), and the matching files of this
    computer; damaged backup files are set aside and copied again. Returns how many were read."""
    hashes = sorted(tgt.checked)
    if not hashes:
        return 0
    cursor = env.journal.get(f"spot:{tgt.target_id}", "")
    start = next((i for i, h in enumerate(hashes) if h > cursor), 0)
    want = max(SPOT_MIN, len(hashes) // SPOT_SHARE)
    taken, read_bytes = [], 0
    for j in range(min(want, len(hashes))):
        h = hashes[(start + j) % len(hashes)]
        taken.append(h)
        read_bytes += tgt.checked.get(h, 0)
        if read_bytes > SPOT_MAX_BYTES:
            break
    keys_of: dict[str, list[tuple[int, str]]] = {}
    for key, v in plan.entries.items():
        keys_of.setdefault(v[0], []).append(key)
    for h in taken:
        if env.should_stop():
            raise Stop()
        size = tgt.checked.get(h, 0)
        if not tgt.verify(h):
            fixed = tgt.ensure(h, size, plan.cands.get(h, []))
            name = _name(keys_of.get(h, [(0, h[:12])])[0][1])
            if fixed.outcome == "ok":
                plan.problems.append({"key": f"repaired:{h}", "kind": "damaged_in_backup",
                                      "words": f"The backup's copy of {name} was damaged; it was copied again "
                                               "from this computer.", "what_to_do": "Nothing to do.",
                                      "root_id": None, "rel": None, "can_restore": False})
            else:
                env.journal.set_problem(f"damaged_in_backup:{h}", "damaged_in_backup",
                                        f"The backup's copy of {name} is damaged and this computer has no good copy.",
                                        "Keep the damaged copy (it is in the backup's quarantine folder) and check "
                                        "older backups.", "file")
        for cand in plan.cands.get(h, []):
            if not cand.recorded:
                continue
            try:
                got = hash_local(env.fs, cand.path)
            except OSError:
                continue
            if got is None:
                continue
            key = (cand.root_id, cand.rel)
            if got[0] == h:
                cleared(env, key)
            else:
                suspect(env, plan, key, cand.path, got[0], h, h in tgt.checked)
    env.journal.put(f"spot:{tgt.target_id}", taken[-1] if taken else "")
    return len(taken)


# -- the run -------------------------------------------------------------------------------

def previous_manifest(env: Env, target_id: str) -> tuple[dict[str, Any] | None, dict[tuple[int, str], list[Any]]]:
    pub = (env.journal.get("published") or {}).get(target_id)
    if not pub:
        return None, {}
    path = env.journal.folder / "manifests" / f"{pub['snapshot_id']}.json.gz"
    try:
        raw = path.read_bytes()
    except OSError:
        return pub, {}
    if hashlib.sha256(raw).hexdigest() != pub.get("manifest_sha256"):
        return pub, {}
    data = _layout.read_manifest(raw)
    return pub, {(int(r), rel): [sha, size, flag] for r, rel, sha, size, flag in data["files"]}


def run(env: Env) -> dict[str, Any]:
    """One backup run; never raises for the folder's or the files' troubles (they become the outcome)."""
    return guarded(env, "backup", _run)


def guarded(env: Env, kind: str, body: Callable[[Env, dict[str, Any]], str]) -> dict[str, Any]:
    """Run a backup or a whole-backup check, turning every trouble into its outcome and a problem."""
    result: dict[str, Any] = {"outcome": "failed", "snapshot_id": None, "files_copied": 0, "bytes_copied": 0,
                              "files_checked": 0, "problems": 0, "changed": 0, "failed": []}
    run_id = env.journal.run_started(kind)
    try:
        try:
            result["outcome"] = body(env, result)
        except OSError as exc:
            # Any other failed read or write not caught where it happened (most often the folder going
            # away mid-run): the run stops; nothing visible was changed after it.
            raise target_error(exc, "reading or writing the backup folder") from exc
    except Stop:
        result["outcome"] = "stopped"
    except Refused as r:
        env.journal.put("refusal", r.as_dict())
        result["outcome"] = "refused"
        result["refusal"] = r.as_dict()
    except LockBusy as b:
        env.journal.set_problem("folder:busy", "write_failed", b.words, "Nothing to do: the backup tries again "
                                "later.", "folder")
        result["outcome"] = "stopped"
    except LockLost:
        env.journal.set_problem("folder:busy", "write_failed", "Another computer took over the backup folder while "
                                "this backup was paused, so this one stopped without changing anything.",
                                "Nothing to do: the backup tries again later.", "folder")
        result["outcome"] = "stopped"
    except TargetError as e:
        if e.kind == "gone":
            result["outcome"] = "unreachable"
        else:
            pkind = {"full": "folder_full", "read_only": "folder_read_only", "unsafe": "folder_unsafe"}.get(
                e.kind, "write_failed")
            words = e.words
            if pkind == "folder_read_only" and windows_read_only(Path(str(env.settings.get("folder") or "."))):
                words = WINDOWS_READ_ONLY                  # not a permissions matter: Windows is hibernated
            what = {"folder_full": "Free space on the server or disk, or choose a larger folder. Everything "
                                   "already checked is kept.",
                    "folder_read_only": "Check that this computer may write to the share (its permissions), "
                                        "or choose another folder.",
                    "folder_unsafe": "Use another share or disk, or mount the share with other options (for "
                                     "example SMB without caching). Nothing checked was lost."}.get(
                pkind, "Nothing to do: the backup tries again later. Everything already checked is kept.")
            if words == WINDOWS_READ_ONLY:
                what = WINDOWS_READ_ONLY_FIX
            env.journal.set_problem(f"folder:{pkind}", pkind, words, what, "folder")
            result["outcome"] = "stopped"
            result["error"] = words
    except _snapshot.SnapshotFailed as e:
        env.journal.set_problem("folder:test_restore", "test_restore_failed", f"The test restore failed: {e}.",
                                "The latest checked backup stays as it was. Back up again; if it fails again, "
                                "check the backup folder's disk.", "folder")
        result["outcome"] = "failed"
        result["error"] = str(e)
    finally:
        result["problems"] = len(env.journal.problems())
        env.journal.run_finished(run_id, result["outcome"], result["snapshot_id"], result)
        if kind == "backup":
            status = {"checked": "succeeded", "nothing_new": "succeeded"}.get(result["outcome"], result["outcome"])
            env.db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET last_backup_timestamp = ?, "
                                              "last_backup_status = ? WHERE id = 1", (utc_now(), status)))
    return result


def _run(env: Env, result: dict[str, Any]) -> str:
    folder = env.settings.get("folder")
    if not folder:
        return "unreachable"
    automount.ensure(str(folder))      # a labelled drive not open yet is opened first (CC-102)
    chosen = Path(folder)
    try:
        if not stat_mod.S_ISDIR(env.fs.stat(chosen).st_mode):
            return "unreachable"
    except OSError:
        return "unreachable"
    library_id = _identity.ensure_id(env.db)
    me = _identity.identity(env.db)
    tgt = Target(env.fs, Target.find_root(env.fs, chosen), env.journal)
    tgt.limit = RateLimit(BACKGROUND_RATE if env.settings.get("speed") == "background" else None)
    tgt.open(library_id, me.name, env.machine_id, create=True)
    if env.journal.get("target_id") != tgt.target_id:
        env.journal.put("target_id", tgt.target_id)
    lock = Lock(env.fs, tgt.root, env.journal, env.machine_id, library_id, **env.lock_timing)
    lock.acquire()
    try:
        env.journal.clear_problem("folder:busy")
        point("locked")
        speed = tgt.probe()
        if speed:
            env.journal.put("probe_speed", speed)
        tgt.check_cache()
        tgt.refresh_script()
        env.journal.put("warnings", tgt.warnings)
        env.journal.put("write_back_cache", tgt.write_back)
        line = (env.journal.get("lines") or {}).get(tgt.target_id, _layout.MAIN_LINE)
        settle_unpublished(env, tgt)
        me = _identity.identity(env.db)
        # Judged by the newest snapshot-named folder, sealed or not: a damaged seal must not let an older
        # database add to (and move the pointer of) a line that went further.
        sealed = {s.snapshot_id: s for s in _layout.list_snapshots(env.fs, tgt.root, line)}
        named = [(p[1], n) for n in _layout.snapshot_names(env.fs, tgt.root, line) if (p := _layout.parse_id(n))]
        if named:
            gen_top, id_top = max(named)
            ref = sealed.get(id_top)
            tail = ref.checked.get("lineage_tail") if ref is not None else None
            verdict = _identity.judge(me, id_top, gen_top, tail if isinstance(tail, list) else None,
                                      set(env.journal.get("unpublished") or {}))
            if verdict:
                made = ref.checked.get("made") if ref is not None else _layout.made_from_id(id_top)
                raise _refusal(verdict, str(made or ""))
        env.journal.put("refusal", None)
        point("identity_checked")
        _prune.clear_leftovers(env.fs, tgt.root, line)
        tgt.listing()
        excluded = _scan.excluded_paths(Path(env.db.path), env.journal.folder)
        live = sqlite3.connect(env.db.path, isolation_level=None, timeout=60)
        try:
            s = _scan.scan(env.fs, live, env.machine_id, excluded)
            fp = _snapshot.fingerprint(live)
        finally:
            live.close()
        pub, prev = previous_manifest(env, tgt.target_id)
        plan = build_plan(env, s, s.records, prev)
        digest = plan.digest()
        point("scanned")
        newest = sorted(sealed.values(), key=lambda r: (r.generation, r.snapshot_id), reverse=True)
        whole = bool(newest) and _parts_whole(env, newest[0], plan)
        unchanged = (pub is not None and whole and newest[0].snapshot_id == pub["snapshot_id"]
                     and pub.get("fingerprint") == fp and pub.get("plan_digest") == digest)
        if unchanged:
            make_present(env, tgt, plan)
            outcome = "nothing_new"
            result["snapshot_id"] = pub["snapshot_id"]
        else:
            try:
                result["snapshot_id"] = _new_snapshot(env, tgt, lock, s, prev, line, me, library_id, plan, digest)
            except Exception:                              # a crash (kill, power cut) is settled by the next run
                try:
                    settle_unpublished(env, tgt, failing=True)   # one never renamed into place leaves the lineage
                except (OSError, TargetError):
                    pass                                   # the folder went away: the next run settles it
                raise
            outcome = "checked"
        final_plan = plan
        result["files_checked"] = spot_check(env, tgt, final_plan)
        reported = {str(p["key"]) for p in env.journal.problems()}       # before this run's
        for ln, sid in _prune.unsealed(env, tgt):
            if _prune.reseal(env, tgt, lock, ln, sid, library_id):
                result.setdefault("resealed", []).append(sid)
                print(f"backup: {sid} had a damaged CHECKED.json only; sealed again from its snapshot.json "
                      "(its database and file list match it)", file=sys.stderr, flush=True)
                final_plan.problems.append(
                    {"key": f"snapshot:{ln}:{sid}:resealed", "kind": "damaged_in_backup",
                     "words": f"The check record (CHECKED.json) of an older backup ({sid}) was damaged. Its database "
                              "and file list were whole, so its check record was written again; the backup is kept "
                              "as before.",
                     "what_to_do": "Nothing to do. If this happens again, check the server's disk.",
                     "root_id": None, "rel": None, "can_restore": False})
            else:
                final_plan.problems.append(_prune.seal_problem(ln, sid))
        _record_problems(env, final_plan)
        env.journal.clear_problems("folder")
        _prune.prune(env, tgt, lock, line, reported)
        point("pruned")
        _prune.collect(env, tgt, lock)
        point("collected")
        result.update(files_copied=tgt.copied_files, bytes_copied=tgt.copied_bytes, changed=tgt.copied_files,
                      repaired=tgt.repaired, seeded=tgt.seeded, verified=tgt.verified,
                      problems=len(env.journal.problems()))
        return outcome
    finally:
        lock.release()


def _pending(env: Env) -> dict[str, dict[str, Any]]:
    """journal "unpublished": snapshot ID -> {"target", "renamed" (the rename into place was tried)}; an older
    journal's plain target ID is read as never renamed."""
    out: dict[str, dict[str, Any]] = {}
    for sid, v in (env.journal.get("unpublished") or {}).items():
        out[sid] = dict(v) if isinstance(v, dict) else {"target": v, "renamed": False}
    return out


def settle_unpublished(env: Env, tgt: Target, *, failing: bool = False) -> None:
    """Snapshot IDs given by runs that did not finish (journal "unpublished", by backup folder). One this
    folder holds was published after all: it stays in the lineage and leaves the journal. One whose rename
    into place was never tried cannot be anywhere: it is dropped from the lineage at once, so failed runs
    never fill it. One whose rename was tried may be there and not yet shown (a share whose listing lags
    behind a rename, however many runs stop before it shows): it is never dropped. It stays in the lineage
    (so a newest snapshot of that ID is this database's own) and in the journal (one small row per such
    attempt), and the lineage verdict passes over it when it judges an older database."""
    pending = _pending(env)
    mine = {sid for sid, v in pending.items() if v.get("target") == tgt.target_id}
    if not mine:
        return
    try:
        held = {n for ln in _layout.list_lines(env.fs, tgt.root) for n in _layout.snapshot_names(env.fs, tgt.root, ln)}
    except OSError as exc:
        raise target_error(exc, "listing snapshots") from exc
    drop = set()
    for sid in mine:
        if sid in held:
            pending.pop(sid)
        elif not pending[sid].get("renamed"):
            drop.add(sid)
    _identity.drop(env.db, drop)
    for sid in drop:
        pending.pop(sid, None)
    env.journal.put("unpublished", pending)


PARTS_READ_EVERY = timedelta(days=1)


def _parts_whole(env: Env, ref: _layout.SnapshotRef, plan: Plan) -> bool:
    """Make sure the newest snapshot's parts are whole, every run, at a cost that does not grow with the
    library: the small parts (the files list, snapshot.json) are read back and compared with CHECKED.json
    every run; the database copy (the big part: hundreds of MB over a network for a large library) has its
    size compared every run (a missing or cut-short copy shows at once), and is read back whole once a day
    (PARTS_READ_EVERY, by this computer's clock; again at once when the clock went back). A flipped byte
    inside it is therefore found within a day, and by every whole-backup check. A part that differs is
    reported, and the run makes a new snapshot instead of trusting it."""
    bad = []
    now = env.now()
    seen = env.journal.get("parts_read") or {}
    last = seen.get("at") if seen.get("snapshot_id") == ref.snapshot_id else None
    try:
        last_t = datetime.strptime(str(last), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) if last else None
    except ValueError:
        last_t = None
    read_db = last_t is None or now < last_t or now - last_t >= PARTS_READ_EVERY
    db_size = ((_layout.read_sealed(env.fs, ref.folder / "snapshot.json") or {}).get("database") or {}).get("size")
    if not isinstance(db_size, int):
        read_db = True                                     # its size unknown: read it whole
    for part, want in sorted((ref.checked.get("sha256") or {}).items()):
        if part == "library.db" and not read_db:
            try:
                size = env.fs.stat(ref.folder / part).st_size
            except OSError:
                size = None
            if size != db_size:
                bad.append(part)
            continue
        try:
            got, _ = env.fs.hash_file(ref.folder / part, fresh=True)
        except OSError:
            got = None
        if got != want:
            bad.append(part)
    if bad:
        env.journal.put("parts_read", None)
        plan.problems.append({"key": f"snapshot:{ref.line}:{ref.snapshot_id}:parts", "kind": "damaged_in_backup",
                              "words": f"Part of the newest backup ({ref.snapshot_id}) was damaged or missing "
                                       f"({', '.join(bad)}). A new backup was made in its place.",
                              "what_to_do": "Nothing to do; if it happens again, check the server's disk.",
                              "root_id": None, "rel": None, "can_restore": False})
        return False
    if read_db:
        env.journal.put("parts_read", {"snapshot_id": ref.snapshot_id, "at": now.strftime("%Y-%m-%dT%H:%M:%SZ")})
    return True


def _local_time(made: str) -> str:
    """A snapshot's UTC time in this computer's local time, as the status shows times."""
    try:
        when = datetime.strptime(made, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone()
    except ValueError:
        return made or "at an unknown time"
    return when.strftime("%Y-%m-%d %H:%M")


def _refusal(verdict: str, made_utc: str) -> Refused:
    made = _local_time(made_utc)
    if verdict == "older_database":
        return Refused("older_database",
                       f"This library's database is older than its newest backup (made {made}), which holds "
                       "changes this database does not have. It may have been "
                       "restored from an old copy. Backing it up would hide the newer backup, so nothing was written.",
                       "If this is the database you want to keep, start a separate line of backups: the newer "
                       "backup stays as it is. Otherwise open the newer database.", True)
    return Refused("different_database",
                   f"This database is a different copy of the library than the one backed up here (newest backup "
                   f"made {made}). Two copies were changed separately, so nothing was written.",
                   "Start a separate line of backups for this copy (nothing in the backup is changed), or open the "
                   "copy that made the backup.", True)


def _record_problems(env: Env, plan: Plan) -> None:
    keep = set()
    for p in plan.problems:
        env.journal.set_problem(p["key"], p["kind"], p["words"], p["what_to_do"], "run", root_id=p.get("root_id"),
                                rel=p.get("rel"), can_restore=bool(p.get("can_restore")))
        keep.add(p["key"])
    env.journal.clear_problems("run", keep)


def _new_snapshot(env: Env, tgt: Target, lock: Lock, s: _scan.Scan, prev: dict[tuple[int, str], list[Any]],
                  line: str, me: _identity.Identity, library_id: str, plan_live: Plan, live_digest: str) -> str:
    made = env.now()
    name = snapshot_name(made)

    def noted(generation: int) -> str:
        sid = name(generation)                     # noted before the lineage holds it, so a crash cannot hide it
        env.journal.put("unpublished", {**_pending(env), sid: {"target": tgt.target_id, "renamed": False}})
        return sid
    gen, sid = _identity.bump(env.db, noted)
    lineage_tail = _identity.identity(env.db).lineage[-_identity.LINEAGE_TAIL:]
    point("db_bumped")
    local = env.work / f"{sid}.db"
    _snapshot.take(Path(env.db.path), local)
    point("db_snapshot_local")
    facts = _snapshot.facts(local)
    if not facts["integrity"]:
        local.unlink(missing_ok=True)
        raise _snapshot.SnapshotFailed("the library's database failed its integrity check ("
                                       + "; ".join(facts["integrity_result"]) + ")")
    snap = sqlite3.connect(local, isolation_level=None)
    try:
        records = _scan.read_records(snap, s.roots)
        fp = _snapshot.fingerprint(snap)
    finally:
        snap.close()
    plan = build_plan(env, s, records, prev) if records != s.records else plan_live
    make_present(env, tgt, plan)
    plan_live.problems[:] = plan.problems
    db_sha, db_size = env.fs.hash_file(local, fresh=False)
    files = sorted([[k[0], k[1], v[0], v[1], v[2]] for k, v in plan.entries.items()], key=lambda r: (r[0], r[1]))
    manifest = {"format": _layout.FORMAT, "snapshot_id": sid, "library_id": library_id, "generation": gen,
                "roots": {str(r.root_id): {"kind": r.kind, "name": r.name, "status": r.status}
                          for r in s.roots.values()},
                "files": files,
                "not_stored": sorted([[k[0], k[1], v] for k, v in plan.not_stored.items()])}
    man = _layout.manifest_bytes(manifest)
    incoming = _layout.snapshots_dir(tgt.root, line) / f".incoming-{sid}"
    try:
        env.fs.mkdirs(incoming)
    except OSError as exc:
        raise target_error(exc, "making the snapshot folder") from exc
    tgt.room_for(db_size + len(man))
    got = put_file(env.fs, local, incoming / "library.db", db_sha)
    if got.outcome != "ok":
        raise _snapshot.SnapshotFailed(f"the database snapshot could not be copied ({got.words})")
    point("snapshot_db_written")
    man_sha = put_bytes(env.fs, incoming / "files.json.gz", man)
    point("snapshot_manifest_written")
    meta = {"format": _layout.FORMAT, "snapshot_id": sid, "line": line, "library_id": library_id,
            "library_name": me.name, "generation": gen, "made": made.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "machine_id": env.machine_id, "host": socket.gethostname(),
            "database": {"sha256": db_sha, "size": db_size, "integrity": True, "counts": facts["counts"],
                         "photos": facts["photos"], "albums": facts["albums"], "dates_digest": facts["dates_digest"]},
            "files": {"sha256": man_sha, "size": len(man), "count": len(files), "bytes": sum(f[3] for f in files),
                      "not_stored": len(plan.not_stored)}}
    meta_raw = _layout.sealed(meta)
    meta_sha = put_bytes(env.fs, incoming / "snapshot.json", meta_raw)
    point("snapshot_meta_written")
    tgt.listing()                                  # every file it names is still there, with its size
    lost = sorted({f[2] for f in files if tgt.present.get(f[2]) != f[3] or f[2] not in tgt.checked})
    if lost:
        raise Unsafe(f"{len(lost)} files checked in the backup folder during this backup were gone or changed "
                     "before it finished: the folder does not keep files safely.")
    tr = _snapshot.test_restore(env.fs, incoming / "library.db", db_sha, facts, env.work)
    point("test_restored")
    checked = {"format": _layout.FORMAT, "snapshot_id": sid, "line": line, "generation": gen,
               "made": meta["made"], "checked_at": utc_now(), "objects": len({f[2] for f in files}),
               "files": len(files), "bytes": meta["files"]["bytes"], "not_stored": len(plan.not_stored),
               "sha256": {"library.db": db_sha, "files.json.gz": man_sha, "snapshot.json": meta_sha},
               "test_restore": tr, "lineage_tail": lineage_tail}
    checked_raw = _layout.sealed(checked)
    put_bytes(env.fs, incoming / "CHECKED.json", checked_raw)
    point("snapshot_sealed")
    lock.held()
    final = _layout.snapshots_dir(tgt.root, line) / sid
    pending = _pending(env)
    pending.setdefault(sid, {"target": tgt.target_id})["renamed"] = True   # from here it may be there
    env.journal.put("unpublished", pending)
    try:
        env.fs.rename(incoming, final)
        env.fs.fsync_dir(final.parent)
    except OSError as exc:
        raise target_error(exc, "publishing the snapshot") from exc
    if _layout.read_checked(env.fs, final) is None or env.fs.exists(incoming):
        raise Unsafe("The finished snapshot's folder did not move as it should: this folder does not keep renames "
                     "safely.")
    pending = _pending(env)
    pending.pop(sid, None)
    env.journal.put("unpublished", pending)
    env.journal.put("parts_read", {"snapshot_id": sid, "at": meta["made"]})     # just read back whole
    point("snapshot_published")
    lock.held()
    lineage = set(_identity.identity(env.db).lineage)
    for other in _layout.list_snapshots(env.fs, tgt.root, line):
        if other.generation >= gen and other.snapshot_id != sid and other.snapshot_id not in lineage:
            raise LockLost("a snapshot of another database appeared in this line")
    pointer = {"format": _layout.FORMAT, "line": line, "snapshot_id": sid, "generation": gen, "made": meta["made"],
               "checked_sha256": hashlib.sha256(checked_raw).hexdigest()}
    put_bytes(env.fs, _layout.line_dir(tgt.root, line) / "latest.json", _layout.sealed(pointer), replace=True,
              step="pointer_temp_written")
    point("pointer_moved")
    manifests = env.journal.folder / "manifests"
    manifests.mkdir(exist_ok=True)
    keep_file = manifests / f"{sid}.json.gz"
    keep_file.write_bytes(man)
    for old in manifests.glob("*.json.gz"):
        if old != keep_file:
            old.unlink(missing_ok=True)
    published = env.journal.get("published") or {}
    published[tgt.target_id] = {"snapshot_id": sid, "generation": gen, "made": meta["made"], "fingerprint": fp,
                                "plan_digest": live_digest,
                                "manifest_sha256": man_sha, "files": len(files), "bytes": meta["files"]["bytes"],
                                "line": line}
    env.journal.put("published", published)
    point("recorded")
    local.unlink(missing_ok=True)
    os.makedirs(env.work, exist_ok=True)
    for stale in env.work.glob("*.db"):
        stale.unlink(missing_ok=True)
    return sid


def plan_json(plan: Plan) -> str:
    return json.dumps({"entries": len(plan.entries), "not_stored": len(plan.not_stored)})
