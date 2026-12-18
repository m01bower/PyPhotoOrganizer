"""Run the print finder benchmark from the command line (from v2/):

    python -m tests.modules.edits.print_finder_bench.run --finder print [--split test] [--set all] [--cache DIR] [--jobs 8]

Finders: "print" (the print finder as Crop for me uses it: backdrop and salient pieces, the scanner
path's edge quads, GrabCut), "before" (backdrop and salient pieces only, as before CC-049), "classic"
(backdrop pieces), "model" (salient pieces), "scanner" (the scanner path alone), "nosalient",
"nograbcut", and "border" (core/edits/_border.py, the finder as Crop for me calls it).
--set: "first" (the CC-044 cases), "scanner" (the scanner-app cases, CC-049, scanner.py) or "all".
Pictures are generated from their seeds; --cache keeps them as JPEG files so later runs are quick.
--draw DIR saves each picture with the true (green) and found (red) quads drawn on it.
"""
from __future__ import annotations

import argparse
import io
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image

from tests.modules.edits.print_finder_bench import generate, score


def finder(name: str) -> score.Finder:
    if name == "border":
        from core.edits import _border

        def find(img: Image.Image) -> list[generate.Quad]:
            found = _border.find_border(img)
            return [] if found is None else [list(found.corners)]
        return find
    from core.edits import _printfinder
    sources = {"classic": ("backdrop",), "model": ("salient",), "scanner": ("scanner", "grabcut"),
               "before": ("backdrop", "salient"), "print": _printfinder.SOURCES,
               "nosalient": ("backdrop", "scanner", "grabcut"), "nograbcut": ("backdrop", "scanner", "salient")}[name]

    def find_print(img: Image.Image) -> list[generate.Quad]:
        return [p.corners for p in _printfinder.find_prints(img, sources)]
    return find_print


def load(case: generate.Case, cache: str | None) -> tuple[Image.Image, list[generate.Quad]]:
    if not cache:
        return generate.make(case)
    import json
    jp, tp = Path(cache) / f"{case.seed}.jpg", Path(cache) / f"{case.seed}.json"
    if jp.exists() and tp.exists():
        return Image.open(io.BytesIO(jp.read_bytes())).convert("RGB"), [
            [tuple(p) for p in q] for q in json.loads(tp.read_text())]
    img, quads = generate.make(case)
    img.save(jp, "JPEG", quality=100)
    tp.write_text(json.dumps(quads))
    return img, quads


def _one(args: tuple[str, generate.Case, str | None, str | None]) -> score.Result:
    import math
    import time
    import cv2
    cv2.setNumThreads(1)                  # one picture per process: timings are for one thread
    name, case, cache, draw = args
    img, truth = load(case, cache)
    case.prints = truth
    t0 = time.perf_counter()
    found = finder(name)(img)
    dt = time.perf_counter() - t0
    if draw:
        score.draw(img, found, truth).save(Path(draw) / f"{case.name}.jpg", quality=80)
    if not truth or not found:
        return score.Result(case, found, 0.0, math.inf, dt)
    diag = math.hypot(img.width, img.height)
    q = found[0]
    best = max(truth, key=lambda t: score.iou(q, t)) if case.group == "multi" else truth[0]
    return score.Result(case, found, score.iou(q, best), score.corner_error(q, best, diag), dt)


def all_cases(split: str, which: str = "all") -> list[generate.Case]:
    from tests.modules.edits.print_finder_bench import scanner
    return (generate.cases(split) if which in ("all", "first") else []) + \
        (scanner.cases(split) if which in ("all", "scanner") else [])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--finder", default="print")
    ap.add_argument("--cache")
    ap.add_argument("--draw")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--only", default="")
    ap.add_argument("--split", default="dev")
    ap.add_argument("--worst", type=int, default=0)
    ap.add_argument("--set", default="all", choices=("all", "first", "scanner"),
                    help="first: the CC-044 cases; scanner: the scanner-app cases (CC-049); all: both")
    a = ap.parse_args()
    for d in (a.cache, a.draw):
        if d:
            Path(d).mkdir(parents=True, exist_ok=True)
    cases = [c for c in all_cases(a.split, a.set) if a.only in c.name]
    with ProcessPoolExecutor(a.jobs) as pool:
        results = list(pool.map(_one, [(a.finder, c, a.cache, a.draw) for c in cases], chunksize=2))
    print(score.table(results, f"finder: {a.finder}, {a.split} set"))
    if a.worst:
        bad = sorted((r for r in results if r.case.group not in ("none", "scan_none")), key=lambda r: r.iou)[: a.worst]
        for r in bad:
            print(f"  {r.case.name:<22} {r.case.notes:<13} iou={r.iou:.3f} corner={r.corner:.2f} found={len(r.found)}")
        for r in results:
            if r.case.group in ("none", "scan_none") and r.found:
                print(f"  FALSE POSITIVE {r.case.name}")


if __name__ == "__main__":
    main()
