"""Keeping history, and removing what no snapshot needs (D-45, rules 2, 3 and 4).

What: prune() keeps, in this computer's line, the newest ten snapshots, every snapshot of the last
keep_all_days, the newest of each day for keep_daily_days, the newest of each month for
keep_monthly_months, the newest that passed a whole-backup check and the pointer's, and removes at
most ten others per run, oldest first (renamed to .pruning-<id> first, so a reader never sees a part
of one). Ages count back from the snapshots' own times; a jump of more than a week counts as no more
than 45 days and no more than the backups since it have run, ages count from before such a jump until
the backups since it span a week, and one snapshot of each real backup day before a long jump stays
within keep_daily_days (a clock set a year ahead never thins the real history); when this computer's
clock is far from the newest snapshot, or the newest two are more than 400 days apart, nothing is pruned.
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
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.backup import _layout
from core.backup._fs import FS
from core.backup._identity import LINEAGE_TAIL
from core.backup._safe import put_bytes, target_error
from core.db.connection import utc_now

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
JUMP = timedelta(days=7)         # a snapshot this far after the one before it starts a new stretch of backups
SETTLED = timedelta(days=7)      # ages count from a new stretch only once its own backups span this long
LONGEST_STEP = timedelta(days=45)  # a longer gap between two snapshots ages the older ones by this much only


def _timelines(snaps: list[_layout.SnapshotRef], now: datetime
               ) -> tuple[dict[str, timedelta], dict[str, timedelta]] | None:
    """Two ages for each snapshot (snaps newest first), for keeping history; None (prune nothing) when this
    computer's clock is far from the newest snapshot's time, or the newest two are more than MAX_GAP apart.

    A clock set a year ahead looks, from the backup alone, like a year away. So:
    - ages: a gap of more than JUMP between two snapshots counts as no longer than LONGEST_STEP, and no
      longer than the stretch of backups since it has run (to the newest snapshot). Backups weeks apart age as
      they are; a wrong year ages the history only as fast as backups are really made after it;
    - after a jump of more than JUMP, until the stretch since it spans SETTLED, ages count from the newest
      snapshot before the jump: the run that made such a snapshot, and the rest of that week, prune nothing
      they would not have pruned before;
    - day_ages: the same, with gaps of more than LONGEST_STEP counted as nothing (the timeline of real backup
      days before such a jump), for keeping one snapshot a day (keep_set)."""
    made = [_made(s) for s in snaps]
    if not snaps or made[0] is None or abs(now - made[0]) > CLOCK_SLACK:
        return None
    if len(made) > 1 and made[1] is not None and made[0] - made[1] > MAX_GAP:
        return None
    newest = made[0]
    eff: list[datetime | None] = [newest]                  # each snapshot's time with jumps shortened
    day_eff: list[datetime | None] = [newest]
    last, last_eff, last_day = newest, newest, newest
    for t in made[1:]:
        if t is None or t > last:                          # unreadable, or the clock went back: keep it
            eff.append(None)
            day_eff.append(None)
            continue
        gap = last - t
        if gap > JUMP:
            gap = min(gap, LONGEST_STEP, newest - last)    # no longer than the stretch since has run
        last_eff -= gap
        last_day -= timedelta(0) if last - t > LONGEST_STEP else gap
        last = t
        eff.append(last_eff)
        day_eff.append(last_day)
    ref = eff[0]
    prev = newest
    for i in range(1, len(made)):
        t = made[i]
        if t is None or t > prev:
            continue
        if prev - t > JUMP:                                # the newest stretch began at the one before i
            if newest - prev < SETTLED:
                ref = eff[i]                               # not settled: age from the last one before the jump
            break
        prev = t
    ages: dict[str, timedelta] = {}
    day_ages: dict[str, timedelta] = {}
    for s, e, d in zip(snaps, eff, day_eff):
        if e is not None and ref is not None and e <= ref:
            ages[s.snapshot_id] = ref - e
        if d is not None:
            day_ages[s.snapshot_id] = newest - d
    return ages, day_ages


def keep_set(snaps: list[_layout.SnapshotRef], settings: dict[str, Any], now: datetime,
             pointer_id: str | None) -> set[str]:
    """The snapshots to keep (snaps newest first). Ages count back from the snapshots' own times (_timelines),
    never from the clock alone; when the clocks look wrong, everything is kept. Besides the keep rules on
    those ages, one snapshot of each real backup day stays while that day is within keep_daily_days on the
    timeline of real backup days (long jumps counted as nothing), at most keep_daily_days of them: a week of
    runs on a wrong year never thins the real daily history before it."""
    if not snaps:
        return set()
    keep = {s.snapshot_id for s in snaps[:KEEP_NEWEST]}
    full = next((s for s in snaps if s.full_check), None)
    if full:
        keep.add(full.snapshot_id)
    if pointer_id:
        keep.add(pointer_id)
    found = _timelines(snaps, now)
    if found is None:
        return {s.snapshot_id for s in snaps}
    ages, day_ages = found
    daily = timedelta(days=int(settings["keep_daily_days"]))
    days, months, real_days = set(), set(), set()
    for s in snaps:                                        # newest first: the first of each bucket is kept
        made = _made(s)
        if made is None or s.snapshot_id not in ages:
            keep.add(s.snapshot_id)                        # a clock that was wrong: keep, never guess
            continue
        age = ages[s.snapshot_id]
        if age <= timedelta(days=int(settings["keep_all_days"])):
            keep.add(s.snapshot_id)
        day, month = made.strftime("%Y-%m-%d"), made.strftime("%Y-%m")
        if age <= daily and day not in days:
            days.add(day)
            keep.add(s.snapshot_id)
        if (day_ages.get(s.snapshot_id, daily + daily) <= daily and day not in real_days
                and len(real_days) < int(settings["keep_daily_days"])):
            real_days.add(day)
            keep.add(s.snapshot_id)
        if age <= timedelta(days=31 * int(settings["keep_monthly_months"])) and month not in months:
            months.add(month)
            keep.add(s.snapshot_id)
    return keep


def unsealed(env: "Env", tgt: "Target") -> list[tuple[str, str]]:
    """(line, snapshot ID) of every snapshot-named folder whose CHECKED.json cannot be read and checked."""
    out = []
    for line in _layout.list_lines(env.fs, tgt.root):
        sealed = {s.snapshot_id for s in _layout.list_snapshots(env.fs, tgt.root, line)}
        out += [(line, n) for n in sorted(_layout.snapshot_names(env.fs, tgt.root, line)) if n not in sealed]
    return out


def seal_problem(line: str, sid: str) -> dict[str, Any]:
    """The problem a damaged snapshot (its seal and a part) is reported as, on every run while it is there."""
    return {"key": f"snapshot:{line}:{sid}:seal", "kind": "damaged_in_backup",
            "words": f"An older backup ({sid}) is damaged: its check record (CHECKED.json) and part of what it "
                     "holds no longer match, so it cannot be used for a restore. The files it lists are kept.",
            "what_to_do": "Choose another backup to restore from. Once it is older than the newest ten backups and "
                          "every file it lists is in another backup, it is removed. If this happens again, check "
                          "the server's disk.",
            "root_id": None, "rel": None, "can_restore": False}


def reseal(env: "Env", tgt: "Target", lock: "Lock", line: str, sid: str, library_id: str) -> bool:
    """Write a snapshot's CHECKED.json again when only it is damaged: its sealed snapshot.json gives the
    database's and the files list's checksums, and both parts read back equal to them. The new seal carries
    the lineage tail from the snapshot's own database. False (nothing written) when any part is damaged, or
    when its snapshot.json names another line or library than the folder and backup it sits in (a snapshot
    folder copied in by hand is never sealed as this backup's)."""
    folder = _layout.snapshots_dir(tgt.root, line) / sid
    meta = _layout.read_sealed(env.fs, folder / "snapshot.json")
    if (not meta or meta.get("snapshot_id") != sid or meta.get("line") != line
            or meta.get("library_id") != library_id):
        return False
    db, files = meta.get("database") or {}, meta.get("files") or {}
    try:
        meta_sha, _ = env.fs.hash_file(folder / "snapshot.json", fresh=True)
        db_sha, db_size = env.fs.hash_file(folder / "library.db", fresh=True)
        raw = env.fs.read_bytes(folder / "files.json.gz")
    except OSError:
        return False
    if db_sha != db.get("sha256") or db_size != db.get("size") or hashlib.sha256(raw).hexdigest() != files.get("sha256"):
        return False
    try:
        rows = _layout.read_manifest(raw)["files"]
    except Exception:                                      # noqa: BLE001 - a list that does not read
        return False
    tail = None
    try:
        conn = sqlite3.connect(f"{(folder / 'library.db').as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            lineage = json.loads(conn.execute("SELECT backup_lineage FROM DatabaseMetadata WHERE id = 1").fetchone()[0])
            tail = [x for x in lineage if isinstance(x, str)][-LINEAGE_TAIL:]
        finally:
            conn.close()
    except (sqlite3.Error, TypeError, ValueError):
        tail = None                                        # the generations decide for this one
    checked = {"format": _layout.FORMAT, "snapshot_id": sid, "line": line, "generation": meta.get("generation"),
               "made": meta.get("made"), "checked_at": utc_now(), "objects": len({r[2] for r in rows}),
               "files": len(rows), "bytes": files.get("bytes"), "not_stored": files.get("not_stored"),
               "sha256": {"library.db": db_sha, "files.json.gz": files.get("sha256"), "snapshot.json": meta_sha},
               "test_restore": {"resealed": utc_now()}, "lineage_tail": tail}
    lock.held()
    put_bytes(env.fs, folder / "CHECKED.json", _layout.sealed(checked), replace=True)
    return _layout.read_checked(env.fs, folder) is not None


def _remove(env: "Env", lock: "Lock", folder: Path) -> None:
    lock.held()
    aside = folder.with_name(f".pruning-{folder.name}")
    try:
        env.fs.rename(folder, aside)
        env.fs.rmtree(aside)
    except OSError as exc:
        raise target_error(exc, "removing an old snapshot") from exc


def prune(env: "Env", tgt: "Target", lock: "Lock", line: str, reported: set[str] | frozenset[str] = frozenset()
          ) -> list[str]:
    """Thin out this computer's own line only; other lines (another copy's) are left as they are.
    The oldest go first, at most MAX_PRUNE_PER_RUN in one run. A snapshot whose seal is damaged, reported in an
    earlier run (its problem key in reported) and older than the newest KEEP_NEWEST sealed ones, goes too: it
    cannot be trusted for a restore, and while it is there the files only it lists stay."""
    removed: list[str] = []
    snaps = _layout.list_snapshots(env.fs, tgt.root, line)
    pointer = _layout.read_pointer(env.fs, tgt.root, line)
    keep = keep_set(snaps, env.settings, env.now(), (pointer or {}).get("snapshot_id"))
    for s in reversed(snaps[1:]):                            # never the newest; oldest first
        if s.snapshot_id in keep:
            continue
        if len(removed) >= MAX_PRUNE_PER_RUN:
            break
        _remove(env, lock, s.folder)
        removed.append(s.snapshot_id)
    if len(snaps) > KEEP_NEWEST:
        floor = snaps[KEEP_NEWEST - 1].generation              # the tenth newest sealed snapshot
        sealed = {s.snapshot_id for s in snaps}
        others: set[str] | None = None
        for name in sorted(_layout.snapshot_names(env.fs, tgt.root, line)):
            parsed = _layout.parse_id(name)
            if (name in sealed or parsed is None or parsed[1] >= floor
                    or seal_problem(line, name)["key"] not in reported):
                continue
            if len(removed) >= MAX_PRUNE_PER_RUN:
                break
            folder = _layout.snapshots_dir(tgt.root, line) / name
            listed = _unsealed_hashes(env, folder)
            if listed:
                # Never the reason a file's last holder goes: every file it lists must be in another backup.
                if others is None:
                    others = _all_listed(env, tgt)
                if others is None or not listed <= others:
                    continue
            # (A list that cannot be read restores nothing: such a snapshot holds no file.)
            _remove(env, lock, folder)
            removed.append(name)
    return removed


def _all_listed(env: "Env", tgt: "Target") -> set[str] | None:
    """Every file the sealed snapshots of every line list; None when one of those lists cannot be read."""
    out: set[str] = set()
    for line in _layout.list_lines(env.fs, tgt.root):
        for s in _layout.list_snapshots(env.fs, tgt.root, line):
            names = _manifest_hashes(env, s)
            if names is None:
                return None
            out |= names
    return out


def _unsealed_hashes(env: "Env", folder: Path) -> set[str] | None:
    """The files a snapshot with a damaged seal lists, so they stay needed: its files.json.gz as its own
    snapshot.json (sealed apart) gives its checksum, or, that damaged too, as it still reads (gzip checks its
    own bytes); None when it cannot be read at all."""
    meta = _layout.read_sealed(env.fs, folder / "snapshot.json")
    want = ((meta or {}).get("files") or {}).get("sha256")
    try:
        raw = env.fs.read_bytes(folder / "files.json.gz")
    except OSError:
        return None
    if want is not None and hashlib.sha256(raw).hexdigest() != want:
        return None
    try:
        return {row[2] for row in _layout.read_manifest(raw)["files"]}
    except Exception:                                      # noqa: BLE001 - any damage: cannot be sure
        return None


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
        sealed = {s.snapshot_id for s in snaps}
        for name in _layout.snapshot_names(env.fs, tgt.root, line):
            if name in sealed:
                continue
            listed = _unsealed_hashes(env, _layout.snapshots_dir(tgt.root, line) / name)
            if listed is None:
                return 0                                     # cannot be sure what it needs: remove nothing
            referenced |= listed                             # its seal is damaged (reported): its files stay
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
