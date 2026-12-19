"""Contract tests for L2 Utilities window and scheduler. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.settings import service as settings
from core.shared import runtime
from core.utilities import service as utilities

GROUPS = ["Import", "Archive maintenance", "Dates and places", "Export and backup", "Advanced"]


def _keys(page) -> list[str]:  # type: ignore[no-untyped-def]
    return [u["utility"] for u in page["items"]]


def test_utilities_are_listed_in_their_five_groups(impl, ctx):
    page = utilities.list_utilities(ctx)
    groups = [u["group"] for u in page["items"]]
    assert sorted(set(groups), key=GROUPS.index) == GROUPS
    assert groups == sorted(groups, key=GROUPS.index)          # grouped in the window's order
    keys = _keys(page)
    for k in ("find_similar", "write_to_files", "refresh_all_exports", "purge_audit", "import_logs"):
        assert k in keys
    assert [u["utility"] for u in page["items"] if u["group"] == "Advanced"] == ["apply_rotations"]   # CC-079
    rotations = utilities.get_utility(ctx, "apply_rotations")["description"]
    assert rotations.startswith("WARNING: Makes a new copy of each photo with the turn drawn in.")
    assert utilities.get_utility(ctx, "check_archive")["name"] == "Check my library"
    only = utilities.list_utilities(ctx, group="Dates and places")
    assert {u["group"] for u in only["items"]} == {"Dates and places"}
    with pytest.raises(ServiceError) as e:
        utilities.list_utilities(ctx, group="Nonsense")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_switched_off_features_hide_their_utilities(impl, ctx):
    settings.set_feature(ctx, "similar_photos", False)
    assert "find_similar" not in _keys(utilities.list_utilities(ctx))
    for call in (lambda: utilities.get_utility(ctx, "find_similar"),
                 lambda: utilities.start_utility(ctx, "find_similar")):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_AVAILABLE


def test_run_now_returns_a_job_that_finishes(impl, ctx):
    job_id = utilities.start_utility(ctx, "write_to_files")
    assert isinstance(job_id, int)
    assert runtime.jobs().wait(job_id) == "succeeded"
    assert jobs.get_job(ctx, job_id)["type"] == "write_to_files"
    u = utilities.get_utility(ctx, "write_to_files")
    assert u["last_job_id"] == job_id and u["last_state"] == "succeeded"
    # the warning mark follows the run's failures (the sample library's photo 6 is read-only)
    assert u["found_problems"] is bool(jobs.get_job(ctx, job_id)["errors"])


def test_run_now_hands_over_to_the_owner(impl, ctx):
    job_id = utilities.start_utility(ctx, "find_similar", {"scope": "archive"})
    runtime.jobs().wait(job_id)
    assert jobs.get_job(ctx, job_id)["type"] == "find_similar"


def test_run_now_input_errors(impl, ctx):
    cases = [("nonsense", None, ErrorCode.NOT_FOUND), ("import_logs", None, ErrorCode.INVALID_INPUT),
             ("write_to_files", {"colour": "red"}, ErrorCode.INVALID_INPUT)]
    for key, opts, code in cases:
        with pytest.raises(ServiceError) as e:
            utilities.start_utility(ctx, key, opts)  # type: ignore[arg-type]
        assert e.value.code is code


def test_schedule_create_list_update_delete(impl, ctx):
    s = utilities.create_schedule(ctx, {"utility": "write_to_files", "options": {}, "time_of_day": "02:00",
                                        "days": [0, 1, 2, 3, 4, 5, 6], "day_of_month": None, "enabled": True})
    assert s["utility"] == "write_to_files" and s["next_run"] and s["last_run"] is None
    monthly = utilities.create_schedule(ctx, {"utility": "check_archive", "options": {}, "time_of_day": "02:00",
                                              "days": [], "day_of_month": 1, "enabled": True})
    assert monthly["next_run"]
    listed = utilities.list_schedules(ctx)
    assert {x["schedule_id"] for x in listed["items"]} == {s["schedule_id"], monthly["schedule_id"]}
    assert [x["schedule_id"] for x in utilities.list_schedules(ctx, utility="check_archive")["items"]] == \
        [monthly["schedule_id"]]
    off = utilities.update_schedule(ctx, s["schedule_id"], {"enabled": False, "days": [6]})
    assert off["enabled"] is False and off["days"] == [6] and off["next_run"] is None
    assert utilities.get_schedule(ctx, s["schedule_id"])["time_of_day"] == "02:00"
    utilities.delete_schedule(ctx, s["schedule_id"])
    with pytest.raises(ServiceError) as e:
        utilities.get_schedule(ctx, s["schedule_id"])
    assert e.value.code is ErrorCode.NOT_FOUND


@pytest.mark.parametrize("utility", ["refresh_all_exports", "purge_audit"])
def test_manual_only_utilities_cannot_be_scheduled(impl, ctx, utility):
    with pytest.raises(ServiceError) as e:
        utilities.create_schedule(ctx, {"utility": utility, "options": {}, "time_of_day": "02:00",
                                        "days": [6], "day_of_month": None, "enabled": True})
    assert e.value.code is ErrorCode.CONFLICT


@pytest.mark.parametrize("change", [{"time_of_day": "25:00"}, {"days": [7]}, {"days": [], "day_of_month": None},
                                    {"day_of_month": 31}, {"utility": "find_similar"}])
def test_schedule_inputs_are_checked(impl, ctx, change):
    s = utilities.create_schedule(ctx, {"utility": "write_to_files", "options": {}, "time_of_day": "02:00",
                                        "days": [6], "day_of_month": None, "enabled": True})
    with pytest.raises(ServiceError) as e:
        utilities.update_schedule(ctx, s["schedule_id"], change)  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_scheduler_status_shape(impl, ctx):
    st = utilities.get_scheduler_status(ctx)
    assert isinstance(st["running"], bool)
    assert all({"utility", "count"} <= set(w) for w in st["waiting"])


# --- CC-004: Run overnight and the new hand-overs -------------------------------------------------

def test_import_runs_the_saved_request(impl, ctx):
    from core.imports import service as imports
    card = next(s for s in imports.list_import_sources(ctx)["items"] if s["name"] == "Canon card")
    job_id = utilities.start_utility(ctx, "import", {"sources": [{"root_id": card["root_id"]}]})
    assert runtime.jobs().wait(job_id) == "succeeded"
    assert jobs.get_job(ctx, job_id)["type"] == "import"
    assert utilities.get_utility(ctx, "import")["group"] == "Import"


@pytest.mark.parametrize("utility, job_type", [("watched_folders", "auto_import"), ("check_archive", "check_archive"),
                                               ("refresh_filter_albums", "refresh_album"),
                                               ("backup_database", "backup_database")])
def test_utilities_hand_over_to_their_start_function(impl, ctx, utility, job_type, tmp_path):
    db = runtime.db()
    if utility == "backup_database" and not db.query_one("SELECT 1 FROM StorageRoots WHERE kind = 'backup'"):
        from core.shared.storage import machine_id          # the stand-ins' empty database has no backup disk
        db.write(lambda c: c.execute("INSERT INTO StorageRoots (id, kind, name, created_timestamp) "
                                     "VALUES (16, 'backup', 'Backup disk', 'x')"))
        db.write(lambda c: c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (16, ?, ?)",
                                     (machine_id(), str(tmp_path))))
    try:
        job_id = utilities.start_utility(ctx, utility)
    except ServiceError as e:
        if e.details.get("reason") == "owner_not_built":               # the hand-over is not wired yet
            raise runtime.NotBuilt(f"utilities hand-over for {utility}") from e
        raise
    assert runtime.jobs().wait(job_id) == "succeeded"
    assert jobs.get_job(ctx, job_id)["type"] == job_type
