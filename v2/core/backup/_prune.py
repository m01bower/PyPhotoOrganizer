"""Keeping history, and removing what no snapshot needs (D-45, rules 2, 3 and 4).

What: prune() keeps, in every line, every snapshot of the last keep_all_days, the newest of each
day for keep_daily_days, the newest of each month for keep_monthly_months, the newest checked
snapshot and the newest that passed a whole-backup check, and removes the others (renamed to
.pruning-<id> first, so a reader never sees a part of one). collect() removes a file's bytes only
when no remaining snapshot of any line names it, it has been unneeded for deleted_grace_days by this
computer's clock, and at least two newer snapshots were made since: a photo deleted on the laptop
stays while it is in the delete vault (the vault's files are backed up) and the grace period after
the vault is emptied. Every removal happens with the lock re-checked, after the newer snapshot was
checked, and stops at the first file list that cannot be read and checked.
Why: never destroy the only good copy; a pruned snapshot's files that other snapshots need stay.
Outcome: prune(), collect(), clear_leftovers().
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.backup import _layout
from core.backup._fs import FS
from core.backup._safe import target_error

if TYPE_CHECKING:
    from core.backup._lock import Lock
    from core.backup._run import Env
    from core.backup._target import Target


def clear_leftovers(fs: FS, root: Path, line: str) -> None:
    """Remove snapshots a crashed run left half-written or half-removed (never read; we hold the lock)."""
    folder = _layout.snapshots_dir(root, line)
    try:
        entries = fs.scandir(folder)
    except (FileNotFoundError, NotADirectoryError):
        return
    except OSError as exc:
        raise target_error(exc, "listing snapshots") from exc
    for e in entries:
        if e.name.startswith((".incoming-", ".pruning-")):
            try:
                fs.rmtree(Path(e.path))
            except OSError:
                pass
        elif e.name.startswith(".") and e.name.endswith(".part"):
            try:
                fs.unlink(Path(e.path))
            except OSError:
                pass


def _made(ref: _layout.SnapshotRef) -> datetime | None:
    try:
        return datetime.strptime(str(ref.checked.get("made")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def keep_set(snaps: list[_layout.SnapshotRef], settings: dict[str, Any], now: datetime,
             pointer_id: str | None) -> set[str]:
    """The snapshots to keep (snaps newest first)."""
    if not snaps:
        return set()
    keep = {snaps[0].snapshot_id}
    full = next((s for s in snaps if s.full_check), None)
    if full:
        keep.add(full.snapshot_id)
    if pointer_id:
        keep.add(pointer_id)
    days, months = set(), set()
    for s in snaps:                                        # newest first: the first of each bucket is kept
        made = _made(s)
        if made is None or made > now:
            keep.add(s.snapshot_id)                        # a clock that was wrong: keep, never guess
            continue
        age = now - made
        if age <= timedelta(days=int(settings["keep_all_days"])):
            keep.add(s.snapshot_id)
        day, month = made.strftime("%Y-%m-%d"), made.strftime("%Y-%m")
        if age <= timedelta(days=int(settings["keep_daily_days"])) and day not in days:
            days.add(day)
            keep.add(s.snapshot_id)
        if age <= timedelta(days=31 * int(settings["keep_monthly_months"])) and month not in months:
            months.add(month)
            keep.add(s.snapshot_id)
    return keep


def prune(env: "Env", tgt: "Target", lock: "Lock", line: str) -> list[str]:
    """Thin out this computer's own line only; other lines (another copy's) are left as they are."""
    removed = []
    for line in [line]:
        snaps = _layout.list_snapshots(env.fs, tgt.root, line)
        pointer = _layout.read_pointer(env.fs, tgt.root, line)
        keep = keep_set(snaps, env.settings, env.now(), (pointer or {}).get("snapshot_id"))
        for s in snaps[1:]:                                  # never the newest
            if s.snapshot_id in keep:
                continue
            lock.held()
            aside = s.folder.with_name(f".pruning-{s.snapshot_id}")
            try:
                env.fs.rename(s.folder, aside)
                env.fs.rmtree(aside)
            except OSError as exc:
                raise target_error(exc, "removing an old snapshot") from exc
            removed.append(s.snapshot_id)
    return removed


def _manifest_hashes(env: "Env", s: _layout.SnapshotRef) -> set[str] | None:
    want = (s.checked.get("sha256") or {}).get("files.json.gz")
    cache = env.journal.folder / "manifests" / f"{s.snapshot_id}.json.gz"
    raw = None
    if cache.exists() and hashlib.sha256(cache.read_bytes()).hexdigest() == want:
        raw = cache.read_bytes()
    else:
        try:
            raw = env.fs.read_bytes(s.folder / "files.json.gz")
        except OSError:
            return None
        if hashlib.sha256(raw).hexdigest() != want:
            return None
    return {row[2] for row in _layout.read_manifest(raw)["files"]}


def collect(env: "Env", tgt: "Target", lock: "Lock") -> int:
    """Remove the bytes no snapshot needs any more, after the grace period. Returns how many."""
    referenced: set[str] = set()
    newest_gen = 0
    for line in _layout.list_lines(env.fs, tgt.root):
        snaps = _layout.list_snapshots(env.fs, tgt.root, line)
        if len(snaps) != len(_layout.snapshot_names(env.fs, tgt.root, line)):
            return 0                                         # a snapshot folder whose seal cannot be read: keep all
        for s in snaps:
            names = _manifest_hashes(env, s)
            if names is None:
                return 0                                     # cannot be sure what is needed: remove nothing
            referenced |= names
            newest_gen = max(newest_gen, s.generation)
    tgt.listing()
    unneeded = set(tgt.present) - referenced
    now = env.now()
    grace = timedelta(days=int(env.settings["deleted_grace_days"]))
    rows = {r[0]: (r[1], r[2]) for r in env.journal.q("SELECT sha256, since, snapshots FROM unreferenced "
                                                       "WHERE target = ?", (tgt.target_id,))}
    removed = 0
    with env.journal.tx() as c:
        for sha in set(rows) - unneeded:
            c.execute("DELETE FROM unreferenced WHERE target = ? AND sha256 = ?", (tgt.target_id, sha))
        for sha in unneeded - set(rows):
            c.execute("INSERT INTO unreferenced (target, sha256, since, snapshots) VALUES (?, ?, ?, ?)",
                      (tgt.target_id, sha, now.strftime("%Y-%m-%dT%H:%M:%SZ"), newest_gen))
    for sha in sorted(unneeded & set(rows)):
        since_text, since_gen = rows[sha]
        since = datetime.strptime(since_text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if now - since < grace or newest_gen - int(since_gen) < 2:
            continue
        lock.held()
        try:
            env.fs.unlink(_layout.object_path(tgt.root, sha))
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise target_error(exc, "removing a file no backup needs") from exc
        env.journal.object_gone(tgt.target_id, sha)
        with env.journal.tx() as c:
            c.execute("DELETE FROM unreferenced WHERE target = ? AND sha256 = ?", (tgt.target_id, sha))
        tgt.present.pop(sha, None)
        tgt.checked.pop(sha, None)
        removed += 1
    return removed
