"""L2 Utilities and the scheduler: the real module over a fresh database; every other module
(the owners the utilities hand over to) is served from its stand-in."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import get_args

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.settings import service as settings
from core.shared import fakes, runtime
from core.utilities import _catalogue, _schedules, scheduler
from core.utilities import service as utilities

V2 = Path(__file__).resolve().parents[3]
MODULES = {p.parent.name for p in Path(runtime.__file__).parents[1].glob("*/service.py")}
NIGHTLY = {"utility": "rebuild_thumbnails", "options": {}, "time_of_day": "02:00", "days": [0, 1, 2, 3, 4, 5, 6],
           "day_of_month": None, "enabled": True}


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def engine(tmp_path):
    fakes.reset()
    db = create_database(tmp_path / "util.db")
    runtime.start_engine(db, standins=MODULES - {"utilities", "jobs"})
    yield db
    runtime.stop_engine()


def _log(db, target_id) -> list[tuple[str, str | None, str | None]]:  # type: ignore[no-untyped-def]
    return [tuple(r) for r in db.query("SELECT field, old_value, new_value FROM ChangeLog WHERE target_type = 'schedule' "
                                       "AND target_id = ? ORDER BY id", (str(target_id),))]


def _due(db, schedule_id: int, when: str = "2000-01-01T00:00:00Z") -> None:  # type: ignore[no-untyped-def]
    db.write(lambda c: c.execute("UPDATE Schedules SET next_run = ? WHERE id = ?", (when, schedule_id)))


# --- the registry -----------------------------------------------------------------------------

def test_registry_matches_the_contract():
    keys = [u.key for u in _catalogue.CATALOGUE]
    assert sorted(keys) == sorted(get_args(utilities.UtilityKey))
    assert len(set(keys)) == len(keys)
    assert all(u.group in _catalogue.GROUPS for u in _catalogue.CATALOGUE)
    groups = [u.group for u in _catalogue.CATALOGUE]
    assert groups == sorted(groups, key=_catalogue.GROUPS.index)   # listed in the window's order


def test_job_types_are_known():
    from core.shared.jobs import JOB_TYPES
    for u in _catalogue.CATALOGUE:
        assert set(u.job_types) <= JOB_TYPES, u.key


# --- list and Run now -------------------------------------------------------------------------

def test_last_run_is_the_owners_latest_job_wherever_started(engine, ctx):
    import core.images.service as images
    job_id = images.start_rebuild_thumbnails(ctx)            # started outside the Utilities window
    runtime.jobs().wait(job_id)
    u = utilities.get_utility(ctx, "rebuild_thumbnails")
    assert u["last_job_id"] == job_id and u["last_state"] == "succeeded" and u["last_run"]
    assert utilities.get_utility(ctx, "check_archive")["last_job_id"] is None


def test_utilities_hand_over_to_their_owners(engine, ctx):
    for key, job_type in (("watched_folders", "auto_import"), ("check_archive", "check_archive"),
                          ("refresh_filter_albums", "refresh_album")):
        job_id = utilities.start_utility(ctx, key)  # type: ignore[arg-type]
        runtime.jobs().wait(job_id)
        assert runtime.jobs().get_job(ctx, job_id)["type"] == job_type
        assert utilities.get_utility(ctx, key)["last_job_id"] == job_id
    with pytest.raises(ServiceError) as e:                   # the backup explains: no backup disk yet
        utilities.start_utility(ctx, "backup_database")
    assert e.value.code is ErrorCode.PRECONDITION_FAILED and e.value.details["reason"] == "no_backup_root"


def test_paging_and_bad_cursor(engine, ctx):
    first = utilities.list_utilities(ctx, page_size=5)
    rest = utilities.list_utilities(ctx, cursor=first["next_cursor"], page_size=100)
    assert len(first["items"]) == 5 and first["total"] == len(first["items"]) + len(rest["items"])
    with pytest.raises(ServiceError) as e:
        utilities.list_utilities(ctx, cursor="not-a-cursor")
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_purge_audit_exports_first_then_purges(engine, ctx):
    with pytest.raises(ServiceError) as e:
        utilities.start_utility(ctx, "purge_audit")
    assert e.value.code is ErrorCode.INVALID_INPUT
    # a finished export of this cutoff, as C13 records it
    engine.write(lambda c: c.execute(
        "INSERT INTO Jobs (type, state, params, result, user_id, source, request_id, created_timestamp) "
        "VALUES ('export_audit', 'succeeded', '{}', ?, 1, 'test', 'r', '2026-01-01T00:00:00Z')",
        (json.dumps({"cutoff": "2020-01-01"}),)))
    export_id = engine.query_one("SELECT id FROM Jobs WHERE type = 'export_audit'")[0]
    purge_id = utilities.start_utility(ctx, "purge_audit", {"cutoff": "2020-01-01"})
    assert runtime.jobs().get_job(ctx, purge_id)["type"] == "purge_audit"
    runtime.jobs().wait(purge_id)
    params = json.loads(engine.query_one("SELECT params FROM Jobs WHERE id = ?", (purge_id,))[0])
    assert params["export_job_id"] == export_id


# --- schedules --------------------------------------------------------------------------------

def test_schedule_changes_are_audited_and_unchanged_saves_record_nothing(engine, ctx):
    s = utilities.create_schedule(ctx, NIGHTLY)  # type: ignore[arg-type]
    sid = s["schedule_id"]
    assert [f for f, _, _ in _log(engine, sid)] == ["schedule"]
    utilities.update_schedule(ctx, sid, {"time_of_day": "02:00", "enabled": True})
    assert len(_log(engine, sid)) == 1
    utilities.update_schedule(ctx, sid, {"time_of_day": "03:30"})
    assert _log(engine, sid)[-1] == ("time_of_day", '"02:00"', '"03:30"')
    utilities.delete_schedule(ctx, sid)
    field, old, new = _log(engine, sid)[-1]
    assert field == "schedule" and json.loads(old)["time_of_day"] == "03:30" and new is None


def test_next_run_follows_days_and_day_of_month():
    # Wednesday 10 June 2026, 12:00 local
    after = datetime(2026, 6, 10, 12, 0).astimezone()
    nightly = {"time_of_day": "02:00", "days": [0, 1, 2, 3, 4, 5, 6], "day_of_month": None, "enabled": True}
    assert _local(_schedules.next_run(nightly, after)) == datetime(2026, 6, 11, 2, 0)
    sunday = {**nightly, "days": [6]}
    assert _local(_schedules.next_run(sunday, after)) == datetime(2026, 6, 14, 2, 0)
    later_today = {**nightly, "time_of_day": "23:15"}
    assert _local(_schedules.next_run(later_today, after)) == datetime(2026, 6, 10, 23, 15)
    first = {**nightly, "days": [], "day_of_month": 1}
    assert _local(_schedules.next_run(first, after)) == datetime(2026, 7, 1, 2, 0)
    assert _schedules.next_run({**nightly, "enabled": False}, after) is None


def _local(utc: str | None) -> datetime:
    assert utc is not None
    return _schedules.parse_utc(utc).astimezone().replace(tzinfo=None)


def test_schedules_of_a_switched_off_feature_are_kept_but_hidden(engine, ctx):
    s = utilities.create_schedule(ctx, {**NIGHTLY, "utility": "find_similar"})  # type: ignore[arg-type]
    settings.set_feature(ctx, "similar_photos", False)
    assert utilities.list_schedules(ctx)["items"] == []
    for call in (lambda: utilities.get_schedule(ctx, s["schedule_id"]),
                 lambda: utilities.create_schedule(ctx, {**NIGHTLY, "utility": "find_similar"})):  # type: ignore[arg-type]
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_AVAILABLE
    settings.set_feature(ctx, "similar_photos", True)
    assert utilities.get_schedule(ctx, s["schedule_id"])["next_run"]


@pytest.mark.parametrize("spec, code", [
    ({"utility": "import_logs"}, ErrorCode.INVALID_INPUT),
    ({"utility": "nonsense"}, ErrorCode.NOT_FOUND),
    ({"colour": "red"}, ErrorCode.INVALID_INPUT),
    ({"options": {"colour": "red"}}, ErrorCode.INVALID_INPUT),
    ({"days": [True]}, ErrorCode.INVALID_INPUT),
    ({"enabled": "yes"}, ErrorCode.INVALID_INPUT),
])
def test_create_schedule_checks(engine, ctx, spec, code):
    with pytest.raises(ServiceError) as e:
        utilities.create_schedule(ctx, {**NIGHTLY, **spec})  # type: ignore[arg-type]
    assert e.value.code is code


# --- the scheduler ----------------------------------------------------------------------------

def test_tick_runs_a_due_schedule_once_and_moves_it_on(engine, ctx):
    s = utilities.create_schedule(ctx, NIGHTLY)  # type: ignore[arg-type]
    sched = scheduler.Scheduler()
    assert sched.tick() is None                              # not due yet
    _due(engine, s["schedule_id"])                           # missed while the computer was off
    job_id = sched.tick()
    assert job_id is not None and runtime.jobs().wait(job_id) == "succeeded"
    after = utilities.get_schedule(ctx, s["schedule_id"])
    assert after["last_job_id"] == job_id and after["last_state"] == "succeeded" and after["last_run"]
    assert after["next_run"] > datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert sched.tick() is None                              # ran once, not once per missed night
    assert utilities.get_utility(ctx, "rebuild_thumbnails")["last_job_id"] == job_id


def test_one_job_at_a_time(engine, ctx):
    a = utilities.create_schedule(ctx, NIGHTLY)  # type: ignore[arg-type]
    b = utilities.create_schedule(ctx, {**NIGHTLY, "utility": "rename_archive_files"})  # type: ignore[arg-type]
    _due(engine, a["schedule_id"], "2000-01-01T00:00:00Z")
    _due(engine, b["schedule_id"], "2000-01-01T00:01:00Z")
    engine.write(lambda c: c.execute(
        "INSERT INTO Jobs (type, state, user_id, source, request_id, created_timestamp) "
        "VALUES ('test', 'running', 1, 'test', 'r', '2026-01-01T00:00:00Z')"))
    sched = scheduler.Scheduler()
    assert sched.tick() is None                              # another job is running
    assert scheduler.read_heartbeat()["running_job_id"] is not None
    engine.write(lambda c: c.execute("UPDATE Jobs SET state = 'succeeded' WHERE type = 'test'"))
    first = sched.tick()
    assert runtime.jobs().get_job(ctx, first)["type"] == "rebuild_thumbnails"   # the earliest due first
    runtime.jobs().wait(first)
    second = sched.tick()
    assert runtime.jobs().get_job(ctx, second)["type"] == "rename_archive_files"
    runtime.jobs().wait(second)


def test_tick_skips_a_switched_off_feature_and_a_failed_start(engine, ctx):
    off = utilities.create_schedule(ctx, {**NIGHTLY, "utility": "find_similar"})  # type: ignore[arg-type]
    broken = utilities.create_schedule(ctx, {**NIGHTLY, "utility": "backup_database"})  # type: ignore[arg-type]
    settings.set_feature(ctx, "similar_photos", False)
    _due(engine, off["schedule_id"])
    _due(engine, broken["schedule_id"])
    assert scheduler.Scheduler().tick() is None
    rows = {r["id"]: r for r in engine.query("SELECT * FROM Schedules")}
    assert rows[off["schedule_id"]]["last_run"] is None and rows[off["schedule_id"]]["next_run"] > "2001"
    assert rows[broken["schedule_id"]]["last_run"] and rows[broken["schedule_id"]]["last_job_id"] is None


def test_status_follows_the_heartbeat(engine, ctx):
    assert utilities.get_scheduler_status(ctx)["running"] is False
    sched = scheduler.Scheduler()
    sched.tick()
    st = utilities.get_scheduler_status(ctx)
    assert st["running"] is True and st["last_seen"] and st["running_job_id"] is None
    assert [w["utility"] for w in st["waiting"]] == ["write_to_files"]
    stale = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sched._beat(_schedules.parse_utc(stale), None)
    assert utilities.get_scheduler_status(ctx)["running"] is False


def test_a_scheduler_whose_process_has_gone_gives_way(engine):
    engine.write(lambda c: c.execute("UPDATE DatabaseMetadata SET scheduler_runner_id = 'gone-machine/1/0#1', "
                                     "scheduler_last_seen = ?, scheduler_interval_seconds = 30",
                                     (_schedules.utc_text(datetime.now(timezone.utc)),)))
    assert scheduler.alive(scheduler.read_heartbeat()) is False
    sched = scheduler.Scheduler()
    assert sched.acquire() is True
    assert scheduler.read_heartbeat()["runner_id"] == sched.runner_id
    sched.release()
    assert scheduler.read_heartbeat()["runner_id"] is None


def test_one_scheduler_per_database(engine):
    first = scheduler.start_in_engine(interval=0.05)
    assert first is not None
    try:
        assert scheduler.Scheduler().acquire() is False
        assert scheduler.start_in_engine() is None
    finally:
        first.stop()
    second = scheduler.Scheduler()
    assert second.acquire() is True
    second.release()


def test_service_once_runs_a_due_schedule_and_exits(tmp_path):
    db_path = tmp_path / "svc.db"
    create_database(db_path).close()
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO Schedules (utility, options, time_of_day, days, enabled, next_run) "
                 "VALUES ('backup_database', '{}', '02:00', '[6]', 1, '2000-01-01T00:00:00Z')")
    conn.commit()
    conn.close()
    out = subprocess.run([sys.executable, "-m", "core.utilities.scheduler", "--db", str(db_path), "--once"],
                         cwd=V2, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    conn = sqlite3.connect(db_path)
    last_run, next_run = conn.execute("SELECT last_run, next_run FROM Schedules").fetchone()
    beat = conn.execute("SELECT scheduler_runner_id, scheduler_last_seen FROM DatabaseMetadata").fetchone()
    conn.close()
    assert last_run and next_run > "2001"                    # tried (no backup disk) and moved on
    assert beat[0] is None and beat[1]                       # it beat, and gave the database up on exit
