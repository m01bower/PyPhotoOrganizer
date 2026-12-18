"""The engine at the size of a real archive: migrate a made-up 2.x archive, then import new files into it, while
an app write runs every quarter second; time each stage, the longest progress gap, peak memory and the app's waits.

What: migrate(photos) runs the migration builder's harness (tests/modules/migration/big_run.py) with a
concurrent writer (ratings.set_colour_label_names, an audited app write) and checks every row; import_new(n) then imports n
new photos (a few big folders, cameras, GPS) into that archive and times the import job the same way.
Why: the operator's archive is about 40,000 photos and growing; the places job, the dates step and the
evidence lookups grew with the square of the archive (CC-045). Never run on the operator's own photos.
Outcome: printed timings; main() returns 1 when a check fails or an app write failed as busy.

From v2/ (everything in a temporary folder that is removed afterwards unless --keep is given):
    python -m tests.scale.engine_scale --photos 10000
    python -m tests.scale.engine_scale --photos 40000 --import-new 5000
    python -m tests.scale.engine_scale --photos 40000 --keep <folder>      # then, with any build of the engine:
    python -m tests.scale.engine_scale --import-into <folder> --import-new 5000
"""
from __future__ import annotations

import os
import random
import shutil
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import runtime


@dataclass
class Writer:
    """An app write every `every` seconds on its own thread; how long each took and which failed."""
    ctx: RequestContext
    every: float = 0.25
    waits: list[float] = field(default_factory=list)
    busy: int = 0
    other: list[str] = field(default_factory=list)
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None

    def start(self) -> "Writer":
        self._thread = threading.Thread(target=self._loop, daemon=True, name="app-writer")
        self._thread.start()
        return self

    def _loop(self) -> None:
        import core.ratings.service as ratings
        n = 0
        while not self._stop.is_set():
            t = time.monotonic()
            try:                     # an audited write that changes no photo, so the checks still hold
                ratings.set_colour_label_names(self.ctx, {"Red": f"Red {n % 7}"})
                self.waits.append(time.monotonic() - t)
            except ServiceError as exc:
                if exc.code is ErrorCode.BUSY:
                    self.busy += 1
                else:
                    self.other.append(exc.message)
            n += 1
            self._stop.wait(self.every)
        runtime.db().close()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join()

    def line(self) -> str:
        w = sorted(self.waits) or [0.0]
        return (f"app writes during the run: {len(self.waits)} done, {self.busy} failed busy, {len(self.other)} other "
                f"failures {sorted(set(self.other))[:3]}; slowest {w[-1] * 1000:.0f} ms, 99th percentile {w[int(len(w) * 0.99) - 1 if len(w) > 1 else 0] * 1000:.0f} ms")


def _job_watch(job_id: int, timeout: float = 7200) -> dict[str, Any]:
    """Watch a job to its end: total time, longest progress gap, stages by message, peak memory."""
    from tests.modules.migration.big_run import _rss_kb
    t0 = last_change = stage_start = time.monotonic()
    last: tuple[Any, ...] = ()
    stage, stages, gap, peak, gap_at = "(starting)", {}, 0.0, _rss_kb(), ""
    while True:
        row = runtime.db().query_one("SELECT state, message, progress_done FROM Jobs WHERE id = ?", (job_id,))
        now = time.monotonic()
        peak = max(peak, _rss_kb())
        if (row[1], row[2]) != last:
            if now - last_change > gap:
                gap, gap_at = now - last_change, f"after {last}"
            last, last_change = (row[1], row[2]), now
            name = (row[1] or "(starting)").split(" (")[0]
            if name != stage:
                stages[stage] = stages.get(stage, 0.0) + now - stage_start
                stage, stage_start = name, now
        if row[0] not in ("queued", "running", "cancelling"):
            break
        if now - t0 > timeout:
            raise TimeoutError(f"job {job_id} still {row[0]}")
        time.sleep(0.2)
    now = time.monotonic()
    stages[stage] = stages.get(stage, 0.0) + now - stage_start
    if now - last_change > gap:
        gap, gap_at = now - last_change, f"after {last}"
    return {"state": row[0], "total": now - t0, "longest_gap": gap, "gap_at": gap_at, "stages": stages,
            "peak_mb": peak / 1024}


def _print_watch(label: str, w: dict[str, Any]) -> None:
    print(f"{label}: {w['state']} in {w['total']:.1f}s; peak memory {w['peak_mb']:.0f} MB; "
          f"longest progress gap {w['longest_gap']:.1f}s ({w['gap_at']})")
    for name, secs in w["stages"].items():
        print(f"    {name:<40} {secs:7.1f}s")


def _places_jobs(since: int) -> list[dict[str, Any]]:
    return [dict(r) for r in runtime.db().query(
        "SELECT id, state, started_timestamp, finished_timestamp FROM Jobs WHERE type = 'place_photos' AND id > ?",
        (since,))]


def migrate(ctx: RequestContext, base: Path, photos: int) -> tuple[int, Any]:
    """Make and migrate the 2.x archive with an app writer running. Returns (problems, big)."""
    from core.db import create_database
    from tests.modules.migration import big_run, big_v1
    t = time.monotonic()
    big = big_v1.build(base / "old", photos=photos, albums=300, big_album=min(5_000, photos // 2))
    print(f"made {len(big.truth)} file versions, {len(big.chains)} photos in {time.monotonic() - t:.0f}s", flush=True)
    (base / "new").mkdir()
    runtime.start_engine(create_database(base / "new" / "v2.db"), standins=set())
    writer = Writer(ctx).start()
    places_watch: dict[str, Any] = {}

    def watch(kind: str, into: dict[str, Any]) -> None:     # the migration job, and the places job it waits for
        while not places_watch.get("stop"):
            row = runtime.db().query_one("SELECT id FROM Jobs WHERE type = ? ORDER BY id DESC LIMIT 1", (kind,))
            if row is not None:
                into.update(_job_watch(row[0]))
                break
            time.sleep(0.05)
        runtime.db().close()
    migration_watch: dict[str, Any] = {}
    watchers = [threading.Thread(target=watch, args=args, daemon=True)
                for args in (("place_photos", places_watch), ("migration", migration_watch))]
    for watcher in watchers:
        watcher.start()
    try:
        job, report, w = big_run.run(ctx, big, timeout=7200)
    finally:
        writer.stop()
        places_watch["stop"] = True
        for watcher in watchers:
            watcher.join()
    big_run._print_watch("migration", w)
    if "state" in migration_watch:
        print(f"  migration's longest progress gap {migration_watch['longest_gap']:.1f}s ({migration_watch['gap_at']})")
    if "state" in places_watch:
        _print_watch("  of which the places job", places_watch)
    print(writer.line(), flush=True)
    problems, seen = big_run.check(ctx, big, job, report)
    print("seen:", seen)
    print("problems:" if problems else "every check passed", *problems, sep="\n  ", flush=True)
    for line in _wrongly_flagged(big):
        print("  flagged although right:", line)
    return len(problems) + writer.busy + len(writer.other), big


def _wrongly_flagged(big: Any) -> list[str]:
    """The photos big_run.check counts as 'filed under their right date but flagged', with why."""
    from tests.modules.migration.big_run import _old
    db = runtime.db()
    old = _old(big)
    old_review = {r[0] for r in old.execute("SELECT file_hash FROM UnreliableDates")}
    old.close()
    ids = {r[0]: r[1] for r in db.query("SELECT file_hash, photo_id FROM UniquePhotos")}
    vault = {r[0] for r in db.query("SELECT file_hash FROM DeletedFiles WHERE is_restored = 0")}
    out = []
    for chain in big.chains:
        cur = chain[-1]
        t, pid = big.truth[cur], ids[cur]
        if cur in vault or t.kind == "video" or t.taken is None or t.taken[:10] != t.create_datetime[:10]:
            continue
        pending = [dict(r) for r in db.query(
            "SELECT flag_reason, original_date, suggested_date, date_score, date_level, relative_archive_path "
            "FROM UnreliableDates WHERE photo_id = ? AND review_status = 'Pending'", (pid,))]
        if any(r["flag_reason"] == "filed under a different date" for r in pending) or \
                (pending and cur not in old_review and t.camera):
            issues = [tuple(r) for r in db.query("SELECT issue, detail FROM PhotoIssues WHERE photo_id = ?", (pid,))]
            evidence = [tuple(r) for r in db.query("SELECT family, source_label, date_value, role, points, note "
                                                   "FROM DateEvidence WHERE photo_id = ?", (pid,))]
            out.append(f"photo {pid} {t.rel} taken {t.taken} stored {t.create_datetime} camera {t.camera} "
                       f"chain {len(chain)}: {pending}; issues {issues}; evidence {evidence}")
    return out


def import_new(ctx: RequestContext, base: Path, n: int) -> int:
    """Import n new photos into the migrated archive with an app writer running. Returns failures."""
    import core.copies.service as copies
    import core.imports.service as imports
    from tests.modules.migration.big_v1 import CAMERAS, _photo
    rng = random.Random(7)
    src = base / "new photos"
    t = time.monotonic()
    folders = ["Camera roll"] * 3 + ["2023-07 Holiday", "Phone backup/DCIM/100APPLE", "Scans"]
    for i in range(n):
        day = f"20{rng.randint(10, 24)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
        taken = f"{day} {rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d}"
        gps = (rng.uniform(-50, 60), rng.uniform(-120, 140)) if i % 3 == 0 else None
        _photo(src / folders[i % len(folders)] / f"NEW_{i:05d}.jpg", f"new-{i}", taken if i % 40 else None,
               CAMERAS[i % len(CAMERAS)] if i % 7 else None, gps)
    print(f"made {n} new photos in {time.monotonic() - t:.0f}s", flush=True)
    copies.update_photo_filter_settings(ctx, {"enabled": False})       # the test photos are 32 x 24
    source = imports.add_import_source(ctx, str(src))
    since = runtime.db().query_one("SELECT COALESCE(MAX(id), 0) FROM Jobs")[0]
    writer = Writer(ctx).start()
    try:
        job_id = imports.start_import(ctx, {"sources": [{"root_id": source["root_id"]}]})
        w = _job_watch(job_id)
    finally:
        writer.stop()
    _print_watch(f"import of {n} new photos", w)
    print(writer.line())
    result = runtime.db().query_one("SELECT result FROM Jobs WHERE id = ?", (job_id,))[0]
    print("import result:", (result or "")[:600])
    added = runtime.db().query_one("SELECT COUNT(*) FROM ImportStaging s JOIN ImportSession i ON i.session_id = "
                                   "s.session_id WHERE s.source_root_id = ? AND s.status = 'Archived'",
                                   (source["root_id"],))[0]
    print(f"archived {added} of {n}; places jobs started: {_places_jobs(since)}", flush=True)
    return (w["state"] != "succeeded") + (added != n) + writer.busy + len(writer.other)


def _import_into_copy(kept: Path, n: int) -> int:
    """Copy a kept run's folder, point its storage roots at the copy, and import n new photos into it.
    The same archive can so be imported into by two builds of the engine, each into its own copy."""
    import sqlite3
    from core.db import open_database
    base = Path(tempfile.mkdtemp(prefix="pyphoto-engine-import-"))
    try:
        shutil.copytree(kept, base / "run", symlinks=True)
        con = sqlite3.connect(base / "run" / "new" / "v2.db")
        con.execute("UPDATE RootLocations SET path = replace(path, ?, ?)", (str(kept), str(base / "run")))
        con.commit()
        con.close()
        os.environ["PYPHOTO_MACHINE_ID_FILE"] = str(base / "run" / "machine_id")
        os.environ["PYPHOTO_THUMB_CACHE"] = str(base / "run" / "thumbnails")
        runtime.start_engine(open_database(base / "run" / "new" / "v2.db"), standins=set())
        failures = import_new(RequestContext.new("test"), base / "run", n)
    finally:
        if runtime._engine is not None:
            runtime.stop_engine()
        shutil.rmtree(base, ignore_errors=True)
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    import argparse
    import faulthandler
    import signal
    if hasattr(signal, "SIGUSR1"):
        faulthandler.register(signal.SIGUSR1, all_threads=True)
    ap = argparse.ArgumentParser(prog="python -m tests.scale.engine_scale")
    ap.add_argument("--photos", type=int, default=10_000)
    ap.add_argument("--import-new", type=int, default=0)
    ap.add_argument("--keep", help="build in this folder and keep it")
    ap.add_argument("--import-into", help="a folder kept by an earlier run: copy it and only import into the copy")
    a = ap.parse_args(argv)
    if a.import_into:
        return _import_into_copy(Path(a.import_into), a.import_new or 5_000)
    base = Path(a.keep) if a.keep else Path(tempfile.mkdtemp(prefix="pyphoto-engine-scale-"))
    base.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("PYPHOTO_MACHINE_ID_FILE", str(base / "machine_id"))
    os.environ.setdefault("PYPHOTO_THUMB_CACHE", str(base / "thumbnails"))
    ctx = RequestContext.new("test")
    try:
        failures, _ = migrate(ctx, base, a.photos)
        if a.import_new:
            failures += import_new(ctx, base, a.import_new)
    finally:
        if runtime._engine is not None:
            runtime.stop_engine()
        if not a.keep:
            shutil.rmtree(base, ignore_errors=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
