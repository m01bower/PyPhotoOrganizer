"""Check the whole backup (the scrub; D-45, rule 8).

What: reads back every file in objects/ and compares its SHA-256; a damaged or missing file is set
aside and copied again from this computer when it still has the right bytes. Every snapshot's
database, file list and snapshot.json are compared with its CHECKED.json. This computer's recorded
files are read too: one that no longer matches its record is reported (never copied over the
backup's good copy). Resumable: the journal keeps how far it got; at background speed by default.
When nothing damaged is left, each line's newest snapshot gets FULLCHECK.json (kept by pruning).
Why: a backup is trusted only while it is checked; bit rot on the server or the laptop is found.
Outcome: run(env) for the backup_check job.
"""
from __future__ import annotations

import hashlib
import sqlite3
import stat as stat_mod
from pathlib import Path
from typing import Any

from core.backup import _identity, _layout, _run, _scan
from core.backup._lock import Lock
from core.backup._safe import RateLimit, TargetError, hash_local, put_bytes, target_error
from core.shared import automount
from core.backup._target import Candidate, Target
from core.db.connection import utc_now

SAVE_EVERY = 50


def run(env: _run.Env) -> dict[str, Any]:
    return _run.guarded(env, "check", _check)


def _check(env: _run.Env, result: dict[str, Any]) -> str:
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
    tgt.limit = RateLimit(_run.BACKGROUND_RATE if env.settings.get("speed") == "background" else None)
    tgt.open(library_id, me.name, env.machine_id, create=False)
    lock = Lock(env.fs, tgt.root, env.journal, env.machine_id, library_id, **env.lock_timing)
    lock.acquire()
    try:
        tgt.listing()
        live = sqlite3.connect(env.db.path, isolation_level=None, timeout=60)
        try:
            s = _scan.scan(env.fs, live, env.machine_id, _scan.excluded_paths(Path(env.db.path), env.journal.folder))
        finally:
            live.close()
        cands: dict[str, list[Candidate]] = {}
        cache = env.journal.local_hashes()
        for key, loc in s.files.items():
            rec = s.records.get(key)
            if rec:
                cands.setdefault(rec[0], []).append(Candidate(loc.path, key[0], key[1], True))
            elif cache.get(key) and (cache[key][0], cache[key][1], cache[key][2], cache[key][4]) == (
                    loc.size, loc.mtime_ns, loc.ino, loc.ctime_ns):
                cands.setdefault(cache[key][3], []).append(Candidate(loc.path, key[0], key[1], False))
        state = env.journal.get(f"scrub:{tgt.target_id}") or {"after": "", "damaged": 0, "started": utc_now()}
        hashes = sorted(h for h in tgt.present if h > state["after"])
        unrepaired = int(state.get("damaged", 0))
        for i, sha in enumerate(hashes):
            if env.should_stop():
                env.journal.put(f"scrub:{tgt.target_id}", state)
                raise _run.Stop()
            env.progress(i, len(hashes), f"Checking {i + 1:,} of {len(hashes):,} backup files")
            size = tgt.present.get(sha, 0)
            if not tgt.verify(sha):
                fixed = tgt.ensure(sha, size, cands.get(sha, []))
                if fixed.outcome == "ok":
                    env.journal.set_problem(f"repaired:{sha}", "damaged_in_backup", "A damaged backup file was found "
                                            "and copied again from this computer.", "Nothing to do.", "run")
                else:
                    unrepaired += 1
                    env.journal.set_problem(f"damaged_in_backup:{sha}", "damaged_in_backup",
                                            "A backup file is damaged and this computer has no good copy of it.",
                                            "It is kept in the backup's quarantine folder; older backups may hold "
                                            "it.", "file")
            state["after"] = sha
            if i % SAVE_EVERY == 0:
                env.journal.put(f"scrub:{tgt.target_id}", {**state, "damaged": unrepaired})
        result["files_checked"] = len(hashes)
        bad_snaps, needed, needed_names = _check_snapshots(env, tgt)
        unrepaired += bad_snaps
        # Every file any snapshot names must be there, not only the ones the newest needs.
        missing = sorted(set(needed) - set(tgt.present))
        for sha in missing:
            fixed = tgt.ensure(sha, needed[sha], cands.get(sha, []))
            if fixed.outcome == "ok":
                env.journal.set_problem(f"repaired:{sha}", "damaged_in_backup", "A file an older backup needs was "
                                        "missing from the backup folder and was copied again from this computer.",
                                        "Nothing to do.", "run")
            else:
                unrepaired += 1
                env.journal.set_problem(f"missing_in_backup:{sha}", "damaged_in_backup",
                                        f"A file older backups need is missing from the backup folder "
                                        f"({needed_names.get(sha, sha[:12])}), and this computer has no copy of it.",
                                        "Those older backups can still be restored without it; newer ones are "
                                        "not affected.", "check")
        result["missing"] = len(missing)
        for key, loc in s.files.items():                   # this computer's files against their records
            rec = s.records.get(key)
            if not rec:
                continue
            if env.should_stop():
                env.journal.put(f"scrub:{tgt.target_id}", {**state, "damaged": unrepaired})
                raise _run.Stop()
            try:
                got = hash_local(env.fs, loc.path)
            except OSError:
                continue
            if got is None:
                continue
            if got[0] == rec[0]:
                _run.cleared(env, key)
            else:                                           # a deliberate check: seen twice now
                _run.suspect(env, None, key, loc.path, got[0], rec[0], rec[0] in tgt.checked)
                _run.suspect(env, None, key, loc.path, got[0], rec[0], rec[0] in tgt.checked)
        if unrepaired == 0:
            lock.held()
            for line in _layout.list_lines(env.fs, tgt.root):
                snaps = _layout.list_snapshots(env.fs, tgt.root, line)
                if snaps and not snaps[0].full_check:
                    put_bytes(env.fs, snaps[0].folder / "FULLCHECK.json",
                              _layout.sealed({"snapshot_id": snaps[0].snapshot_id, "checked_at": utc_now()}))
            env.journal.put(f"full_check:{tgt.target_id}", utc_now())
            env.journal.clear_problems("check")
        env.journal.put(f"scrub:{tgt.target_id}", None)
        result.update(repaired=tgt.repaired, verified=tgt.verified, damaged=unrepaired, files_copied=tgt.copied_files,
                      changed=tgt.repaired)
        return "checked" if unrepaired == 0 else "problem"
    finally:
        lock.release()


def _check_snapshots(env: _run.Env, tgt: Target) -> tuple[int, dict[str, int], dict[str, str]]:
    """Read every snapshot's parts back. Returns how many are damaged, every file (sha -> size) the good
    ones name, and a name each of those files had (for the words of a problem)."""
    bad = 0
    needed: dict[str, int] = {}
    needed_names: dict[str, str] = {}
    for line in _layout.list_lines(env.fs, tgt.root):
        sealed_ids = {s.snapshot_id for s in _layout.list_snapshots(env.fs, tgt.root, line)}
        for name in _layout.snapshot_names(env.fs, tgt.root, line):
            folder = _layout.snapshots_dir(tgt.root, line) / name
            checked = _layout.read_checked(env.fs, folder) if name in sealed_ids else None
            ok = checked is not None
            if ok:
                assert checked is not None
                for part, want in (checked.get("sha256") or {}).items():
                    try:
                        got, _ = env.fs.hash_file(folder / part, fresh=True)
                    except FileNotFoundError:
                        got = ""
                    except OSError as exc:
                        raise target_error(exc, "reading a snapshot back") from exc
                    if got != want:
                        ok = False
                if ok:
                    try:
                        rows = _layout.read_manifest(env.fs.read_bytes(folder / "files.json.gz"))["files"]
                    except (OSError, ValueError, KeyError):
                        rows, ok = [], False
                    for row in rows:
                        needed[row[2]] = int(row[3])
                        needed_names.setdefault(row[2], str(row[1]).rsplit("/", 1)[-1])
            if not ok:
                bad += 1
                env.journal.set_problem(f"snapshot:{name}", "damaged_in_backup",
                                        f"The backup snapshot of {name[:4]}-{name[4:6]}-{name[6:8]} is damaged; "
                                        "other snapshots are not affected.",
                                        "Nothing to do if newer snapshots are good; it is kept for you to look at.",
                                        "check")
    return bad, needed, needed_names


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


__all__ = ["run", "TargetError"]
