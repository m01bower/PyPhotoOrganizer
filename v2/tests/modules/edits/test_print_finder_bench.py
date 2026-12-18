"""C12 Crop for me, the print finder's benchmark (CC-044, CC-049): generated photos of prints, never the operator's.

The fast test runs a small fixed subset in the normal suite. The slow test runs the whole held-out set
and checks the targets the finder was built to: IoU >= 0.92 on at least 95% of single prints (brown
wood included), no more than 2% of ordinary photos given a print (CC-044); and, on the scanner-app
cases (borderless prints on dark wood and black cloth, CC-049), at least 90% found with the corners
within 1% of the diagonal, and no print found on a bare surface. Run it with
    PYPHOTO_SLOW=1 ../.venv/bin/python -m pytest -p no:cacheprovider tests/modules/edits/test_print_finder_bench.py
or print the per-background table with python -m tests.modules.edits.print_finder_bench.run.
"""
from __future__ import annotations

import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pytest

from tests.modules.edits.print_finder_bench import generate, run, scanner, score


def _results(cases: list[generate.Case], jobs: int) -> list[score.Result]:
    args = [("print", c, None, None) for c in cases]
    if jobs <= 1:
        return [run._one(a) for a in args]
    # spawn, not fork: a forked child of a process that has used OpenCV's threads can hang
    with ProcessPoolExecutor(jobs, mp_context=multiprocessing.get_context("spawn")) as pool:
        return list(pool.map(run._one, args, chunksize=2))


def test_the_generator_knows_where_its_prints_are():
    case = generate.Case("t", "wood_dark", "single", 5, notes="borderless")
    img, (quad,) = generate.make(case)
    a = np.asarray(img).astype(int)
    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    assert 0 < min(xs) and max(xs) < img.width and 0 < min(ys) and max(ys) < img.height
    assert len(generate.cases("dev")) == len(generate.cases("holdout")) == 24 * 12 + 24 + 100
    assert a.shape[2] == 3


def test_the_scanner_cases_know_where_their_prints_are():
    for hazard in scanner.HAZARDS:
        case = generate.Case("t", "black_cloth", "scan", 77, notes=f"dark {hazard}")
        img, (quad,) = generate.make(case)
        xs, ys = [p[0] for p in quad], [p[1] for p in quad]
        assert 0 < min(xs) and max(xs) < img.width and 0 < min(ys) and max(ys) < img.height
        inside = np.asarray(img.convert("L")).astype(float)[int(np.mean(ys)), int(np.mean(xs))]
        assert inside < 200                       # a dark print, the middle not blown out
    bare = generate.Case("t", "tablecloth", "scan_none", 78, notes="mid plain")
    assert generate.make(bare)[1] == []
    assert len(scanner.cases("dev")) == len(scanner.cases("holdout")) == 5 * 3 * 7 * 2 + 50


def test_fast_subset():
    """Two of each background, one of several prints, ten ordinary photos (dev seeds); of the scanner
    cases, every surface and content plain, dark prints on dark wood with each hazard, and a bare
    surface of each kind."""
    picked, seen = [], {}
    for c in generate.cases("dev"):
        key = c.background if c.group == "single" else c.group
        limit = {"multi": 1, "none": 10}.get(key, 2)
        if seen.get(key, 0) < limit:
            seen[key] = seen.get(key, 0) + 1
            picked.append(c)
    for c in scanner.cases("dev"):
        if c.name.endswith("_0") and ("plain" in c.notes or c.name.startswith("scan_dark_wood_dark")) \
                or c.name.endswith("_00"):
            picked.append(c)
    results = _results(picked, min(8, os.cpu_count() or 1))
    singles = [r for r in results if r.case.group == "single"]
    wood = [r for r in singles if r.case.background.startswith("wood")]
    assert all(r.iou >= score.GOOD_IOU for r in wood), [(r.case.name, r.iou) for r in wood]
    assert sum(r.iou >= score.GOOD_IOU for r in singles) >= 0.85 * len(singles)   # 16 of 18 when written
    scan = [r for r in results if r.case.group == "scan"]
    near = [r for r in scan if r.corner <= score.GOOD_CORNER]
    assert len(near) >= 0.85 * len(scan), [(r.case.name, r.corner) for r in scan if r not in near]
    dark_on_wood = [r for r in scan if r.case.name.startswith("scan_dark_wood_dark")]
    assert sum(r.corner <= score.GOOD_CORNER for r in dark_on_wood) >= len(dark_on_wood) - 1
    assert not [r.case.name for r in results if r.case.group in ("none", "scan_none") and r.found]


@pytest.mark.slow
@pytest.mark.skipif(os.environ.get("PYPHOTO_SLOW") != "1", reason="the whole benchmark: set PYPHOTO_SLOW=1")
def test_whole_benchmark_meets_the_targets():
    results = _results(run.all_cases("holdout"), os.cpu_count() or 1)
    print(score.table(results, "print finder, holdout set"))
    s = score.summary(results)
    assert s["ALL single"]["good"] >= 95.0
    assert s["ALL wood"]["good"] >= 95.0
    assert s["none photos"]["false_pos"] <= 2.0
    assert s["scan dark surface"]["near"] >= 90.0
    assert s["ALL scan"]["near"] >= 90.0
    assert s["none scanner"]["false_pos"] == 0.0
