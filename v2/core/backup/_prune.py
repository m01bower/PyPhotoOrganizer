"""Keeping history, and removing what no snapshot needs (D-45, rules 2, 3 and 4).

What: prune() keeps, in this computer's line, the newest ten snapshots, every snapshot of the last
keep_all_days, the newest of each day for keep_daily_days, the newest of each month for
keep_monthly_months, the newest that passed a whole-backup check and the pointer's, and removes at
most ten others per run, oldest first (renamed to .pruning-<id> first, so a reader never sees a part
of one). Ages count back from the newest snapshot's own time; when this computer's clock is far from
it, or the newest two are more than 400 days apart (a clock that leapt), nothing is pruned.
collect() removes a file's bytes only when no remaining snapshot of any line names it, it has been
unneeded for deleted_grace_days by this computer's clock (restarted when the clock goes back or
leaps), on backups of enough different days, and two newer snapshots were made since: a photo deleted on the laptop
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


KEEP_NEWEST = 10                 # the newest snapshots of a line are always kept, whatever the clocks say
MAX_PRUNE_PER_RUN = 10           # a run removes at most this many snapshots (a wrong setting or clock is slow)
MAX_GAP = timedelta(days=400)    # a newest snapshot this far after the one before it: a clock that jumped
CLOCK_SLACK = timedelta(days=2)  # "now" this far from the newest snapshot's time: the clock is not trusted


def _reference(snaps: list[_layout.SnapshotRef], now: datetime) -> datetime | None:
    """The time history is aged from: the newest snapshot's own time. None (prune nothing) when the
    clocks do not agree: this computer's clock far from it, or a jump between the newest two."""
    times = [t for t in (_made(s) for s in snaps[:2]) if t is not None]
    if not times:
        return None
    ref = times[0]
    if abs(now - ref) > CLOCK_SLACK:
        return None
    if len(times) == 2 and ref - times[1] > MAX_GAP:
        return None
    return ref


def keep_set(snaps: list[_layout.SnapshotRef], settings: dict[str, Any], now: datetime,
             pointer_id: str | None) -> set[str]:
    """The snapshots to keep (snaps newest first). Ages count back from the newest snapshot's time,
    never from the clock alone; when the clocks look wrong, everything is kept."""
    if not snaps:
        return set()
    keep = {s.snapshot_id for s in snaps[:KEEP_NEWEST]}
    full = next((s for s in snaps if s.full_check), None)
    if full:
        keep.add(full.snapshot_id)
    if pointer_id:
        keep.add(pointer_id)
    ref = _reference(snaps, now)
    if ref is None:
        return {s.snapshot_id for s in snaps}
    days, months = set(), set()
    for s in snaps:                                        # newest first: the first of each bucket is kept
        made = _made(s)
        if made is None or made > ref:
            keep.add(s.snapshot_id)                        # a clock that was wrong: keep, never guess
            continue
        age = ref - made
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
    """Thin out this computer's own line only; other lines (another copy's) are left as they are.
    The oldest go first, at most MAX_PRUNE_PER_RUN in one run."""
    removed: list[str] = []
    snaps = _layout.list_snapshots(env.fs, tgt.root, line)
    pointer = _layout.read_pointer(env.fs, tgt.root, line)
    keep = keep_set(snaps, env.settings, env.now(), (pointer or {}).get("snapshot_id"))
    for s in reversed(snaps[1:]):                            # never the newest; oldest first
        if s.snapshot_id in keep:
            continue
        if len(removed) >= MAX_PRUNE_PER_RUN:
            break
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


def grace_days_needed(grace_days: int) -> int:
    """Different days with a backup run a file must stay unneeded on before its bytes are removed."""
    return max(2, min(grace_days, 30) // 3)


def _parse(text: str) -> datetime | None:
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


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
    today = now.strftime("%Y-%m-%d")
    grace = timedelta(days=int(env.settings["deleted_grace_days"]))
    need_days = grace_days_needed(int(env.settings["deleted_grace_days"]))
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = {r[0]: (r[1], r[2], r[3], r[4]) for r in env.journal.q(
        "SELECT sha256, since, snapshots, last_day, days FROM unreferenced WHERE target = ?", (tgt.target_id,))}
    with env.journal.tx() as c:
        for sha in set(rows) - unneeded:
            c.execute("DELETE FROM unreferenced WHERE target = ? AND sha256 = ?", (tgt.target_id, sha))
        for sha in unneeded - set(rows):
            c.execute("INSERT INTO unreferenced (target, sha256, since, snapshots, last_day, days) "
                      "VALUES (?, ?, ?, ?, ?, 1)", (tgt.target_id, sha, stamp, newest_gen, today))
        for sha in unneeded & set(rows):
            since_text, since_gen, last_day, days = rows[sha]
            since = _parse(since_text)
            if since is None or since > now or now - since > grace + MAX_GAP:
                # The clock went back, or leapt ahead (or the record is unreadable): the time measured so far
                # means nothing, so the grace period starts again, from now.
                c.execute("UPDATE unreferenced SET since = ?, snapshots = ?, last_day = ?, days = 1 WHERE target = ? "
                          "AND sha256 = ?", (stamp, newest_gen, today, tgt.target_id, sha))
                rows[sha] = (stamp, newest_gen, today, 1)
            elif last_day != today and today > last_day:
                c.execute("UPDATE unreferenced SET last_day = ?, days = days + 1 WHERE target = ? AND sha256 = ?",
                          (today, tgt.target_id, sha))
                rows[sha] = (since_text, since_gen, today, int(days) + 1)
    removed = 0
    for sha in sorted(unneeded & set(rows)):
        since_text, since_gen, _last, days = rows[sha]
        since = _parse(since_text)
        # All of: the grace period by this computer's clock (restarted above when the clock leapt or went
        # back), backups on enough different days since, and two newer snapshots.
        if since is None or now - since < grace or int(days) < need_days or newest_gen - int(since_gen) < 2:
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
