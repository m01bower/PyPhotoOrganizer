"""Saved filters, filter bar settings, the holiday calendar and viewer tabs, on the real tables."""
from __future__ import annotations

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.filters import service as filters
from core.filters._system import SYSTEM_FILTERS
from core.shared import runtime
from tests.modules.filters import library as lib
from tests.modules.filters.test_engine import build, flt, found, rule


def changes(field=None):
    sql = "SELECT target_type, target_id, field, old_value, new_value FROM ChangeLog"
    rows = runtime.db().query(sql + (" WHERE field = ?" if field else "") + " ORDER BY id", (field,) if field else ())
    return [tuple(r) for r in rows]


def code(call):
    with pytest.raises(ServiceError) as e:
        call()
    return e.value.code


@pytest.fixture
def photos_db(engine_db):
    engine_db.write(build)
    return engine_db


# --- Saved filters ---------------------------------------------------------------------------

def test_a_new_database_gets_the_system_filters_once(engine_db, ctx):
    listed, cursor = [], None
    while True:
        page = filters.list_saved_filters(ctx, cursor=cursor, page_size=5)
        listed += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(listed) == len(SYSTEM_FILTERS) == page["total"] and all(s["is_system"] for s in listed)
    assert [s["name"] for s in listed] == sorted((n for n, _, _ in SYSTEM_FILTERS), key=str.lower)
    filters.create_saved_filter(ctx, "aaa mine", flt(rule("favourite")))
    again = filters.list_saved_filters(ctx, page_size=1000)["items"]
    assert len(again) == len(SYSTEM_FILTERS) + 1 and again[-1]["name"] == "aaa mine"
    assert len(changes("saved_filter")) == len(SYSTEM_FILTERS) + 1
    review = filters.list_tree_nodes(ctx, "needs_review")["items"]
    assert [n["label"] for n in review] == [n for n, _, _ in SYSTEM_FILTERS] and all(n["count"] == 0 for n in review)


def test_create_rename_and_names_ignore_case(photos_db, ctx):
    sf = filters.create_saved_filter(ctx, "  Beach  ", flt(rule("text", text="beach")), "Sunny",
                                     ["year"], [{"field": "rating", "descending": True}])
    assert (sf["name"], sf["description"], sf["group_by"], sf["sort"][0]["field"]) == ("Beach", "Sunny", ["year"], "rating")
    assert code(lambda: filters.create_saved_filter(ctx, "BEACH", flt())) is ErrorCode.CONFLICT
    assert code(lambda: filters.create_saved_filter(ctx, "x" * 101, flt())) is ErrorCode.INVALID_INPUT
    assert code(lambda: filters.create_saved_filter(ctx, "Three", flt(), group_by=["year", "month", "day"])) \
        is ErrorCode.INVALID_INPUT
    before = len(changes())
    saved = filters.update_saved_filter(ctx, sf["filter_id"], name="Beach", filter=sf["filter"], description="Sunny")
    assert saved["job_id"] is None and len(changes()) == before          # nothing changed, nothing recorded
    filters.update_saved_filter(ctx, sf["filter_id"], name="beach days")
    assert changes("name")[-1][3:] == ('"Beach"', '"beach days"')
    assert code(lambda: filters.update_saved_filter(ctx, sf["filter_id"], name="favourites")) is ErrorCode.CONFLICT
    assert filters.get_saved_filter(ctx, sf["filter_id"])["name"] == "beach days"


def test_filters_in_use_preview_and_self_reference(photos_db, ctx):
    # album 3 "Best of Spain" uses filter 1 (favourite) and looks in its parent, album 1 and below
    assert [u["album_id"] for u in filters.list_filter_usage(ctx, 1)["items"]] == [3]
    assert filters.get_saved_filter(ctx, 1)["used_in_count"] == 1
    effect = filters.preview_update_saved_filter(ctx, 1, flt(rule("camera", cameras=["Canon EOS R"])))["items"]
    assert effect == [{"album_id": 3, "path": ["Spain", "Best of Spain"], "join": 1, "leave": 0, "before": 1,
                       "after": 2}]
    e = pytest.raises(ServiceError, filters.delete_saved_filter, ctx, 1)
    assert e.value.code is ErrorCode.CONFLICT and e.value.details["albums"] == [3]
    loop = flt(rule("in_album", album_ids=[1], include_sub_albums=True))
    assert code(lambda: filters.update_saved_filter(ctx, 1, filter=loop)) is ErrorCode.CONFLICT
    other = filters.create_saved_filter(ctx, "Spain album", loop)
    runtime.db().write(lambda c: c.execute("UPDATE Albums SET suggest_filter_id = ? WHERE id = 2",
                                           (other["filter_id"],)))
    assert filters.list_filter_usage(ctx, other["filter_id"])["items"][0]["role"] == "suggestion"


def test_deleting_a_filter_drops_its_shortcut(photos_db, ctx):
    sf = filters.create_saved_filter(ctx, "Mine", flt(rule("red_x")))
    filters.set_filter_bar_shortcuts(ctx, ["rule:tag", f"filter:{sf['filter_id']}"])
    filters.delete_saved_filter(ctx, sf["filter_id"])
    assert filters.get_filter_bar_shortcuts(ctx) == {"shortcuts": ["rule:tag"], "is_default": False}
    assert code(lambda: filters.get_saved_filter(ctx, sf["filter_id"])) is ErrorCode.NOT_FOUND
    assert changes("saved_filter")[-1][4] is None


def test_system_filters_are_locked_but_copy(engine_db, ctx):
    first = filters.list_saved_filters(ctx)["items"][0]
    for call in (lambda: filters.update_saved_filter(ctx, first["filter_id"], description="x"),
                 lambda: filters.delete_saved_filter(ctx, first["filter_id"]),
                 lambda: filters.preview_update_saved_filter(ctx, first["filter_id"], flt())):
        assert code(call) is ErrorCode.CONFLICT
    copy = filters.create_saved_filter_copy(ctx, first["filter_id"], "Mine")
    assert copy["filter"]["include_in_review"] and not copy["is_system"]


# --- Filter bar settings ---------------------------------------------------------------------

def test_shortcuts_and_defaults_are_kept_and_audited(engine_db, ctx):
    assert filters.get_filter_bar_shortcuts(ctx)["is_default"]
    assert code(lambda: filters.set_filter_bar_shortcuts(ctx, ["filter:99"])) is ErrorCode.NOT_FOUND
    filters.set_filter_bar_shortcuts(ctx, ["section:where", "section:whose"])      # whose: CC-005 item 9
    assert filters.get_filter_bar_shortcuts(ctx)["shortcuts"] == ["section:where", "section:whose"]
    assert filters.set_filter_bar_shortcuts(ctx, list(filters.DEFAULT_SHORTCUTS))["is_default"]
    d = filters.set_filter_defaults(ctx, {"default_group_by": ["country", "day"], "immediate_write_limit": 0})
    assert d == {"default_radius_m": 100, "default_holiday_ids": [], "default_group_by": ["country", "day"],
                 "immediate_write_limit": 0}
    for bad in ({"default_radius_m": 0}, {"default_group_by": ["year", "month", "day"]}, {"colour": 1}):
        assert code(lambda: filters.set_filter_defaults(ctx, bad)) is ErrorCode.INVALID_INPUT
    assert code(lambda: filters.set_filter_defaults(ctx, {"default_holiday_ids": [999]})) is ErrorCode.NOT_FOUND
    assert [c[1] for c in changes() if c[0] == "setting"] == ["filter_shortcuts", "filter_shortcuts",
                                                              "filter_defaults"]


# --- Holiday calendar ------------------------------------------------------------------------

def _dates(ctx, year):
    return {d["label"]: (d["start"], d["end"]) for d in filters.list_holiday_dates(ctx, year)["items"]}


def test_library_windows(engine_db, ctx):
    filters.add_holiday_from_library(ctx, "thanksgiving_us")
    d = _dates(ctx, 2024)
    assert d["Christmas 2024"] == ("2024-12-24T00:00:00", "2024-12-26T23:59:59")
    assert d["New Year 2024"] == ("2023-12-31T18:00:00", "2024-01-01T23:59:59")
    assert d["Easter 2024"] == ("2024-03-29T00:00:00", "2024-04-01T23:59:59")
    assert d["Thanksgiving Day 2024"] == ("2024-11-28T00:00:00", "2024-12-01T23:59:59")    # Thursday to Sunday
    assert code(lambda: filters.add_holiday_from_library(ctx, "no_such")) is ErrorCode.NOT_FOUND
    assert code(lambda: filters.list_holiday_dates(ctx, 1700)) is ErrorCode.INVALID_INPUT
    assert filters.find_library_holidays(ctx, "orthodox easter")["items"][0]["library_key"] == "Orthodox:Orthodox Easter"


def test_personal_dates_since_a_year_and_leap_days(photos_db, ctx):
    leap = filters.create_holiday(ctx, {"name": "Leap", "source": "personal", "month": 2, "day": 29,
                                        "since_year": 2020, "name_template": "{name} {year}!"})
    assert "Leap 2019!" not in _dates(ctx, 2019)
    assert _dates(ctx, 2021)["Leap 2021!"][0] == "2021-02-28T00:00:00"
    assert _dates(ctx, 2020)["Leap 2020!"][0] == "2020-02-29T00:00:00"
    stored = runtime.db().query("SELECT year FROM HolidayDates WHERE holiday_id = ? ORDER BY year", (leap["holiday_id"],))
    assert [r[0] for r in stored] == [2020, 2021, 2022]      # archive years 2019 to 2021, the year after, from 2020
    for bad in ({"name": "", "source": "custom", "month": 1, "day": 1},
                {"name": "x", "source": "custom", "month": 4, "day": 31},
                {"name": "x", "source": "library", "month": 1, "day": 1},
                {"name": "x", "source": "custom", "month": 1, "day": 1, "start_time": "25:00"},
                {"name": "x", "source": "custom", "month": 1, "day": 1, "days_after": -1},
                {"name": "x", "source": "custom", "month": 1, "day": 1, "name_template": "fixed"}):
        assert code(lambda: filters.create_holiday(ctx, bad)) is ErrorCode.INVALID_INPUT


def test_changing_a_holiday_moves_its_window(photos_db, ctx):
    trip = filters.create_holiday(ctx, {"name": "Trip", "source": "custom", "month": 3, "day": 9})
    f = flt(rule("holidays", holiday_ids=[trip["holiday_id"]]))
    assert found(ctx, f) == set()
    filters.update_holiday(ctx, trip["holiday_id"], {"days_after": 2})
    assert found(ctx, f) == {1, 2, 9}
    filters.update_holiday(ctx, trip["holiday_id"], {"enabled": False})
    assert found(ctx, f) == set()
    christmas = next(h for h in filters.list_holidays(ctx)["items"] if h["name"] == "Christmas")
    assert code(lambda: filters.update_holiday(ctx, christmas["holiday_id"], {"day": 1})) is ErrorCode.INVALID_INPUT
    before = len(changes())
    filters.update_holiday(ctx, trip["holiday_id"], {"enabled": False})
    assert len(changes()) == before


def test_check_holiday_dates_adds_a_new_year(photos_db, ctx):
    assert filters.check_holiday_dates(ctx) == 0
    photos_db.write(lambda c: lib.add_photo(c, 60, taken="2030-07-01T10:00:00"))
    assert filters.check_holiday_dates(ctx) == 3 * 2          # three holidays, 2030 and 2031
    assert filters.check_holiday_dates(ctx) == 0


def test_deleting_a_holiday_takes_it_out_of_the_defaults(engine_db, ctx):
    h = filters.create_holiday(ctx, {"name": "Day", "source": "custom", "month": 5, "day": 5})
    filters.set_filter_defaults(ctx, {"default_holiday_ids": [h["holiday_id"]]})
    filters.delete_holiday(ctx, h["holiday_id"])
    assert filters.get_filter_defaults(ctx)["default_holiday_ids"] == []
    assert code(lambda: filters.update_holiday(ctx, h["holiday_id"], {"days_after": 1})) is ErrorCode.NOT_FOUND
    for hol in filters.list_holidays(ctx)["items"]:
        filters.delete_holiday(ctx, hol["holiday_id"])
    assert filters.list_holidays(ctx)["items"] == []          # an emptied calendar stays empty


def test_holidays_feature_off(engine_db, ctx):
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = '[]'"))
    for call in (lambda: filters.check_holiday_dates(ctx), lambda: filters.find_library_holidays(ctx, "x"),
                 lambda: filters.list_photo_groups(ctx, None, ["holiday"]),
                 lambda: filters.list_photos(ctx, flt(rule("tag", tag_paths=["x"])))):
        assert code(call) is ErrorCode.NOT_AVAILABLE


# --- Viewer tabs -----------------------------------------------------------------------------

def test_tabs_keep_their_order_per_user(engine_db, ctx):
    a = filters.create_viewer_tab(ctx, {"title": "A"})
    b = filters.create_viewer_tab(ctx, {"title": "B", "filter": flt(rule("favourite")), "group_by": ["year"]})
    c = filters.create_viewer_tab(ctx, {"title": "C"}, position=1)
    assert [t["title"] for t in filters.list_viewer_tabs(ctx)["items"]] == ["A", "C", "B"]
    filters.update_viewer_tab(ctx, a["tab_id"], {"position": 5})
    filters.update_viewer_tab(ctx, b["tab_id"], {"pinned": True, "scroll_anchor": 7, "selection": [7, 8]})
    tabs = filters.list_viewer_tabs(ctx)["items"]
    assert [(t["title"], t["position"]) for t in tabs] == [("B", 1), ("C", 0), ("A", 2)]
    assert tabs[0]["filter"] == flt(rule("favourite")) and tabs[0]["selection"] == [7, 8]
    other = RequestContext.new("test", user_id=2)
    assert filters.list_viewer_tabs(other)["items"] == []
    assert code(lambda: filters.delete_viewer_tab(other, c["tab_id"])) is ErrorCode.NOT_FOUND
    for bad in ({"selection": list(range(10_001))}, {"colour": 1}, {"group_by": ["year", "month", "day"]},
                {"filter": {"version": 2}}):
        assert code(lambda: filters.update_viewer_tab(ctx, c["tab_id"], bad)) is ErrorCode.INVALID_INPUT
    filters.delete_viewer_tab(ctx, c["tab_id"])
    assert [t["position"] for t in filters.list_viewer_tabs(ctx)["items"]] == [0, 1]
