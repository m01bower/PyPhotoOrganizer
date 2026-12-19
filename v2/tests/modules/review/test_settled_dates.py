"""A date decision settles the photo's date questions (CC-065): old photos dated only by a year or a
month and year from their folder or file name.

- Use the suggested dates on many photos gives each its own suggestion (a time, a month or a year), skips
  the photos with none (or only a "before" limit) by name, clears the date questions of the photos it
  dated, and is one Undo step that puts back the dates and the questions.
- A year-only date found (the folder name) chosen for one photo is its taken date at year precision, filed
  in YYYY/00/00, and reads back the same every time.
"""
from __future__ import annotations

import pytest

from core.contracts.context import RequestContext
from core.filters import service as filters
from core.review import _state
from core.review import service as review
from core.shared import runtime

DATE_KINDS = {"no_date", "partial_date", "dates_disagree", "before_1900", "midnight", "lone_date",
              "batch_stamped_time", "sidecar_date_from_modified", "unset_clock", "impossible_date", "outlier"}


@pytest.fixture
def ctx():
    return RequestContext.new("test")


def _issues(pid: int) -> dict[str, str | None]:
    return {r["issue"]: r["detail"] for r in runtime.db().query(
        "SELECT issue, detail FROM PhotoIssues WHERE photo_id = ?", (pid,))}


def _taken(ctx, pid: int):
    return filters.get_photo(ctx, pid)["summary"]["taken"]


def test_bulk_suggestions_give_each_photo_its_own_date_and_skip_the_ones_with_none(lib, ctx):
    # 20: a full time; 33: a month (an old print stamped 1 August, so "impossible" too); 39: a year only;
    # 43: only a "before" limit; 44 and 45: nothing at all
    runtime.db().write(lambda c: c.execute(
        "INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) "
        "VALUES (33, 'impossible_date', 'a camera date before the digital era', '2026-01-01T00:00:00Z')"))
    picked = [20, 33, 39, 43, 44, 45]
    before = {pid: _issues(pid) for pid in picked}
    taken_before = {pid: _taken(ctx, pid) for pid in picked}

    r = review.set_taken_date(ctx, picked, use_suggestion=True)

    assert r["changed"] == 3
    assert sorted((f["id"], f["code"]) for f in r["failed"]) == [(43, "CONFLICT"), (44, "CONFLICT"), (45, "CONFLICT")]
    assert {f["id"]: f["reason"] for f in r["failed"]}[44] == "there is no suggested date"
    assert _taken(ctx, 20) == {"value": "2022-05-02T09:01:00", "precision": "time", "source": "operator"}
    assert _taken(ctx, 33) == {"value": "1987-08", "precision": "month", "source": "operator"}
    assert _taken(ctx, 39) == {"value": "1987", "precision": "year", "source": "operator"}
    for pid in (20, 33, 39):
        assert not set(_issues(pid)) & DATE_KINDS, pid           # its date questions are answered
        assert review.get_date_review(ctx, pid)["issue"] == "none"
    assert set(_issues(20)) == {"similar_stack"}                 # other modules' issues stay
    for pid in (43, 44, 45):                                    # skipped: left exactly as they were
        assert _issues(pid) == before[pid] and _taken(ctx, pid) == taken_before[pid]
    assert sorted(int(r["target_id"]) for r in runtime.db().query(
        "SELECT target_id FROM ChangeLog WHERE request_id = ? AND field = 'date_decision'",
        (ctx.request_id,))) == [20, 33, 39]                     # one request: one Undo step

    # one Undo step puts back every date and every question, with its detail
    assert review.undo_last_decision(RequestContext.new("test"))["changed"] == 3
    for pid in picked:
        assert _issues(pid) == before[pid], pid
        assert _taken(ctx, pid) == taken_before[pid], pid


def test_a_year_only_date_found_in_the_folder_name_is_kept_and_reads_back(lib, ctx):
    db = runtime.db()
    version = db.query_one("SELECT rules_version FROM DateEvidence LIMIT 1")[0]
    db.write(lambda c: c.execute(
        "INSERT INTO DateEvidence (photo_id, family, source_label, date_value, precision, role, rules_version) "
        "VALUES (35, 'folder', 'Folder name', '1967', 'year', 'candidate', ?)", (version,)))
    answer = next(a for a in review.get_date_review(ctx, 35)["answers"] if a["date"]["value"] == "1967")
    assert answer["date"]["precision"] == "year" and not answer["is_suggestion"]

    r = review.set_taken_date(ctx, [35], evidence_id=answer["evidence_id"])

    assert r == {"changed": 1, "failed": []}
    for _ in range(2):                                          # another photo looked at, then back
        assert _taken(ctx, 35) == {"value": "1967", "precision": "year", "source": "operator"}
        filters.get_photo(ctx, 36)
        d = review.get_date_review(ctx, 35)
        assert (d["issue"], d["review_status"], d["last_decision"]["kind"]) == ("none", "Approved", "evidence")
    assert "partial_date" not in _issues(35)
    u = db.query_one("SELECT relative_path, date_precision, date_score, date_level FROM UniquePhotos "
                     "WHERE photo_id = 35 ORDER BY rowid DESC LIMIT 1")
    assert u["relative_path"].startswith("1967/00/00/")
    assert (u["date_precision"], u["date_score"], u["date_level"]) == ("year", 89, 2)
    # Accept date afterwards keeps the operator's year; it never goes back to the scorer's 1987-08
    assert review.set_taken_date(ctx, [35], use_suggestion=True) == {"changed": 0, "failed": []}
    assert _taken(ctx, 35)["value"] == "1967"


def test_questions_left_on_photos_settled_before_are_cleared(lib, ctx):
    review.set_taken_date(ctx, [39], date={"value": "1960", "precision": "year"})
    db = runtime.db()
    db.write(lambda c: c.execute(
        "INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) "
        "VALUES (39, 'partial_date', 'only the year is known', '2026-01-01T00:00:00Z')"))
    assert db.write(_state.clear_settled_issues) == 1
    assert "partial_date" not in _issues(39)
    assert "partial_date" in _issues(40)                         # still waiting: its question stays
