"""One definition of "a date to check" (CC-068), on the sample library with the real engine.

- Every count agrees: the Needs review window's lists, the sidebar's Needs review lines, the grid's total
  for each line, and the photos the screens count as waiting (the same rule waitingLevel uses), with a
  photo that has two revisions counted once.
- Needs a date is the photos with nothing usable that says when (No idea), never a month-only date whose
  fields agree; a library with the older Needs a date gets the new rules in place.
- A settled photo (accepted at import, its dates agreeing, only the later copy date apart) has no date
  question: no issue, no badge, not in any list, not in the Next issue walk; the evidence stays.
- Accept date sticks: the review status, the counts and the file write (even when the date itself does
  not change), and Correct date for many photos is one call and one Undo.
"""
from __future__ import annotations

import json

import pytest

from core.contracts.context import RequestContext
from core.filters import service as filters
from core.review import service as review
from core.shared import runtime

ALL = {"version": 1, "include_in_review": True, "root": {"type": "group", "negate": False, "items": []}}
LINES = {"Level 2 dates": "quick_review", "Level 3 dates": "needs_review", "Level 4 dates": "problems",
         "Level 5 dates": "no_idea", "Needs a date": "no_idea"}
SETTLED = 10          # a camera photo accepted at import (Level 1, no review row)
MONTH_ONLY = 33       # waits at Quick review: its fields agree on a month


@pytest.fixture
def ctx():
    return RequestContext.new("test")


def _every_photo(ctx) -> list[dict]:
    out, cursor = [], None
    while True:
        page = filters.list_photos(ctx, ALL, cursor=cursor, page_size=1000)
        out += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return out


def _waiting_level(p: dict) -> int | None:
    """screens/src/components/PhotoCell.tsx waitingLevel, the screens' side of the one definition."""
    level = p["date_level"] or 0
    return level if p["stage"] == "archived" and p["review_status"] == "Pending" and 2 <= level <= 5 else None


def _lines(ctx) -> dict[str, dict]:
    return {n["label"]: n for n in filters.list_tree_nodes(ctx, "needs_review", None, page_size=100)["items"]}


def _all_counts(ctx) -> dict[str, tuple]:
    counts = review.get_review_counts(ctx)
    lines = _lines(ctx)
    photos = _every_photo(ctx)
    out = {}
    for label, queue in LINES.items():
        node = lines[label]
        grid = filters.list_photos(ctx, filters.get_node_filter(ctx, node["node_ref"]), page_size=1)["total"]
        level = review_level = {"quick_review": 2, "needs_review": 3, "problems": 4, "no_idea": 5}[queue]
        screens = sum(1 for p in photos if _waiting_level(p) == level)
        out[label] = (counts[queue], node["count"], grid, screens, review_level)
    return out


def _second_revision(pid: int) -> None:
    """The photo gets a revised copy (a turn written into the file): two UniquePhotos rows, one photo."""
    def add(conn):
        old = conn.execute("SELECT file_hash FROM UniquePhotos WHERE photo_id = ?", (pid,)).fetchone()[0]
        conn.execute(
            "INSERT INTO UniquePhotos (file_hash, file_size, file_name, revised_photo, revision_reason, create_datetime, "
            "date_source, date_score, date_level, date_precision, photo_id, root_id, relative_path) "
            "SELECT ?, file_size, file_name, file_hash, 'rotation', create_datetime, date_source, date_score, date_level, "
            "date_precision, photo_id, root_id, relative_path FROM UniquePhotos WHERE file_hash = ?", ("e" * 64, old))
    runtime.db().write(add)


def test_every_count_of_dates_to_check_agrees(lib, ctx):
    _second_revision(MONTH_ONLY)
    for label, (window, sidebar, grid, screens, _) in _all_counts(ctx).items():
        assert window == sidebar == grid == screens, label
    counts = review.get_review_counts(ctx)
    assert (counts["quick_review"], counts["needs_review"], counts["problems"], counts["no_idea"]) == (6, 4, 1, 5)


def test_needs_a_date_is_only_photos_with_nothing_that_says_when(lib, ctx):
    node = _lines(ctx)["Needs a date"]
    ids = {p["photo_id"] for p in filters.list_photos(ctx, filters.get_node_filter(ctx, node["node_ref"]),
                                                      page_size=100)["items"]}
    assert ids == {43, 44, 45, 46, 47}            # No idea: at most a "before" copy date
    assert MONTH_ONLY not in ids                   # its own fields agree on a month: Quick review
    assert _waiting_level(filters.get_photo(ctx, MONTH_ONLY)["summary"]) == 2


def test_an_older_needs_a_date_gets_the_new_rules_in_place(lib, ctx):
    old = {"version": 1, "include_in_review": True, "group_by": [], "sort": [],
           "root": {"type": "group", "negate": False, "items": [
               {"join": "and", "node": {"type": "rule", "kind": "issue", "issues": ["no_date", "partial_date"]}}]}}
    db = runtime.db()
    db.write(lambda c: c.execute("UPDATE SavedQueries SET query_json = ?, description = 'old words' "
                                 "WHERE name = 'Needs a date'", (json.dumps(old),)))
    fid = db.query_one("SELECT id FROM SavedQueries WHERE name = 'Needs a date'")[0]
    assert _lines(ctx)["Needs a date"]["count"] == 5
    row = db.query_one("SELECT id, description, query_json FROM SavedQueries WHERE name = 'Needs a date'")
    assert row["id"] == fid and row["description"] != "old words"
    assert "partial_date" not in row["query_json"]


def test_a_settled_photo_has_no_date_question(lib, ctx):
    db = runtime.db()
    version = db.query_one("SELECT MAX(rules_version) FROM DateEvidence")[0]

    def doubts(conn):
        for kind in ("midnight", "batch_stamped_time"):
            conn.execute("INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) VALUES (?, ?, 'x', "
                         "'2026-01-01T00:00:00Z')", (SETTLED, kind))
        conn.execute("INSERT INTO DateEvidence (photo_id, family, source_label, date_value, precision, role, note, "
                     "rules_version) VALUES (?, 'os', 'File date', '2025-07-06', 'day', 'limit', 'the copy date', ?)",
                     (SETTLED, version))
    db.write(doubts)
    detail = filters.get_photo(ctx, SETTLED)
    assert detail["summary"]["review_status"] is None and detail["summary"]["date_level"] == 1
    assert detail["issues"] == [] and detail["summary"]["has_issue"] is False
    assert _waiting_level(detail["summary"]) is None
    assert review.get_date_review(ctx, SETTLED)["issue"] == "none"
    problems = filters.get_node_filter(ctx, _lines(ctx)["Problems"]["node_ref"])
    assert SETTLED not in {p["photo_id"] for p in filters.list_photos(ctx, problems, page_size=500)["items"]}
    walk, at = [], None
    while (nxt := filters.find_next_issue(ctx, at)) is not None:
        walk.append(nxt["photo_id"])
        at = nxt["photo_id"]
    assert SETTLED not in walk
    # what the scorer noticed is still there for the Date quality filter line
    flagged = {"version": 1, "include_in_review": True, "root": {"type": "group", "negate": False, "items": [
        {"join": "and", "node": {"type": "rule", "kind": "date_flag", "issues": ["midnight"]}}]}}
    assert SETTLED in {p["photo_id"] for p in filters.list_photos(ctx, flagged, page_size=500)["items"]}
    # a waiting photo's date question stays open
    assert "partial_date" in filters.get_photo(ctx, MONTH_ONLY)["issues"]


def test_accept_date_sticks_and_writes_the_date_into_the_file(lib, ctx):
    queued = lib
    before = review.get_review_counts(ctx)
    taken = filters.get_photo(ctx, MONTH_ONLY)["summary"]["taken"]
    assert review.set_taken_date(ctx, [MONTH_ONLY], use_suggestion=True) == {"changed": 1, "failed": []}
    after = filters.get_photo(ctx, MONTH_ONLY)
    assert after["summary"]["review_status"] == "Approved" and _waiting_level(after["summary"]) is None
    assert after["summary"]["taken"]["value"] == taken["value"]           # the same date, now the operator's
    assert after["issues"] == []
    assert review.get_review_counts(ctx)["quick_review"] == before["quick_review"] - 1
    assert _lines(ctx)["Level 2 dates"]["count"] == before["quick_review"] - 1
    assert any(MONTH_ONLY in ids and fields == ["date"] for ids, fields in queued)   # written into the file


def test_correct_date_for_many_photos_is_one_step(lib, ctx):
    picked = [39, 40, 41]
    r = review.set_taken_date(ctx, picked, date={"value": "1987-06-01", "precision": "day"})
    assert r == {"changed": 3, "failed": []}
    for pid in picked:
        assert filters.get_photo(ctx, pid)["summary"]["taken"]["value"] == "1987-06-01"
    assert review.get_review_counts(ctx)["needs_review"] == 1
    assert review.undo_last_decision(RequestContext.new("test"))["changed"] == 3
    assert review.get_review_counts(ctx)["needs_review"] == 4
