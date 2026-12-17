"""The holiday catalogue built from the holidays library (CC-017): dates that move, search, whole calendars and
the first catalogue's keys."""
from __future__ import annotations

from datetime import date

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.filters import _catalogue as cat
from core.filters import service as filters
from core.shared import runtime


@pytest.mark.parametrize("key, year, day", [
    ("US:Thanksgiving Day", 2025, date(2025, 11, 27)),
    ("US:Thanksgiving Day", 2026, date(2026, 11, 26)),
    ("Christian:Easter", 2026, date(2026, 4, 5)),
    ("Christian:Christmas", 2026, date(2026, 12, 25)),
    ("IE:Saint Patrick's Day", 2026, date(2026, 3, 17)),
    ("US:Saint Patrick's Day", 2025, date(2025, 3, 17)),
    ("US:Martin Luther King Jr. Day", 2026, date(2026, 1, 19)),
    ("US:Juneteenth National Independence Day", 2025, date(2025, 6, 19)),
    ("US:Super Bowl Sunday", 2026, date(2026, 2, 8)),
    ("Jewish:Hanukkah", 2025, date(2025, 12, 15)),          # not the tail of 2024's, which runs into January
    ("Islamic:Eid al-Fitr", 2025, date(2025, 3, 30)),
    ("Hindu:Diwali", 2025, date(2025, 11, 19)),
    ("Orthodox:Orthodox Easter", 2025, date(2025, 4, 20)),
    ("Chinese:Lunar New Year", 2026, date(2026, 2, 17)),
    ("GB:Mothering Sunday", 2026, date(2026, 3, 15)),
])
def test_days_that_move_fall_right_every_year(key, year, day):
    assert key in cat.catalogue()
    assert cat.day(key, year) == day


def test_a_year_outside_a_lunar_table_has_no_date():
    assert cat.day("Jewish:Hanukkah", 1900) is None
    assert cat.day("US:Juneteenth National Independence Day", 2000) is None     # a federal holiday since 2021


@pytest.mark.parametrize("text, first", [
    ("Thanksgiving", None), ("United States", "US"), ("Sweden", "SE"), ("Jewish", "Jewish"), ("Hebrew", "Jewish"),
    ("Islamic", "Islamic"), ("Hindu", "Hindu"), ("Diwali", "Hindu"), ("Passover", "Jewish"),
])
def test_search(text, first):
    found = cat.search(text)
    assert found
    if first:
        assert found[0]["calendar"] == first
    if text in ("United States", "Sweden"):
        assert found[0]["country"] == first


def test_search_puts_the_operators_own_countries_first():
    assert cat.search("thanksgiving", {"US"})[0]["key"] == "US:Thanksgiving Day"


def test_every_old_key_still_has_a_holiday():
    for old, new in cat.ALIASES.items():
        assert cat.resolve(old) == new, old


def test_catalogue_covers_the_world():
    cals = {c["calendar"]: c for c in cat.calendar_list()}
    assert sum(c["kind"] == "country" for c in cals.values()) > 200
    assert {"Christian", "Jewish", "Islamic", "Hindu", "Buddhist", "Orthodox"} <= set(cals)
    assert "XNYS" in cals and cals["World"]["name"] == "Everywhere"
    us = {e["name"] for e in cat.entries_of("US")}
    assert {"Martin Luther King Jr. Day", "Washington's Birthday", "Juneteenth National Independence Day",
            "Columbus Day", "Veterans Day"} <= us
    assert not [k for k in cat.catalogue() if "estimated" in k or "substituted" in k]


def test_default_windows():
    assert cat.default_window("Jewish:Hanukkah") == (0, 7, None)                 # all eight days
    assert cat.default_window("US:Christmas Day") == (1, 1, None)                # 24 to 26 December
    assert cat.default_window("SA:Eid al-Fitr Holiday")[1] >= 2                  # the days the library lists


def _dates(ctx, year):
    return {d["label"]: (d["start"], d["end"]) for d in filters.list_holiday_dates(ctx, year)["items"]}


def test_a_new_calendar_starts_with_christmas_new_year_and_easter(engine_db, ctx):
    hols = filters.list_holidays(ctx)["items"]
    assert sorted(h["library_key"] for h in hols) == ["Christian:Christmas", "Christian:Easter", "World:New Year"]
    assert _dates(ctx, 2026)["Easter 2026"] == ("2026-04-03T00:00:00", "2026-04-06T23:59:59")


def test_adding_a_whole_country_and_switching_one_off(engine_db, ctx):
    added = filters.add_calendar_holidays(ctx, "US")["added"]
    names = {h["name"] for h in added}
    assert {"Thanksgiving Day", "Independence Day", "Veterans Day"} <= names
    assert "Groundhog Day" not in names                                          # optional: only when asked
    assert "Groundhog Day" in {h["name"] for h in filters.add_calendar_holidays(ctx, "US", True)["added"]}
    veterans = next(h for h in added if h["name"] == "Veterans Day")
    filters.update_holiday(ctx, veterans["holiday_id"], {"enabled": False})
    assert "Veterans Day 2026" not in _dates(ctx, 2026)
    filters.delete_holiday(ctx, veterans["holiday_id"])
    assert filters.add_holiday_from_library(ctx, "US:Veterans Day")["name"] == "Veterans Day"


def test_religious_holidays_get_their_dates(engine_db, ctx):
    for key in ("Jewish:Hanukkah", "Islamic:Eid al-Fitr", "Hindu:Diwali"):
        filters.add_holiday_from_library(ctx, key)
    d = _dates(ctx, 2025)
    assert d["Hanukkah 2025"] == ("2025-12-15T00:00:00", "2025-12-22T23:59:59")
    assert d["Eid al-Fitr 2025"][0] == "2025-03-30T00:00:00"
    assert d["Diwali 2025"][0] == "2025-11-19T00:00:00"


def test_old_keys_are_moved_to_new_ones(engine_db, ctx):
    filters.list_holidays(ctx)                              # the starter calendar
    runtime.db().write(lambda c: c.execute(
        "INSERT INTO Holidays (name, source, library_key, days_after) VALUES ('Thanksgiving', 'library', "
        "'thanksgiving_us', 3)"))
    hols = {h["name"]: h for h in filters.list_holidays(ctx)["items"]}
    assert hols["Thanksgiving"]["library_key"] == "US:Thanksgiving Day"           # the name the operator had stays
    assert _dates(ctx, 2025)["Thanksgiving 2025"] == ("2025-11-27T00:00:00", "2025-11-30T23:59:59")
    with pytest.raises(ServiceError) as e:
        filters.add_holiday_from_library(ctx, "US:Thanksgiving Day")
    assert e.value.code is ErrorCode.CONFLICT
    assert next(h for h in filters.find_library_holidays(ctx, "thanksgiving")["items"]
                if h["library_key"] == "US:Thanksgiving Day")["in_calendar"]


def test_an_unknown_key_or_calendar(engine_db, ctx):
    for call in (lambda: filters.add_holiday_from_library(ctx, "XX:Nothing"),
                 lambda: filters.add_calendar_holidays(ctx, "XX")):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_FOUND


# --- Holidays on the same days as one already in the calendar --------------------------------

def test_adding_a_country_leaves_out_its_copies_of_the_starter_holidays(engine_db, ctx):
    us = filters.add_calendar_holidays(ctx, "US")
    names = {h["name"] for h in us["added"]}
    same = {s["name"]: s["same_as"] for s in us["same_days"]}
    assert same == {"Christmas Day": "Christmas", "New Year's Day": "New Year"}
    assert "Christmas Day" not in names and "New Year's Day" not in names and "Thanksgiving Day" in names
    assert us["already"] == 0
    calendar = [h["name"] for h in filters.list_holidays(ctx)["items"]]
    assert calendar.count("Christmas") == 1 and "Christmas Day" not in calendar
    with_optional = filters.add_calendar_holidays(ctx, "US", True)
    assert {s["name"]: s["same_as"] for s in with_optional["same_days"]}["Easter Sunday"] == "Easter"


def test_a_second_country_leaves_out_what_the_first_brought(engine_db, ctx):
    filters.add_calendar_holidays(ctx, "US")
    ca = filters.add_calendar_holidays(ctx, "CA", True)      # Canada files Thanksgiving as optional
    same = {s["name"]: s["same_as"] for s in ca["same_days"]}
    assert same["Labor Day"] == "Labor Day" and same["Christmas Day"] == "Christmas"
    assert "Thanksgiving Day" in {h["name"] for h in ca["added"]}      # Canada's is in October: not a copy
    assert "Canada Day" in {h["name"] for h in ca["added"]}


def test_adding_one_copy_says_which_holiday_it_copies(engine_db, ctx):
    with pytest.raises(ServiceError) as e:
        filters.add_holiday_from_library(ctx, "US:Christmas Day")
    assert e.value.code is ErrorCode.CONFLICT
    assert e.value.details["same_as"] == "Christmas"
    assert "Christmas Day falls on the same days as Christmas" in e.value.message


def test_sharing_a_day_by_chance_or_with_an_own_date_is_not_a_copy(engine_db, ctx):
    filters.create_holiday(ctx, {"name": "Mum's birthday", "source": "personal", "month": 7, "day": 4})
    assert filters.add_holiday_from_library(ctx, "US:Independence Day")["name"] == "Independence Day"
    filters.add_holiday_from_library(ctx, "Jewish:Hanukkah")
    # Hanukkah fell on 25 December in 2024 only; Christmas Day is left out for being Christmas, nothing else
    us = filters.add_calendar_holidays(ctx, "US")
    assert [s["same_as"] for s in us["same_days"] if s["name"] == "Christmas Day"] == ["Christmas"]
    assert all(s["same_as"] != "Hanukkah" for s in us["same_days"])
