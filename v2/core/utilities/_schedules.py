"""Schedules: the Schedules table (L2 owns it), its checks, next runs and audit.

Times are the computer's local time ("HH:MM"); next_run and last_run are stored as ISO 8601
UTC. Operator changes (create, update, delete) go through the audit route as target 'schedule';
the scheduler's own bookkeeping (next_run, last_run, last_job_id after a run) is job state,
not an operator change, and is not audited.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import Page
from core.shared import audit_route, features, runtime
from core.utilities import _utilities
from core.utilities._catalogue import BY_KEY, UtilityDef

FIELDS = ("options", "time_of_day", "days", "day_of_month", "enabled")
_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def next_run(spec: dict[str, Any], after: datetime | None = None) -> str | None:
    """The first local time strictly after `after` (default now) that matches the schedule, as UTC;
    None while disabled."""
    if not spec["enabled"]:
        return None
    local_after = (after or datetime.now(timezone.utc)).astimezone()
    hh, mm = map(int, spec["time_of_day"].split(":"))
    for i in range(0, 64):
        day = (local_after + timedelta(days=i)).date()
        if spec["day_of_month"] is not None:
            if day.day != spec["day_of_month"]:
                continue
        elif day.weekday() not in spec["days"]:
            continue
        when = datetime(day.year, day.month, day.day, hh, mm).astimezone()   # naive = local time
        if when > local_after:
            return utc_text(when)
    return None


def _check_when(s: dict[str, Any]) -> None:
    if not isinstance(s["time_of_day"], str) or not _TIME.fullmatch(s["time_of_day"]):
        raise invalid("time_of_day", "must be HH:MM, 00:00 to 23:59")
    dom = s["day_of_month"]
    if dom is not None and (not isinstance(dom, int) or isinstance(dom, bool) or not 1 <= dom <= 28):
        raise invalid("day_of_month", "must be 1 to 28, so every month has it")
    days = s["days"]
    if not isinstance(days, list) or any(not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 6
                                         for d in days):
        raise invalid("days", "each day must be 0 (Monday) to 6 (Sunday)")
    if dom is None and not days:
        raise invalid("days", "choose at least one day or a day of the month")
    if not isinstance(s["enabled"], bool):
        raise invalid("enabled", "must be true or false")
    s["days"] = sorted(set(days))


def _schedulable(u: UtilityDef) -> None:
    if u.start is None:
        raise invalid("utility", f"{u.name} has nothing to run")
    if not u.can_schedule:
        raise ServiceError(ErrorCode.CONFLICT, f"{u.name} is never scheduled; it is run by hand",
                           {"utility": u.key})


def _row_spec(row: sqlite3.Row) -> dict[str, Any]:
    return {"utility": row["utility"], "options": json.loads(row["options"]), "time_of_day": row["time_of_day"],
            "days": json.loads(row["days"]), "day_of_month": row["day_of_month"], "enabled": bool(row["enabled"])}


def _shape(ctx: RequestContext, row: sqlite3.Row, on: frozenset[str]) -> dict[str, Any]:
    u = BY_KEY.get(row["utility"])
    state = None
    if row["last_job_id"] is not None:
        state = runtime.db().query_one("SELECT state FROM Jobs WHERE id = ?", (row["last_job_id"],))[0]
    feature_ok = u is not None and _utilities.feature_on(u, on)
    return {"schedule_id": row["id"], **_row_spec(row), "next_run": row["next_run"] if feature_ok else None,
            "last_run": row["last_run"], "last_job_id": row["last_job_id"], "last_state": state}


def _row(schedule_id: Any) -> sqlite3.Row:
    row = None
    if isinstance(schedule_id, int) and not isinstance(schedule_id, bool):
        row = runtime.db().query_one("SELECT * FROM Schedules WHERE id = ?", (schedule_id,))
    if row is None:
        raise not_found("schedule", schedule_id)
    _utilities.entry(row["utility"])                       # NOT_AVAILABLE while its feature is off
    return row


def list_schedules(ctx: RequestContext, utility: Any, cursor: str | None, page_size: int | None) -> Page[Any]:
    if utility is not None:
        _utilities.entry(utility)
    on = features.enabled_features(runtime.db())
    rows = runtime.db().query("SELECT * FROM Schedules ORDER BY id")
    shown = [_shape(ctx, r, on) for r in rows
             if (utility is None or r["utility"] == utility)
             and r["utility"] in BY_KEY and _utilities.feature_on(BY_KEY[r["utility"]], on)]
    shown.sort(key=lambda s: (s["next_run"] is None, s["next_run"] or "", s["schedule_id"]))
    return _utilities.page(shown, cursor, page_size)


def get_schedule(ctx: RequestContext, schedule_id: Any) -> dict[str, Any]:
    return _shape(ctx, _row(schedule_id), features.enabled_features(runtime.db()))


def create_schedule(ctx: RequestContext, spec: Any) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise invalid("spec", "must be a dictionary")
    unknown = set(spec) - {"utility", *FIELDS}
    if unknown:
        raise invalid(sorted(unknown)[0], "is not part of a schedule")
    u = _utilities.entry(spec.get("utility"))
    _schedulable(u)
    s = {"utility": u.key, "options": _utilities.check_options(u, spec.get("options")),
         "time_of_day": spec.get("time_of_day"), "days": spec.get("days", []),
         "day_of_month": spec.get("day_of_month"), "enabled": spec.get("enabled", True)}
    _check_when(s)

    def write(conn: sqlite3.Connection) -> int:
        sid = int(conn.execute(
            "INSERT INTO Schedules (utility, options, time_of_day, days, day_of_month, enabled, next_run) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (u.key, json.dumps(s["options"]), s["time_of_day"], json.dumps(s["days"]), s["day_of_month"],
             int(s["enabled"]), next_run(s))).lastrowid)
        audit_route.record_change(ctx, conn, "schedule", sid, "schedule", None, s)
        return sid
    return get_schedule(ctx, runtime.db().write(write))


def update_schedule(ctx: RequestContext, schedule_id: Any, changes: Any) -> dict[str, Any]:
    row = _row(schedule_id)
    if not isinstance(changes, dict):
        raise invalid("changes", "must be a dictionary")
    for k in changes:
        if k not in FIELDS:
            raise invalid(k, "cannot be changed")
    old = _row_spec(row)
    u = BY_KEY[old["utility"]]
    new = {**old, **changes}
    if "options" in changes:
        new["options"] = _utilities.check_options(u, changes["options"])
    _check_when(new)
    when_changed = any(new[k] != old[k] for k in ("time_of_day", "days", "day_of_month", "enabled"))

    def write(conn: sqlite3.Connection) -> None:
        if not any(new[k] != old[k] for k in FIELDS):
            return                                          # saved unchanged: nothing recorded
        conn.execute("UPDATE Schedules SET options = ?, time_of_day = ?, days = ?, day_of_month = ?, enabled = ?, "
                     "next_run = ? WHERE id = ?",
                     (json.dumps(new["options"]), new["time_of_day"], json.dumps(new["days"]), new["day_of_month"],
                      int(new["enabled"]), next_run(new) if when_changed else row["next_run"], row["id"]))
        audit_route.record_changes(ctx, conn, [("schedule", row["id"], k, old[k], new[k]) for k in FIELDS])
    runtime.db().write(write)
    return get_schedule(ctx, row["id"])


def delete_schedule(ctx: RequestContext, schedule_id: Any) -> None:
    row = _row(schedule_id)

    def write(conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM Schedules WHERE id = ?", (row["id"],))
        audit_route.record_change(ctx, conn, "schedule", row["id"], "schedule", _row_spec(row), None)
    runtime.db().write(write)
