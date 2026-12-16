from __future__ import annotations

import json

import pytest

from core.shared.audit_route import record_change, record_changes


def test_change_is_recorded_with_request_and_values(db, ctx):
    cid = db.write(lambda c: record_change(ctx, c, "photo", 7, "rating", 0, 4))
    row = db.query_one("SELECT * FROM ChangeLog WHERE id = ?", (cid,))
    assert (row["target_type"], row["target_id"], row["field"]) == ("photo", "7", "rating")
    assert json.loads(row["old_value"]) == 0 and json.loads(row["new_value"]) == 4
    assert row["request_id"] == ctx.request_id and row["source"] == "test"


def test_same_value_writes_nothing(db, ctx):
    assert db.write(lambda c: record_change(ctx, c, "photo", 7, "tags", ["a", "b"], ["a", "b"])) is None
    assert db.query_one("SELECT COUNT(*) FROM ChangeLog")[0] == 0


def test_batch_counts_only_changes(db, ctx):
    n = db.write(lambda c: record_changes(ctx, c, [("photo", 1, "rating", 0, 3), ("photo", 2, "rating", 3, 3)]))
    assert n == 1


def test_record_rolls_back_with_the_change(db, ctx):
    def fail(c):
        record_change(ctx, c, "photo", 1, "rating", 0, 5)
        raise RuntimeError("the change failed")
    with pytest.raises(RuntimeError):
        db.write(fail)
    assert db.query_one("SELECT COUNT(*) FROM ChangeLog")[0] == 0
