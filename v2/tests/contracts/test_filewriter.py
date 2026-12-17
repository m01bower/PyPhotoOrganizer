"""Contract tests for C6 Write to files. Both the stand-in and the real module must pass.

Real-module runs build the same sample: photos 1-6 with tag and rating
writes waiting (photo 6's file read-only), 19-20 a date, 42 orientation, 48
(the video) tags.
"""
from __future__ import annotations

import json

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.filewriter import service as fw
from core.jobs import service as jobs
from core.shared import runtime


def _code(fn, *args, **kw):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def _finish(ctx, job_id):  # type: ignore[no-untyped-def]
    assert runtime.jobs().wait(job_id) == "succeeded"
    return jobs.get_job(ctx, job_id)["result"]


def test_pending_summary_and_list_agree(impl, ctx):
    s = fw.get_pending_writes_summary(ctx)
    page = fw.list_pending_writes(ctx)
    assert s["photos"] == page["total"] == len(page["items"]) and s["videos"] >= 1
    assert s["by_kind"]["tags"] >= 1 and s["by_kind"]["date"] >= 1
    assert [p["queued"] for p in page["items"]] == sorted(p["queued"] for p in page["items"])
    first = fw.list_pending_writes(ctx, page_size=2)
    assert len(first["items"]) == 2 and first["next_cursor"]


def test_write_selection_counts_only_pending_and_keeps_failures(impl, ctx):
    before = fw.get_pending_writes_summary(ctx)["photos"]
    result = _finish(ctx, fw.start_write_to_files(ctx, {"kind": "photo_ids", "photo_ids": [1, 2, 6, 30]}))
    assert result["changed"] == 2                                  # 30 had nothing pending
    assert [(f["id"], f["code"]) for f in result["failed"]] == [(6, "EXTERNAL_FAILED")]
    pending = [p["photo_id"] for p in fw.list_pending_writes(ctx, page_size=1000)["items"]]
    assert 1 not in pending and 6 in pending
    assert fw.get_pending_writes_summary(ctx)["photos"] == before - 2


def test_write_all_pending_and_log(impl, ctx):
    p = fw.preview_write_to_files(ctx, {"kind": "pending"})
    assert p["files"] == fw.get_pending_writes_summary(ctx)["photos"] and p["videos"] >= 1
    job_id = fw.start_write_to_files(ctx, {"kind": "pending"})
    result = _finish(ctx, job_id)
    assert result["changed"] == p["files"] - 1
    assert fw.get_pending_writes_summary(ctx)["photos"] == 1       # only the read-only file is left
    run = next(r for r in fw.list_write_runs(ctx)["items"] if r["job_id"] == job_id)
    assert run["state"] == "succeeded" and run["files_written"] == p["files"] - 1 and run["errors"] == 1
    errors = fw.list_write_errors(ctx, job_id)["items"]
    assert [e["photo_id"] for e in errors] == [6] and errors[0]["reason"]


def test_scope_rules(impl, ctx):
    assert _code(fw.start_write_to_files, ctx, {"kind": "everything"}) is ErrorCode.INVALID_INPUT
    assert _code(fw.start_write_to_files, ctx, {"kind": "photo_ids", "photo_ids": []}) is ErrorCode.INVALID_INPUT
    assert _code(fw.preview_write_to_files, ctx, {"kind": "filter_id"}) is ErrorCode.INVALID_INPUT
    assert _code(fw.start_write_to_files, ctx, {"kind": "filter_id", "filter_id": 999}) is ErrorCode.NOT_FOUND
    assert fw.preview_write_to_files(ctx, {"kind": "filter_id", "filter_id": 1})["files"] >= 0


def test_write_needs_feature(impl, ctx):
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = ? WHERE id = 1",
                                           (json.dumps(["tags", "ratings_labels"]),)))
    assert _code(fw.start_write_to_files, ctx, {"kind": "pending"}) is ErrorCode.NOT_AVAILABLE
    assert _code(fw.preview_write_to_files, ctx, {"kind": "pending"}) is ErrorCode.NOT_AVAILABLE
    assert fw.get_pending_writes_summary(ctx)["photos"] > 0       # changes stay pending


def test_write_errors_for_unknown_job(impl, ctx):
    assert _code(fw.list_write_errors, ctx, 999_999) is ErrorCode.NOT_FOUND
