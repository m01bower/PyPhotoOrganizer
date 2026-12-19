"""Migrate a large made-up 2.x archive (big_v1) through the real engine, check every row, and measure.

What: run(ctx, big) starts the migration as the app does and, while it runs, watches it: the
time each stage takes, the process's peak memory, and how long other calls take to answer (the
job's status, the migration report, the album tree). check(ctx, big) compares the migrated
database with the 2.x database and the files written, row by row, and returns the problems.
state(db) is the migrated content without run-dependent IDs and times, to compare two runs.
Why: the operator's question is whether the migration is safe for a real archive of 10,000+
photos with real albums; this answers it on made-up data, never on the operator's own.
Outcome: plain data; tests/modules/migration/test_scale.py and the command line use it.

Command line (from v2/; everything lives in a temporary folder that is removed afterwards):
    python -m tests.modules.migration.big_run --photos 10000          # one run, checked and timed
    python -m tests.modules.migration.big_run --photos 10000 --full   # also a rerun, three killed runs, the blocker
    python -m tests.modules.migration.big_run --photos 50000 --with-index   # with the index asked of the architect
"""
from __future__ import annotations

import hashlib
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.jobs import service as jobs
from core.migration import service as migration
from core.shared import runtime, storage

from tests.modules.migration.big_v1 import Big

ACTIVE = ("queued", "running", "cancelling")
INDEX = "idx_evidence_staging ON MetadataEvidence(staging_id)"
"""Requested from the architect (core/db is frozen): without it every lookup of one file's evidence reads the
whole table, which makes reading the archive grow with the square of its size."""


def fingerprint(folder: Path) -> dict[str, str]:
    """Every file under folder and its SHA-256."""
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def _rss_kb() -> int:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except OSError:
        pass
    return 0


@dataclass
class Watch:
    """What the watcher saw while the job ran."""
    stages: dict[str, float] = field(default_factory=dict)     # stage -> seconds
    updates: int = 0                                            # progress changes seen
    longest_gap: float = 0.0                                    # most seconds without a progress change
    slowest_call: dict[str, float] = field(default_factory=dict)
    rss_start_mb: float = 0.0
    rss_peak_mb: float = 0.0
    total: float = 0.0
    calls: list[tuple[str, float, float]] = field(default_factory=list)    # (name, start, end), monotonic
    machine: list[tuple[float, float]] = field(default_factory=list)       # (end, seconds) of the probe's work

    def machine_slowdown(self, start: float, end: float) -> float:
        """How much slower this computer ran a fixed piece of work, in another process, around [start, end]
        than at its best in this run (1.0: as fast as it can). Other programs (other tests in parallel) take
        the processors; this process's own work (the migration, its database locks) does not slow the probe."""
        if not self.machine:
            return 1.0
        best = min(d for _, d in self.machine)
        near = [d for t, d in self.machine if t >= start and t - d <= end] or \
            [min(self.machine, key=lambda m: min(abs(m[0] - start), abs(m[0] - end)))[1]]
        return max(1.0, sorted(near)[len(near) // 2] / best)

    def too_slow(self, limit: float, scaled: bool = True) -> list[tuple[str, float, float]]:
        """Calls that took longer than limit seconds (scaled: times how much slower the computer itself ran
        then), as (name, seconds, allowed)."""
        out = []
        for name, start, end in self.calls:
            allowed = limit * (self.machine_slowdown(start, end) if scaled else 1.0)
            if end - start > allowed:
                out.append((name, end - start, allowed))
        return out


_PROBE = """
import sys, time
while True:
    t = time.perf_counter()
    n = 0
    for i in range(300_000):
        n += i
    end = time.monotonic()
    print(f"{end} {time.perf_counter() - t}", flush=True)
    time.sleep(0.05)
"""
"""A fixed piece of work, timed again and again in a process of its own (CLOCK_MONOTONIC is shared)."""


def _probe(w: Watch, stop: threading.Event) -> subprocess.Popen[str]:
    proc = subprocess.Popen([sys.executable, "-I", "-c", _PROBE], stdout=subprocess.PIPE, text=True)

    def read() -> None:
        assert proc.stdout
        for line in proc.stdout:
            end, secs = line.split()
            w.machine.append((float(end), float(secs)))
            if stop.is_set():
                break
    threading.Thread(target=read, daemon=True).start()
    return proc


def _stage(message: str | None) -> str:
    m = message or ""
    return "copy tables" if m.startswith("Copying") else m.split(" (")[0] or "(starting)"


def run(ctx: RequestContext, big: Big, timeout: float = 3600) -> tuple[dict[str, Any], dict[str, Any], Watch]:
    """Start the migration and watch it to its end. Returns the job, the report and what was seen."""
    w = Watch(rss_start_mb=_rss_kb() / 1024)
    w.rss_peak_mb = w.rss_start_mb
    stop = threading.Event()

    def sample() -> None:
        while not stop.is_set():
            w.rss_peak_mb = max(w.rss_peak_mb, _rss_kb() / 1024)
            time.sleep(0.05)
    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    probe = _probe(w, stop)
    t0 = time.monotonic()
    job_id = migration.start_migration(ctx, str(big.db))
    last = (None, -1)
    last_change = stage_start = time.monotonic()
    stage = "(starting)"
    calls = {"get_job": lambda: jobs.get_job(ctx, job_id),
             "get_migration_report": lambda: migration.get_migration_report(ctx, job_id),
             "list_albums": lambda: _albums(ctx)}
    try:
        while True:
            job = None
            for name, call in calls.items():
                s = time.monotonic()
                out = call()
                e = time.monotonic()
                w.slowest_call[name] = max(w.slowest_call.get(name, 0.0), e - s)
                w.calls.append((name, s, e))
                if name == "get_job":
                    job = out
            now = time.monotonic()
            seen = (job["message"], job["progress_done"])
            if seen != last:
                w.updates += 1
                w.longest_gap = max(w.longest_gap, now - last_change)
                last, last_change = seen, now
                if _stage(job["message"]) != stage:
                    w.stages[stage] = w.stages.get(stage, 0.0) + now - stage_start
                    stage, stage_start = _stage(job["message"]), now
            if job["state"] not in ACTIVE:
                break
            if now - t0 > timeout:
                raise TimeoutError(f"migration still {job['state']} after {timeout}s: {job['message']}")
            time.sleep(0.2)
        now = time.monotonic()
        w.stages[stage] = w.stages.get(stage, 0.0) + now - stage_start
        w.longest_gap = max(w.longest_gap, now - last_change)
        place = runtime.db().query_one("SELECT id FROM Jobs WHERE type = 'place_photos' ORDER BY id DESC LIMIT 1")
        if place is not None:                       # the map is filled by places' own job, started at the end
            runtime.jobs().wait(place[0], timeout=timeout)
            w.stages["places job (after the migration)"] = time.monotonic() - now
        w.total = time.monotonic() - t0
    finally:
        stop.set()
        sampler.join()
        probe.kill()
        probe.wait()
    return jobs.get_job(ctx, job_id), migration.get_migration_report(ctx, job_id), w


def _albums(ctx: RequestContext) -> Any:
    import core.albums.service as albums
    return albums.list_albums(ctx, None)


# --- the check ---------------------------------------------------------------------------------

def _old(big: Big) -> sqlite3.Connection:
    """The 2.x database, read only (immutable: SQLite writes nothing beside it)."""
    conn = sqlite3.connect(f"file:{big.db}?immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _q(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    return runtime.db().query(sql, args)


COPIED = ("UniquePhotos", "Albums", "AlbumPhotos", "SourceDirectories", "SourceDirectorySubAlbums",
          "UnreliableDates", "DeletedFiles", "TriageActions", "FileProcessingLog", "DuplicateMapping",
          "FileRenameHistory", "MetadataUpgradeHistory", "ImportSession", "QuickBackups",
          "CloudSyncStatus", "FileLocations", "AuditRetentionSettings")


MIGRATED = {"UnreliableDates": "id <= {old_max}", "ImportSession": "session_id NOT LIKE 'migration-%'",
            "Albums": "membership = 'hand_picked'"}
"""Rows the copy made: the archive read adds its own session and Needs review rows after it."""


def check(ctx: RequestContext, big: Big, job: dict[str, Any], report: dict[str, Any]) -> tuple[list[str], dict]:
    """Every rule the migration promises, checked on every row. Returns (problems, counts seen)."""
    p: list[str] = []
    seen: dict[str, Any] = {}
    old = _old(big)
    if job["state"] != "succeeded":
        return [f"job {job['state']}: {job['errors'][:3]}"], seen
    if not report["ok"]:
        p.append("the report is not ok")
    result = job["result"]
    if result["totals"]["failed"]:
        p.append(f"{result['totals']['failed']} rows failed: {job['errors'][:3]}")
    if result["files_missing"]:
        p.append(f"{result['files_missing']} archive files missing")

    # row counts: the report, and counted again here
    reported = {t["table"]: t for t in report["tables"]}
    for t in report["tables"]:
        if not t["matches"]:
            p.append(f"table {t['table']} does not match: {t}")
    for table in COPIED:
        n_old = old.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        old_max = old.execute(f'SELECT COALESCE(MAX(rowid), 0) FROM "{table}"').fetchone()[0]
        n_new = _q(f'SELECT COUNT(*) FROM "{table}" WHERE ' + MIGRATED.get(table, "1").format(old_max=old_max))[0][0]
        if n_old != n_new or reported[table]["new_rows"] != n_new or reported[table]["old_rows"] != n_old:
            p.append(f"{table}: old {n_old}, new {n_new}, report {reported[table]}")

    # photo IDs: one per chain, every version of a chain shares it
    ids = {r[0]: r[1] for r in _q("SELECT file_hash, photo_id FROM UniquePhotos")}
    if any(v is None for v in ids.values()):
        p.append("a photo version has no photo_id")
    for chain in big.chains:
        if len({ids.get(h) for h in chain}) != 1:
            p.append(f"chain {chain[0][:8]} has several photo IDs")
    if len(set(ids.values())) != len(big.chains) or _q("SELECT COUNT(*) FROM PhotoIds")[0][0] != len(big.chains):
        p.append(f"{len(set(ids.values()))} photo IDs for {len(big.chains)} chains")
    first = {r[0]: r[1] for r in _q("SELECT photo_id, first_hash FROM PhotoIds")}
    for chain in big.chains:
        if first.get(ids[chain[0]]) != chain[0]:
            p.append(f"photo {ids[chain[0]]}: first_hash is not the first version")
            break

    # every column 2.x stored is copied as it was, for every row
    keep = [c[1] for c in old.execute("PRAGMA table_info(UniquePhotos)") if c[1] not in ("partial_hash",
                                                                                          "partial_hash_bytes")]
    new_rows = {r["file_hash"]: r for r in _q("SELECT * FROM UniquePhotos")}
    for r in old.execute("SELECT * FROM UniquePhotos"):
        n = new_rows[r["file_hash"]]
        diff = [c for c in keep if c not in ("relative_path", "storage_type") and r[c] != n[c]]
        if r["relative_path"] and (r["relative_path"] != n["relative_path"] or r["storage_type"] != n["storage_type"]):
            diff.append("relative_path/storage_type")
        if diff:
            p.append(f"UniquePhotos {r['file_hash'][:8]}: {diff} changed")
    for r in _q("SELECT root_id, relative_path, file_hash FROM UniquePhotos"):
        t = big.truth[r["file_hash"]]
        if not r["root_id"] or not r["relative_path"]:
            p.append(f"{t.rel}: no root or relative path")
            continue
        place = storage.resolve(runtime.db(), r["root_id"], r["relative_path"])
        if not place.is_file() and not t.rel.startswith("vault/"):
            p.append(f"{t.rel}: does not resolve ({place})")

    # camera, size, date read from every current file; GPS placed on the map
    fields = {r["photo_id"]: r for r in _q("SELECT * FROM PhotoFields")}
    gps = {r["photo_id"]: (r["latitude"], r["longitude"]) for r in
           _q("SELECT photo_id, latitude, longitude FROM PhotoGPS WHERE status = 'approved' AND method = 'camera'")}
    vault = {r[0] for r in old.execute("SELECT file_hash FROM DeletedFiles WHERE is_restored = 0")}
    bad_camera = bad_gps = bad_size = bad_taken = 0
    for chain in big.chains:
        cur = chain[-1]
        t, pid = big.truth[cur], ids[cur]
        f = fields.get(pid)
        if f is None:
            p.append(f"photo {pid}: no PhotoFields row")
            continue
        exp_taken = None if t.create_datetime.startswith("1000") else t.create_datetime.replace(" ", "T")
        if f["taken_local"] != exp_taken:
            bad_taken += 1
        if cur in vault:
            continue                                   # the vault is not read
        if (f["camera_make"], f["camera_model"]) != (t.camera or (None, None)):
            bad_camera += 1
        heic = t.rel.lower().endswith(".heic")       # HEIC stores its encoder's padded size
        if t.kind == "photo" and ((f["width"], f["height"]) != (32, 24) if not heic else f["width"] is None):
            bad_size += 1
        if t.gps is None:
            if pid in gps:
                bad_gps += 1
        elif pid not in gps or abs(gps[pid][0] - t.gps[0]) > 1e-5 or abs(gps[pid][1] - t.gps[1]) > 1e-5:
            bad_gps += 1
    for name, n in (("camera", bad_camera), ("GPS position", bad_gps), ("size", bad_size),
                    ("taken date", bad_taken)):
        if n:
            p.append(f"{n} photos have the wrong {name}")
    seen["with_gps"] = len(gps)

    # flags: filed under a different date, and Needs review, as they should be
    review = {}
    for r in _q("SELECT photo_id, flag_reason, review_status FROM UnreliableDates"):
        review.setdefault(r["photo_id"], []).append((r["flag_reason"], r["review_status"]))
    old_review = {r[0] for r in old.execute("SELECT file_hash FROM UnreliableDates")}
    wrong_not_flagged = right_flagged = undated_not_flagged = 0
    for chain in big.chains:
        cur = chain[-1]
        t, pid = big.truth[cur], ids[cur]
        if cur in vault or t.kind == "video":
            continue
        reasons = review.get(pid, [])
        operator = any(s != "Pending" for _, s in reasons) or \
            new_rows[cur]["revision_reason"] in ("date_correction", "exif_edit")
        pending = [x for x in reasons if x[1] == "Pending"]
        if t.taken is None:
            if not pending:
                undated_not_flagged += 1
        elif t.taken[:10] != t.create_datetime[:10]:
            if not pending and not operator:
                wrong_not_flagged += 1
        elif any(r == "filed under a different date" for r, _ in pending):
            right_flagged += 1
        elif pending and cur not in old_review and t.camera:
            right_flagged += 1
    for name, n in (("filed under the wrong date but not in Needs review", wrong_not_flagged),
                    ("filed under their right date but flagged", right_flagged),
                    ("without a date but not in Needs review", undated_not_flagged)):
        if n:
            p.append(f"{n} photos {name}")
    seen["needs_review"] = sum(1 for v in review.values() if any(s == "Pending" for _, s in v))

    # albums: every album, its parent, every membership, every copy
    old_albums = {r["id"]: r for r in old.execute("SELECT * FROM Albums")}
    every_album = {r["id"]: r for r in _q("SELECT * FROM Albums")}
    new_albums = {k: v for k, v in every_album.items() if v["membership"] != "filter"}
    if set(old_albums) != set(new_albums):
        p.append("albums lost or added")
    p += _check_searches(ctx, big, old, every_album)
    parent = {r[0]: r[1] for r in old.execute("SELECT sub_album_id, parent_album_id FROM SourceDirectorySubAlbums")}
    for aid, a in new_albums.items():
        if a["parent_id"] != parent.get(aid):
            p.append(f"album {aid}: parent {a['parent_id']}, 2.x {parent.get(aid)}")
        if a["album_name"].lower() != old_albums[aid]["album_name"].lower() and \
                not a["album_name"].startswith(old_albums[aid]["album_name"] + " ("):
            p.append(f"album {aid}: name {a['album_name']!r} from {old_albums[aid]['album_name']!r}")
    old_members = {(r[0], r[1]) for r in old.execute("SELECT album_id, file_hash FROM AlbumPhotos")}
    new_members = {(r[0], r[1]) for r in _q("SELECT album_id, file_hash FROM AlbumPhotos")}
    if old_members != new_members:
        p.append(f"{len(old_members ^ new_members)} album memberships differ")
    import core.albums.service as albums
    expected: dict[int, set[int]] = {}
    for aid, h in old_members:
        if h not in vault:
            expected.setdefault(aid, set()).add(ids[h])
    wrong_count = [aid for aid in new_albums
                   if albums.get_album(ctx, aid)["photo_count"] != len(expected.get(aid, ()))]
    if wrong_count:
        p.append(f"{len(wrong_count)} albums show the wrong photo count, e.g. {wrong_count[:5]}")
    seen["big_album_photos"] = albums.get_album(ctx, big.big_album_id)["photo_count"]
    copies = missing_copies = 0
    for r in _q("SELECT a.storage_root_id, p.relative_album_path, p.photo_id, p.copied_version, p.file_hash "
                "FROM AlbumPhotos p JOIN Albums a ON a.id = p.album_id"):
        if r["photo_id"] != ids[r["file_hash"]] or r["copied_version"] != r["file_hash"]:
            p.append(f"AlbumPhotos {r['file_hash'][:8]}: photo_id or copied_version wrong")
        if not r["relative_album_path"] or not r["storage_root_id"]:
            p.append(f"AlbumPhotos {r['file_hash'][:8]}: no copy place")
            continue
        if storage.resolve(runtime.db(), r["storage_root_id"], r["relative_album_path"]).is_file():
            copies += 1
        else:
            missing_copies += 1
    if copies != big.copies:
        p.append(f"{copies} album copies resolve, {big.copies} are on disk")
    seen.update(album_copies=copies, album_rows_without_copy=missing_copies, albums=len(new_albums))
    old.close()
    return p, seen


def _check_searches(ctx: RequestContext, big: Big, old: sqlite3.Connection, albums: dict[int, Any]) -> list[str]:
    """Each 2.x saved search: a working smart album with the same dates, or named in the report with a reason."""
    import json

    from core.filters import service as filters
    from core.migration import _queries
    p: list[str] = []
    smart = {a["album_name"]: a for a in albums.values() if a["membership"] == "filter"}
    names = [a["album_name"].lower() for a in albums.values()]
    if len(names) != len(set(names)):
        p.append("two albums share a name (case ignored)")
    job = runtime.db().query_one("SELECT result FROM Jobs WHERE type = 'migration' ORDER BY id DESC")
    text = (Path(runtime.db().path).parent / json.loads(job[0])["report_file"]).read_text(encoding="utf-8")
    section = text.split("\nSaved searches (")[1].split("\nFailures (")[0]
    archive = [str(big.place("archive")), str(big.place("videos"))]
    made = 0
    for r in old.execute("SELECT * FROM SavedQueries"):
        rules, why = _queries.convert(r["query_json"], archive)
        line = next((x for x in section.splitlines() if x.strip().startswith(repr(r["name"]) + ":")), None)
        if line is None:
            p.append(f"saved search {r['name']!r} is not in the report")
        elif _queries.builtin(dict(r)) or rules is None:
            if "became the smart album" in line:
                p.append(f"saved search {r['name']!r} should not have become an album")
        else:
            name = line.split("became the smart album ", 1)[-1].strip().strip("'\"")
            a = smart.get(name)
            if a is None or json.loads(a["rules_json"]) != rules or a["parent_id"] is not None:
                p.append(f"saved search {r['name']!r}: smart album {name!r} missing or wrong")
                continue
            made += 1
            q = json.loads(r["query_json"])
            if "creation_date_from" in q and set(q) <= {"creation_date_from", "creation_date_to"}:
                lo, hi = q["creation_date_from"], q.get("creation_date_to", "9999-12-31")
                want = runtime.db().query_one(
                    "SELECT COUNT(*) FROM PhotoFields f WHERE substr(f.taken_local, 1, 10) BETWEEN ? AND ? AND "
                    "f.photo_id NOT IN (SELECT photo_id FROM DeletedFiles WHERE is_restored = 0 AND photo_id IS NOT NULL)",
                    (lo, hi))[0]
                got = filters.preview_filter(ctx, {**rules, "include_in_review": True})["count"]
                if got != want:
                    p.append(f"smart album {name!r} finds {got} photos, {want} were taken then")
    if made != len(smart):
        p.append(f"{len(smart)} smart albums for {made} convertible searches")
    return p


# --- comparing two runs ----------------------------------------------------------------------

STATE = {
    "UniquePhotos": "SELECT * FROM UniquePhotos ORDER BY file_hash",
    "PhotoIds": "SELECT photo_id, first_hash, owner_id FROM PhotoIds ORDER BY photo_id",
    "PhotoFields": "SELECT * FROM PhotoFields ORDER BY photo_id",
    "PhotoFolders": "SELECT photo_id, folder_path, is_original, import_session_id FROM PhotoFolders ORDER BY 1, 2",
    "PhotoIssues": "SELECT photo_id, issue, detail FROM PhotoIssues ORDER BY 1, 2",
    "PhotoGPS": "SELECT photo_id, latitude, longitude, precision, status, method, country, region, city "
                "FROM PhotoGPS ORDER BY 1, 2, 3, 5",
    "Albums": "SELECT id, album_name, album_description, storage_root_id, created_timestamp, sync_deletions, sort_order, "
              "parent_id, membership, rules_json, write_tags, export_enabled, target_type, target_ref "
              "FROM Albums ORDER BY id",          # not the counts albums cache when they are first read
    "AlbumPhotos": "SELECT * FROM AlbumPhotos ORDER BY id",
    "StorageRoots": "SELECT id, kind, name, position FROM StorageRoots ORDER BY id",
    "UnreliableDates": "SELECT file_hash, photo_id, root_id, flag_reason, original_date, corrected_date, review_status, "
                       "date_score, date_level, suggested_date, relative_archive_path FROM UnreliableDates "
                       "ORDER BY 1, 4, 7",
    "DeletedFiles": "SELECT * FROM DeletedFiles ORDER BY id",
    "SourceDirectories": "SELECT * FROM SourceDirectories ORDER BY id",
    "TriageActions": "SELECT * FROM TriageActions ORDER BY id",
}


def state() -> dict[str, list[tuple]]:
    """The migrated content, without the IDs and times that differ from run to run."""
    return {t: [tuple(r) for r in _q(sql)] for t, sql in STATE.items()}


def differences(a: dict[str, list[tuple]], b: dict[str, list[tuple]]) -> list[str]:
    out = []
    for t in a:
        if a[t] != b[t]:
            n = sum(1 for x, y in zip(a[t], b[t]) if x != y) + abs(len(a[t]) - len(b[t]))
            x = next(((u, v) for u, v in zip(a[t], b[t]) if u != v), None)
            cols = [i for i in range(len(x[0])) if x[0][i] != x[1][i]] if x else []
            out.append(f"{t}: {n} rows differ, first in columns {cols}: {[(x[0][i], x[1][i]) for i in cols]}")
    return out


# --- a killed run: the job's process dies, a new engine resumes it ---------------------------

CHILD = """
import os, signal, sys, time
sys.path.insert(0, sys.argv[1])
from core.contracts.context import RequestContext
from core.db import open_database
from core.migration import service as migration
from core.shared import jobs, runtime
when, after_done = sys.argv[4], int(sys.argv[5])
original = jobs.JobHandle.progress

def progress(self, done, total=None, message=None):
    original(self, done, total, message)                 # written to the database first, as it would be
    if (message or "").startswith(when) and done >= after_done:
        os.kill(os.getpid(), signal.SIGKILL)             # the process dies right here, in the job's thread

jobs.JobHandle.progress = progress
runtime.start_engine(open_database(sys.argv[2]), standins=set())
job_id = migration.start_migration(RequestContext.new("test"), sys.argv[3])
print(job_id, flush=True)
while runtime.jobs().wait(job_id, timeout=3600) in ("queued", "running", "cancelling"):
    pass
print(runtime.db().query_one("SELECT state FROM Jobs WHERE id = ?", (job_id,))[0], flush=True)
"""


def kill_midway(v2_db: Path, big: Big, when: str, after_done: int = 0, timeout: float = 3600) -> int:
    """Run the migration in a separate process that dies (SIGKILL) the moment the job reports progress whose
    message starts with when, once it has passed after_done. Killed from inside the job's own progress call,
    so even a stage that lasts a few milliseconds is caught, whatever the load (watching the database from
    outside missed short stages on a busy machine). Returns the job ID; the job is left 'running' for a new
    engine."""
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(Path(__file__).resolve().parents[3]), str(v2_db),
                              str(big.db), when, str(after_done)], stdout=subprocess.PIPE, env=dict(os.environ),
                             text=True)
    try:
        out, _ = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
        raise TimeoutError(f"never reached {when!r}") from None
    lines = out.split()
    if child.returncode != -signal.SIGKILL:
        raise RuntimeError(f"the job ended ({lines[1:] or child.returncode}) before it could be killed at {when!r}")
    return int(lines[0])


# --- the command line -------------------------------------------------------------------------

def _print_watch(label: str, w: Watch) -> None:
    print(f"{label}: {w.total:.1f}s; peak memory {w.rss_peak_mb:.0f} MB (started at {w.rss_start_mb:.0f} MB); "
          f"{w.updates} progress updates, longest gap {w.longest_gap:.1f}s")
    for name, secs in w.stages.items():
        print(f"    {name:<40} {secs:7.1f}s")
    print("    slowest answers while running: " + ", ".join(f"{k} {v * 1000:.0f} ms" for k, v in w.slowest_call.items()))


def main(argv: list[str] | None = None) -> int:
    import argparse
    import faulthandler
    import shutil
    import signal
    import tempfile

    if hasattr(signal, "SIGUSR1"):           # kill -USR1 <pid> prints every thread's stack, for a run that hangs
        faulthandler.register(signal.SIGUSR1, all_threads=True)

    from core.db import create_database, open_database
    from tests.modules.migration import big_v1
    ap = argparse.ArgumentParser(prog="python -m tests.modules.migration.big_run")
    ap.add_argument("--photos", type=int, default=10_000)
    ap.add_argument("--albums", type=int, default=300)
    ap.add_argument("--big-album", type=int, default=5_000)
    ap.add_argument("--full", action="store_true", help="also a rerun, three killed runs and the blocker")
    ap.add_argument("--with-index", action="store_true",
                    help="add the MetadataEvidence(staging_id) index requested from the architect first")
    ap.add_argument("--keep", help="build in this folder and keep it (default: a temporary folder, removed)")
    a = ap.parse_args(argv)
    base = Path(a.keep) if a.keep else Path(tempfile.mkdtemp(prefix="pyphoto-scale-"))
    os.environ.setdefault("PYPHOTO_MACHINE_ID_FILE", str(base / "machine_id"))
    os.environ.setdefault("PYPHOTO_THUMB_CACHE", str(base / "thumbnails"))
    ctx = RequestContext.new("test")
    failures = 0
    try:
        t = time.monotonic()
        big = big_v1.build(base / "old", photos=a.photos, albums=a.albums, big_album=a.big_album)
        print(f"made {len(big.truth)} file versions, {len(big.chains)} photos, {a.albums} albums, "
              f"{big.copies} album copies in {time.monotonic() - t:.0f}s")
        before = fingerprint(big.folder)

        def fresh(name: str) -> Path:
            (base / name).mkdir()
            return base / name / "v2.db"

        def database(name: str) -> Any:
            db = create_database(fresh(name))
            if a.with_index:
                db.write(lambda c: c.execute(f"CREATE INDEX IF NOT EXISTS {INDEX}"))
            return db

        runtime.start_engine(database("new"), standins=set())
        print("preview:", {k: v for k, v in migration.preview_migration(ctx, str(big.db)).items() if k != "tables"})
        job, report, w = run(ctx, big)
        _print_watch("migration", w)
        problems, seen = check(ctx, big, job, report)
        print("archive read:", report["archive_read"])
        print("seen:", seen)
        print("problems:" if problems else "every check passed", *problems, sep="\n  ")
        failures += len(problems)
        first = state()
        if a.full:
            job2, report2, w2 = run(ctx, big)
            _print_watch("rerun into the same database", w2)
            diff = differences(first, state())
            print("rerun:", diff or "same result")
            failures += len(diff)
        runtime.stop_engine()
        if a.full:
            for when, label in (("Copying AlbumPhotos", "killed while copying tables"),
                                ("Reading the archive", "killed while reading the archive"),
                                ("Filling in camera", "killed while filling in fields")):
                name = "killed-" + when.split()[0].lower() + when.split()[1].lower()
                database(name).close()
                db = base / name / "v2.db"
                job_id = kill_midway(db, big, when, after_done=1)
                runtime.start_engine(open_database(db), standins=set(), resume=True)
                state_now = runtime.jobs().wait(job_id, timeout=3600)
                job3, report3 = jobs.get_job(ctx, job_id), migration.get_migration_report(ctx, job_id)
                p3, _ = check(ctx, big, job3, report3)
                diff = differences(first, state())
                print(f"{label}: {state_now};", "same result" if not diff and not p3 else (p3 + diff))
                failures += len(p3) + len(diff)
                runtime.stop_engine()
            blocked = big_v1.build(base / "blocked", photos=50, albums=8, big_album=10, blocked=True)
            runtime.start_engine(database("blocked-new"), standins=set())
            from core.contracts.errors import ServiceError
            try:
                migration.start_migration(ctx, str(blocked.db))
                print("blocker: NOT STOPPED")
                failures += 1
            except ServiceError as exc:
                print(f"blocker: {exc.code} {exc.details}")
            runtime.stop_engine()
        after = fingerprint(big.folder)
        changed = [k for k in before if after.get(k) != before[k]] + [k for k in after if k not in before]
        print(f"files of the 2.x archive and database: {len(before)} hashed;",
              f"{len(changed)} changed: {changed[:5]}" if changed else "none changed, moved or added")
        failures += len(changed)
    finally:
        if runtime._engine is not None:
            runtime.stop_engine()
        if not a.keep:
            shutil.rmtree(base, ignore_errors=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
