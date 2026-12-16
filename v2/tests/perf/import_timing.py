"""Import timing harness: how long each import stage takes on a made-up source.

Run from v2/:
    python -m tests.perf.import_timing --speed normal
    python -m tests.perf.import_timing --speed full --source <folder made by an earlier run>

It builds a source of generated photos in a temp folder (never the operator's photos): about
400 JPEGs of a few MB each with varied dates and cameras, some exact copies in a backup folder,
some resized copies of the same shots, a few videos (ffmpeg, when installed) and some large
.myb sidecars. Then it imports that source with every module's real code into a fresh
database and archive, and prints the seconds each stage took. Not collected by pytest.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.contracts.context import RequestContext  # noqa: E402
from core.db import create_database  # noqa: E402
from core.db.connection import utc_now  # noqa: E402
from core.imports import _job, service as imports  # noqa: E402
from core.shared import runtime, storage  # noqa: E402

CAMERAS = [("Canon", "EOS 80D"), ("NIKON", "D750"), ("Apple", "iPhone 12"), ("SONY", "ILCE-7M3")]


def _photo(path: Path, rng: np.random.Generator, seed: int, taken: str, camera: tuple[str, str],
           size: tuple[int, int] = (3000, 2000)) -> None:
    """A JPEG of a few MB: a gradient with shapes and grain from seed, scaled to size, with EXIF."""
    g = np.random.default_rng(seed)
    w, h = 3000, 2000
    y, x = np.mgrid[0:h, 0:w]
    a, b, c = g.integers(1, 6, size=3)
    base = np.stack([(x * a) % 256, (y * b) % 256, ((x + y) * c // 4) % 256], -1).astype(np.int16)
    grain = g.integers(-28, 28, size=base.shape, dtype=np.int16)
    img = Image.fromarray(np.clip(base + grain, 0, 255).astype(np.uint8))
    if size != (w, h):
        img = img.resize(size)
    exif = Image.Exif()
    exif[0x010F], exif[0x0110] = camera
    ifd = exif.get_ifd(0x8769)
    ifd[0x9003] = ifd[0x9004] = taken.replace("-", ":", 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=90, exif=exif)


def build_source(folder: Path, count: int = 400) -> Path:
    rng = np.random.default_rng(7)
    root = folder / "Generated card"
    uniques = int(count * 0.85)
    made: list[tuple[Path, int, str, tuple[str, str]]] = []
    for i in range(uniques):
        day = 1 + (i // 40) % 28
        taken = f"20{15 + i % 8:02d}-{1 + (i // 7) % 12:02d}-{day:02d} {8 + i % 10:02d}:{i % 60:02d}:00"
        camera = CAMERAS[i % len(CAMERAS)]
        path = root / f"{taken[:10]} Trip" / f"IMG_{i:04d}.jpg"
        _photo(path, rng, i, taken, camera)
        made.append((path, i, taken, camera))
    copies = (count - uniques) // 2
    for path, _, _, _ in made[:copies]:                     # exact copies in a backup folder
        target = root / "Backup" / path.parent.name / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    for path, seed, taken, camera in made[copies:2 * copies]:   # resized copies of the same shot
        _photo(root / "Resized" / f"{path.stem}_small.jpg", rng, seed, taken, camera, size=(1500, 1000))
    for path, _, _, _ in made[:: max(1, uniques // 15)][:15]:   # large editing-app sidecars
        path.with_suffix(".myb").write_bytes(rng.bytes(int(rng.integers(2, 6)) * 1024 * 1024))
    if shutil.which("ffmpeg"):
        for i in range(5):
            out = root / "Videos" / f"MVI_{i:04d}.mp4"
            out.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            f"testsrc=duration=3:size=1280x720:rate=30,hue=h={i * 60}",
                            "-metadata", f"creation_time=2019-0{i + 1}-10T10:00:00Z", str(out)], check=True)
    return root


def _add_archive_root(db, folder: Path) -> None:  # type: ignore[no-untyped-def]
    folder.mkdir(parents=True, exist_ok=True)

    def write(conn):  # type: ignore[no-untyped-def]
        rid = conn.execute("INSERT INTO StorageRoots (kind, name, position, fill_limit_pct, created_timestamp) "
                           "VALUES ('archive', 'Archive', 1, 100, ?)", (utc_now(),)).lastrowid
        conn.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                     (rid, storage.machine_id(), str(folder)))
    db.write(write)


def _time_stages(times: dict[str, float]) -> None:
    """Wrap the job's stage runners so each stage's seconds add up in times."""
    def timed(fn, stage_of):  # type: ignore[no-untyped-def]
        def run(self, session_id, arg):  # type: ignore[no-untyped-def]
            start = time.perf_counter()
            try:
                return fn(self, session_id, arg)
            finally:
                key = stage_of(arg)
                times[key] = times.get(key, 0.0) + time.perf_counter() - start
        return run
    _job._Run.scan = timed(_job._Run.scan, lambda _: "scan")  # type: ignore[method-assign]
    _job._Run.read = timed(_job._Run.read, lambda _: "read")  # type: ignore[method-assign]
    _job._Run.step = timed(_job._Run.step, lambda stage: stage)  # type: ignore[method-assign]


def run_import(source: Path, work: Path, speed: str) -> dict[str, float]:
    import os
    os.environ["PYPHOTO_MACHINE_ID_FILE"] = str(work / "machine_id")
    os.environ["PYPHOTO_THUMB_CACHE"] = str(work / "thumbnails")
    work.mkdir(parents=True, exist_ok=True)
    db = create_database(work / "timing.db")
    runtime.start_engine(db, standins=set())
    times: dict[str, float] = {}
    try:
        _add_archive_root(db, work / "archive")
        ctx = RequestContext.new("test")
        rid = imports.add_import_source(ctx, str(source), name="Generated card", kind="folder")["root_id"]
        _time_stages(times)
        start = time.perf_counter()
        job = imports.start_import(ctx, {"sources": [{"root_id": rid}], "speed": speed})  # type: ignore[typeddict-item]
        state = runtime.jobs().wait(job, timeout=3600)
        times["total"] = time.perf_counter() - start
        if state != "succeeded":
            raise SystemExit(f"the import ended {state}: {runtime.jobs().get_job(ctx, job)}")
        counts = {r[0]: r[1] for r in db.query("SELECT status, COUNT(*) FROM ImportStaging GROUP BY status")}
        print("files:", counts)
    finally:
        runtime.stop_engine()
    return times


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--speed", default="normal", choices=["background", "normal", "full"])
    p.add_argument("--files", type=int, default=400)
    p.add_argument("--source", type=Path, help="reuse a source folder an earlier run built")
    p.add_argument("--keep", action="store_true", help="keep the temp folder")
    args = p.parse_args()
    temp = Path(tempfile.mkdtemp(prefix="import-timing-"))
    try:
        source = args.source
        if source is None:
            start = time.perf_counter()
            source = build_source(temp / "source", args.files)
            print(f"built {source} in {time.perf_counter() - start:.1f}s")
        times = run_import(source, temp / "run", args.speed)
        print(f"speed {args.speed}")
        for stage in (*_job.STAGES, "total"):
            if stage in times:
                print(f"  {stage:<8} {times[stage]:7.2f}s")
    finally:
        if args.keep:
            print("kept", temp)
        else:
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    main()
