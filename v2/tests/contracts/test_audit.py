"""Contract tests for C13 Change audit (reads, export, purge, reminder).

Both the stand-in and the real module must pass. Real-module runs write the
same sample entries through core.shared.audit_route: old entries (2019-2021)
on photos 1-3 and album 2, recent ones on photos 1 and 2, and import
2019-06-20_101500 with five files that did not become photos.
"""
from __future__ import annotations

import pytest

from core.audit import service as audit
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.shared import runtime

SESSION = "2019-06-20_101500"


def _code(fn, *args, **kw):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def _finish(ctx, job_id):  # type: ignore[no-untyped-def]
    assert runtime.jobs().wait(job_id) == "succeeded"
    return jobs.get_job(ctx, job_id)["result"]


def test_changes_newest_first_with_full_record(impl, ctx):
    items = audit.list_changes(ctx)["items"]
    assert items and [c["when"] for c in items] == sorted((c["when"] for c in items), reverse=True)
    c = items[0]
    for key in ("change_id", "when", "user_id", "source", "request_id", "target_type", "target_id", "field",
                "old_value", "new_value"):
        assert key in c
    assert audit.get_change(ctx, c["change_id"]) == c
    assert _code(audit.get_change, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_filters(impl, ctx):
    for c in audit.list_changes(ctx, photo_id=1)["items"]:
        assert (c["target_type"], c["target_id"]) == ("photo", "1")
    album = audit.list_changes(ctx, album_id=2)["items"]
    assert album and all(c["target_type"] == "album" for c in album)
    assert all(c["field"] == "rating" for c in audit.list_changes(ctx, field="rating")["items"])
    assert all(c["source"] == "web" for c in audit.list_changes(ctx, source="web")["items"])
    old = audit.list_changes(ctx, date_from="2020-01-01", date_to="2020-12-31")["items"]
    assert old and all(c["when"].startswith("2020") for c in old)


def test_filter_errors(impl, ctx):
    assert _code(audit.list_changes, ctx, photo_id=1, album_id=2) is ErrorCode.INVALID_INPUT
    assert _code(audit.list_changes, ctx, date_from="last year") is ErrorCode.INVALID_INPUT
    assert _code(audit.list_changes, ctx, date_from="2021-01-01", date_to="2020-01-01") is ErrorCode.INVALID_INPUT
    assert _code(audit.list_changes, ctx, source="fax") is ErrorCode.INVALID_INPUT


def test_paging(impl, ctx):
    total = audit.list_changes(ctx, page_size=1000)["items"]
    first = audit.list_changes(ctx, page_size=2)
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = audit.list_changes(ctx, cursor=first["next_cursor"], page_size=1000)
    assert [c["change_id"] for c in first["items"] + second["items"]] == [c["change_id"] for c in total]
    assert _code(audit.list_changes, ctx, cursor="!!bad!!") is ErrorCode.INVALID_INPUT


def test_import_log_only_non_photos(impl, ctx):
    rows = audit.list_import_log(ctx, SESSION)["items"]
    assert rows and {r["outcome"] for r in rows} <= {"duplicate", "filtered", "skipped", "error"}
    dups = audit.list_import_log(ctx, SESSION, outcome="duplicate")["items"]
    assert dups and all(r["outcome"] == "duplicate" for r in dups)
    assert _code(audit.list_import_log, ctx, "no-such-import") is ErrorCode.NOT_FOUND
    assert _code(audit.list_import_log, ctx, SESSION, outcome="kept") is ErrorCode.INVALID_INPUT


def test_purge_needs_export_of_same_cutoff(impl, ctx):
    p = audit.preview_purge_audit(ctx, "2022-01-01")
    assert p["changes"] >= 1 and p["import_log_rows"] >= 1 and p["cutoff"] == "2022-01-01"
    assert _code(audit.start_purge_audit, ctx, "2022-01-01", 999_999) is ErrorCode.PRECONDITION_FAILED
    other = audit.start_export_audit(ctx, "2021-01-01")
    _finish(ctx, other)
    assert _code(audit.start_purge_audit, ctx, "2022-01-01", other) is ErrorCode.PRECONDITION_FAILED
    export = audit.start_export_audit(ctx, "2022-01-01")
    exported = _finish(ctx, export)
    assert exported["changes"] == p["changes"] and exported["file_name"]
    purged = _finish(ctx, audit.start_purge_audit(ctx, "2022-01-01", export))
    assert purged["changes"] == p["changes"]
    assert audit.preview_purge_audit(ctx, "2022-01-01")["changes"] == 0
    assert audit.list_changes(ctx)["items"]                      # newer entries stay


def test_cutoff_must_be_a_past_day(impl, ctx):
    for bad in ("soon", "2999-01-01"):
        assert _code(audit.preview_purge_audit, ctx, bad) is ErrorCode.INVALID_INPUT
        assert _code(audit.start_export_audit, ctx, bad) is ErrorCode.INVALID_INPUT


def test_reminder(impl, ctx):
    r = audit.get_audit_reminder(ctx)
    assert r["years"] == 2 and r["due"] and r["changes"] >= 1
    r = audit.set_audit_reminder_years(ctx, 50)
    assert r["years"] == 50 and not r["due"] and r["changes"] == 0
    for bad in (0, 51, True):
        assert _code(audit.set_audit_reminder_years, ctx, bad) is ErrorCode.INVALID_INPUT
