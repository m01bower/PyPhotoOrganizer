"""L9 at scale: a made-up 2.x archive of 2,000 photos and 60 albums (tests/modules/migration/big_v1.py)
migrated through the real engine, every row and every file checked (big_run.check).

The 10,000-photo run (rerun, three killed runs, the blocker, timings and memory) is opt-in, as it takes
minutes:
    PYPHOTO_SCALE_TESTS=1 ../.venv/bin/python -m pytest -p no:cacheprovider tests/modules/migration/test_scale.py
or straight from v2/, printing the timings:
    ../.venv/bin/python -m tests.modules.migration.big_run --photos 10000 --full
"""
from __future__ import annotations

import os

import pytest

from core.contracts.context import RequestContext
from core.jobs import service as jobs
from core.migration import service as migration
from core.shared import runtime
from tests.modules.migration import big_run, big_v1

PERF = os.environ.get("PYPHOTO_PERF") == "1"


@pytest.fixture
def big(tmp_path) -> big_v1.Big:
    return big_v1.build(tmp_path / "old", photos=2_000, albums=60, big_album=1_000)


def test_two_thousand_photos_and_sixty_albums(engine, ctx, big):
    before = big_run.fingerprint(big.folder)
    job, report, watch = big_run.run(ctx, big, timeout=600)
    problems, seen = big_run.check(ctx, big, job, report)
    assert problems == []
    assert seen["albums"] == 60 and seen["big_album_photos"] > 900 and seen["with_gps"] > 300
    assert report["archive_read"]["filed_elsewhere"] > 0          # misfiled photos are found
    assert big_run.fingerprint(big.folder) == before               # no file of the old archive touched
    # The screens keep answering while it runs: no answer waits more than 2 s (about 1 s asked), or, when a
    # busy machine slows the whole run down, more than a fifth of the run; a call held up by the migration
    # for a whole stage still fails. The plain 2 s limit alone: PYPHOTO_PERF=1.
    slowest = max(watch.slowest_call.values())
    assert watch.updates > 5 and slowest < (2.0 if PERF else max(2.0, watch.total / 5)), watch


def test_a_rerun_gives_the_same_result(engine, ctx, tmp_path):
    big = big_v1.build(tmp_path / "old", photos=150, albums=12, big_album=60)
    big_run.run(ctx, big)
    first = big_run.state()
    job, report, _ = big_run.run(ctx, big)
    assert big_run.check(ctx, big, job, report)[0] == []
    assert big_run.differences(first, big_run.state()) == []


@pytest.mark.parametrize("when", ["Copying", "Reading the archive"])
def test_a_killed_run_resumes_to_the_same_result(tmp_path, when):
    from core.db import create_database, open_database
    big = big_v1.build(tmp_path / "old", photos=600, albums=12, big_album=200)
    ctx = RequestContext.new("test")
    for name in ("straight", "killed"):
        (tmp_path / name).mkdir()
        create_database(tmp_path / name / "v2.db").close()
    runtime.start_engine(open_database(tmp_path / "straight" / "v2.db"), standins=set())
    try:
        big_run.run(ctx, big)
        straight = big_run.state()
    finally:
        runtime.stop_engine()
    job_id = big_run.kill_midway(tmp_path / "killed" / "v2.db", big, when)      # the process dies (SIGKILL)
    runtime.start_engine(open_database(tmp_path / "killed" / "v2.db"), standins=set(), resume=True)
    try:
        assert runtime.jobs().wait(job_id, timeout=300) == "succeeded"
        job, report = jobs.get_job(ctx, job_id), migration.get_migration_report(ctx, job_id)
        assert big_run.check(ctx, big, job, report)[0] == []
        place = runtime.db().query_one("SELECT id FROM Jobs WHERE type = 'place_photos' ORDER BY id DESC")
        runtime.jobs().wait(place[0], timeout=300)
        assert big_run.differences(straight, big_run.state()) == []
    finally:
        runtime.stop_engine()


def test_the_blocker_names_its_tables(engine, ctx, tmp_path):
    from core.contracts.errors import ErrorCode, ServiceError
    blocked = big_v1.build(tmp_path / "blocked", photos=40, albums=6, big_album=10, blocked=True)
    check = migration.preview_migration(ctx, str(blocked.db))
    assert not check["can_start"] and {b["table"] for b in check["blockers"]} == {"PendingOperations",
                                                                                  "CloudUploadQueue"}
    with pytest.raises(ServiceError) as e:
        migration.start_migration(ctx, str(blocked.db))
    assert e.value.code is ErrorCode.PRECONDITION_FAILED
    assert e.value.details == {"tables": ["CloudUploadQueue", "PendingOperations"]}


@pytest.mark.skipif(not os.environ.get("PYPHOTO_SCALE_TESTS"), reason="takes minutes: set PYPHOTO_SCALE_TESTS=1")
def test_ten_thousand_photos_rerun_killed_runs_and_blocker(tmp_path, capsys):
    rc = big_run.main(["--photos", "10000", "--full", "--keep", str(tmp_path / "scale")])
    out = capsys.readouterr().out
    print(out)
    assert rc == 0, out
