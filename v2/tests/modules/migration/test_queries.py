"""2.x saved searches into 3.0 filter rules (core/migration/_queries.py)."""
from __future__ import annotations

import json

from core.migration import _queries

ARCHIVE = ["/photos/Archive", "/photos/Videos"]


def rules(query: dict) -> list[dict]:
    f, why = _queries.convert(json.dumps(query), ARCHIVE)
    assert why == "" and f is not None, why
    return [i["node"] for i in f["root"]["items"]]


def test_dates_folders_and_review_states_convert():
    assert rules({"creation_date_from": "2019-06-01", "creation_date_to": "2019-08-31"}) == [
        {"type": "rule", "kind": "date_window", "ranges": [{"start": "2019-06-01", "end": "2019-08-31"}]}]
    assert rules({"folder_path": "/photos/Archive/2019/02"})[0]["ranges"] == [{"start": "2019-02-01",
                                                                             "end": "2019-02-28"}]
    assert rules({"folder_path": "/photos/Videos/2020"})[0]["ranges"] == [{"start": "2020-01-01", "end": "2020-12-31"}]
    assert rules({"has_unreliable_date": True, "has_corrected_date": False})[0]["statuses"] == ["Pending"]
    assert rules({"needs_reorganization": True})[0]["statuses"] == ["Corrected"]
    assert rules({"has_unreliable_date": True, "version_filter": "current"})[0]["statuses"] == \
        ["Pending", "Corrected", "Reorganized"]
    f, _ = _queries.convert(json.dumps({"has_unreliable_date": True}), ARCHIVE)
    assert f["include_in_review"] is True and f["version"] == 1


def test_what_does_not_map_is_named_in_plain_words():
    for query, words in [({"search_text": "beach"}, "file names"), ({"filename_pattern": "IMG"}, "file names"),
                         ({"hide_videos": True, "creation_date_from": "2019-01-01"}, "videos"),
                         ({"import_date_from": "2024-01-01"}, "imported"), ({}, "every photo"),
                         ({"version_filter": "all"}, "earlier versions"),
                         ({"folder_path": "/elsewhere/Trip"}, "not a year, month or day"),
                         ({"folder_path": "/photos/Archive/2019/13"}, "not a year, month or day"),
                         ({"creation_date_from": "June"}, "dates cannot be read"),
                         ({"colour": "red"}, "colour")]:
        f, why = _queries.convert(json.dumps(query), ARCHIVE)
        assert f is None and words in why, (query, why)
    assert _queries.convert("not json", ARCHIVE) == (None, "its saved search cannot be read")


def test_names_stay_unique_ignoring_case():
    assert _queries.smart_name("Summer", {"winter"}) == "Summer"
    assert _queries.smart_name("Summer", {"summer"}) == "Summer (smart)"
    assert _queries.smart_name("Summer", {"summer", "summer (smart)"}) == "Summer (smart 2)"
    assert _queries.builtin({"name": "All Photos", "is_system": 1})
    assert not _queries.builtin({"name": "All Photos", "is_system": 0})
