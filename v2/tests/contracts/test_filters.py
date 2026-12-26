"""Contract tests for C8 Filter bar and saved filters. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.filters import service as filters
from core.shared import runtime
from core.filters._system import SYSTEM_FILTERS

# The sample library: photos 1-18 Tuscany (14-16 June 2019; favourites 4 and 10), 19-32 Venice
# (May 2022; red X on 24 and 25), 33-38 scans dated only August 1987 and 39-42 only 1987 (both still
# in review), 43-47 undated (in review), 48 a video from 15 June 2019 in Siena.
# Saved filters: 1 "Needs a date" and the rest of the shipped system filters. Smart albums own their
# rules (CC-018), so a saved filter is used only as an album's suggestion filter.

VENICE = {"type": "rule", "kind": "gps_area", "area": {"shape": "place", "place_level": "city", "place_name": "Venice"}}


def rule(kind, **kw):
    return {"type": "rule", "kind": kind, **kw}


def group(*nodes, joins=None, negate=False):
    joins = joins or ["and"] * len(nodes)
    return {"type": "group", "negate": negate, "items": [{"join": j, "node": n} for j, n in zip(joins, nodes)]}


def flt(root, include_in_review=False):
    return {"version": filters.FILTER_VERSION, "root": root, "include_in_review": include_in_review}


def ids(page):
    return sorted(p["photo_id"] for p in page["items"])


def test_photos_in_review_are_left_out_unless_asked(impl, ctx):
    # 15 photos (33-47) and photo 20 are Pending in review; 8 photos (9101-9106, 9201-9202) wait for approval
    default = filters.list_photos(ctx)
    assert default["total"] == 32 and 33 not in ids(default) and 20 not in ids(default)
    everything = filters.list_photos(ctx, flt(group(), include_in_review=True))
    assert everything["total"] == 48 + 8 and {20, 33, 9101, 9106} <= set(ids(everything))
    first = filters.list_photos(ctx, page_size=10)
    second = filters.list_photos(ctx, cursor=first["next_cursor"], page_size=10)
    assert len(first["items"]) == 10 and first["next_cursor"] and not set(ids(first)) & set(ids(second))


def test_what_a_filter_leaves_out_for_review_is_counted(impl, ctx):      # CC-091
    """A search found 17 of 40 photos and did not say that 23 were in Needs review."""
    for f in (None, flt(group(rule("years", years=[2022]))), flt(group(rule("favourite"), negate=True))):
        left = filters.get_review_counts(ctx, f)
        with_them = {**(f or flt(group())), "include_in_review": True}
        assert left["in_review"] + left["waiting"] == \
            filters.list_photos(ctx, with_them)["total"] - filters.list_photos(ctx, f)["total"]
        assert filters.get_review_counts(ctx, with_them) == {"in_review": 0, "waiting": 0}
    assert filters.get_review_counts(ctx) == {"in_review": 16, "waiting": 8}


def test_and_binds_tighter_than_or(impl, ctx):
    # favourite OR (2022 AND red X); left to right would give only 24 and 25
    f = flt(group(rule("favourite"), rule("years", years=[2022]), rule("red_x"), joins=["and", "or", "and"]))
    assert ids(filters.list_photos(ctx, f)) == [4, 10, 24, 25]
    # brackets make the other reading explicit
    f = flt(group(group(rule("favourite"), rule("years", years=[2022]), joins=["and", "or"]), rule("red_x")))
    assert ids(filters.list_photos(ctx, f)) == [24, 25]


def test_negated_group_and_several_values_match_any(impl, ctx):
    f = flt(group(group(rule("years", years=[2019]), negate=True)))
    assert filters.list_photos(ctx, f)["total"] == 13          # photo 20 (2022) is in review
    f = flt(group(rule("gps_area", area={"shape": "place", "place_level": "city", "place_name": "Venice"},
                       negate=True), rule("years", years=[2019, 2022])))
    assert filters.list_photos(ctx, f)["total"] == 19


def test_partial_dates_do_not_match_a_narrower_window(impl, ctx):
    def count(start, end):
        f = flt(group(rule("date_window", ranges=[{"start": start, "end": end}])), include_in_review=True)
        return filters.list_photos(ctx, f)["total"]
    assert count("1987-08-10", "1987-08-20") == 0
    assert count("1987-08-01", "1987-08-31") == 6
    assert count("1987-01-01", None) == 10 + 19 + 14 + 7          # and 7 dated photos waiting for approval
    assert count("2019-06-15", "2019-06-15") == 7


def test_bad_filter_is_invalid_input(impl, ctx):
    for bad in (flt(group(rule("weather"))), flt(group(rule("rating", number_ranges=[{"min": 7, "max": None}]))),
                {"version": 99, "root": group(), "include_in_review": False},
                flt(group(rule("date_window", ranges=[{"start": "2020-01-01", "end": "2019-01-01"}])))):
        with pytest.raises(ServiceError) as e:
            filters.list_photos(ctx, bad)
        assert e.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(ServiceError) as e:
        filters.list_photos(ctx, group_keys=["2019"])
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_grouping_counts_and_missing_group_last(impl, ctx):
    everything = flt(group(), include_in_review=True)
    result = filters.list_photo_groups(ctx, everything, ["year"])
    keys = [g["keys"] for g in result["groups"]["items"]]
    assert keys == [["1987"], ["1998"], ["2019"], ["2022"], ["2024"], ["none"]] and result["photo_count"] == 56
    months = filters.list_photo_groups(ctx, everything, ["year", "month"], newest_first=True)["groups"]["items"]
    assert months[0]["keys"] == ["2024"] and months[1]["level"] == 2
    assert any(g["label"] == "1987, month not known" for g in months)
    picked = filters.list_group_photo_ids(ctx, everything, ["year"], [["2019"]])
    assert picked["total"] == 19
    in_group = filters.list_photos(ctx, everything, group_by=["year", "month"], group_keys=["1987", "1987-08"])
    assert in_group["total"] == 6
    with pytest.raises(ServiceError) as e:
        filters.list_photo_groups(ctx, None, ["year", "month", "day", "city"])
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_all_photos_includes_photos_in_review(impl, ctx):
    # CC-010: the All photos node shows photos whose dates still wait in Needs review (33, 20), with their levels
    node = filters.get_node_filter(ctx, "library:all")
    assert node["include_in_review"] is True and not node["root"]["items"]
    shown = filters.list_photos(ctx, node, page_size=500)
    assert {20, 33} <= set(ids(shown))


def test_recent_imports_include_photos_in_review(impl, ctx):
    # CC-015: Recent imports and each import session show every photo the import brought in, those whose
    # dates still wait in Needs review too, and each node's count is the photos its filter shows
    recent = filters.get_node_filter(ctx, "library:recent")
    assert recent["include_in_review"] is True
    for node in filters.list_tree_nodes(ctx, "library", "library:recent")["items"]:
        f = filters.get_node_filter(ctx, node["node_ref"])
        assert f["include_in_review"] is True
        assert node["count"] == filters.list_photos(ctx, f, page_size=1)["total"]


def test_day_groups_name_their_place(impl, ctx):
    # CC-009: a day heading carries the city most of its photos were taken in; other levels have none
    days = filters.list_photo_groups(ctx, flt(group(rule("years", years=[2019]))), ["year", "day"])["groups"]["items"]
    june = [g for g in days if g["level"] == 2]
    assert june and all(isinstance(g.get("place"), str) and g["place"] for g in june)
    assert all(g.get("place") is None for g in days if g["level"] == 1)


def test_get_photo_and_preview(impl, ctx):
    d = filters.get_photo(ctx, 33)
    assert d["summary"]["photo_id"] == 33 and "partial_date" in d["issues"] and "Family" in d["tags"]
    assert 2 in filters.get_photo(ctx, 1)["albums"]
    with pytest.raises(ServiceError) as e:
        filters.get_photo(ctx, 999_999)
    assert e.value.code is ErrorCode.NOT_FOUND
    p = filters.preview_filter(ctx, flt(group(rule("favourite"))))
    assert p["count"] == 2 and "Favourite" in p["description"]


def test_saved_filters_system_locked_and_in_use(impl, ctx):
    from core.albums import service as albums
    listed = filters.list_saved_filters(ctx)["items"]
    system = [s["is_system"] for s in listed]
    assert system == sorted(system, reverse=True) and system.count(True) == len(SYSTEM_FILTERS)    # the shipped system filters first
    assert all(s["is_system"] for s in listed)                     # the sample has no operator filters (CC-020)
    venice = filters.create_saved_filter(ctx, "Venice", flt(group(VENICE)))
    albums.update_album(ctx, 2, {"suggest_filter_id": venice["filter_id"]})
    for call in (lambda: filters.update_saved_filter(ctx, 1, name="Mine"), lambda: filters.delete_saved_filter(ctx, 1),
                 lambda: filters.delete_saved_filter(ctx, venice["filter_id"])):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.CONFLICT
    with pytest.raises(ServiceError) as e:
        filters.delete_saved_filter(ctx, venice["filter_id"])
    assert e.value.details["albums"] == [2]
    usage = filters.list_filter_usage(ctx, venice["filter_id"])["items"]
    assert [(u["album_id"], u["role"]) for u in usage] == [(2, "suggestion")]
    copy = filters.create_saved_filter_copy(ctx, 1, "Import problems")
    assert not copy["is_system"] and copy["filter"] == filters.get_saved_filter(ctx, 1)["filter"]
    with pytest.raises(ServiceError) as e:
        filters.create_saved_filter(ctx, "import problems", copy["filter"])
    assert e.value.code is ErrorCode.CONFLICT
    filters.delete_saved_filter(ctx, copy["filter_id"])
    with pytest.raises(ServiceError) as e:
        filters.get_saved_filter(ctx, copy["filter_id"])
    assert e.value.code is ErrorCode.NOT_FOUND


def test_changing_a_saved_filter_never_changes_an_album(impl, ctx):
    from core.albums import service as albums
    venice = filters.create_saved_filter(ctx, "Venice", flt(group(VENICE)))
    venice_red = flt(group(VENICE, rule("red_x")))
    assert filters.preview_update_saved_filter(ctx, venice["filter_id"], venice_red)["items"] == []
    saved = filters.update_saved_filter(ctx, venice["filter_id"], filter=venice_red)
    assert saved["job_id"] is None and saved["saved_filter"]["filter"]["root"]["items"][1]["node"]["kind"] == "red_x"
    assert albums.get_album(ctx, 3)["photo_count"] == 13           # Venice 2022 keeps its own rules


def test_plain_words_search(impl, ctx):
    found = filters.find_photos(ctx, "Italy 2019 sunset")
    assert [c["label"] for c in found["chips"]] == ["Place: Italy", "Taken in 2019", "Anywhere: sunset"]
    assert found["photos"]["total"] == 0
    assert filters.find_photos(ctx, "venice")["photos"]["total"] == 13     # 14, less photo 20 in review
    s = filters.find_search_suggestions(ctx, "ven")["items"]
    assert any(x["label"] == "Place: Venice" and x["count"] == 13 for x in s)
    filters.create_saved_filter(ctx, "Venice canals", flt(group(VENICE)))
    s = filters.find_search_suggestions(ctx, "ven")["items"]
    assert not any(x["kind"] == "saved_filter" for x in s)          # only system filters are suggested
    with pytest.raises(ServiceError) as e:
        filters.find_photos(ctx, "  ")
    assert e.value.code is ErrorCode.INVALID_INPUT


@pytest.mark.parametrize("typed, chip", [
    ("eos", "Camera: EOS 80D"), ("canon", "Camera: EOS 80D"), ("iphone", "Camera: iPhone 13"), ("2022", "Taken in 2022"),
    ("May 2022", "Taken in May 2022"), ("2022 may", "Taken in May 2022"), ("venice", "Place: Venice"),
    ("ven", "Anywhere: ven"), ("2022-05-02-09", "Anywhere: 2022-05-02-09")])
def test_enter_finds_what_the_first_suggestion_says(impl, ctx, typed, chip):
    """CC-090: the search box and its list agree; a part of a name, a month with a year and a file name are found."""
    found = filters.find_photos(ctx, typed)
    label = lambda x: x["label"].replace("Canon EOS", "EOS")  # noqa: E731 - the stand-in's camera has its maker's name
    assert [label(c) for c in found["chips"]] == [chip]
    assert found["photos"]["total"] > 0
    first = filters.find_search_suggestions(ctx, typed)["items"][0]
    assert (label(first), first["count"]) == (chip, found["photos"]["total"])
    assert filters.list_photos(ctx, flt(group(first["rule"])))["total"] == first["count"]


def test_a_month_and_a_part_of_a_camera_join(impl, ctx):
    both = filters.find_photos(ctx, "May 2022, iphone")
    assert [c["label"] for c in both["chips"]] == ["Taken in May 2022", "Camera: iPhone 13"]
    assert both["photos"]["total"] == 13
    assert filters.find_photos(ctx, "June 2019 iphone")["photos"]["total"] == 0


def test_sidebar_trees_and_node_filters(impl, ctx):
    years = filters.list_tree_nodes(ctx, "archive_folders")["items"]
    assert [n["label"] for n in years] == ["2019", "2022"]
    months = filters.list_tree_nodes(ctx, "archive_folders", years[0]["node_ref"])["items"]
    assert months[0]["label"] == "June" and months[0]["count"] == 19
    italy = filters.list_tree_nodes(ctx, "places")["items"][0]
    assert italy["label"] == "Italy" and italy["count"] == 32 and italy["has_children"]
    f = filters.get_node_filter(ctx, italy["node_ref"])
    assert filters.list_photos(ctx, f)["total"] == italy["count"]
    review = filters.list_tree_nodes(ctx, "needs_review")["items"]
    # CC-068: Needs a date is the photos waiting in review with nothing that says when (No idea: 43-47), not every
    # month or year date, and not the photos still waiting for import approval
    assert review[0]["label"] == "Needs a date" and review[0]["count"] == 5
    with pytest.raises(ServiceError) as e:
        filters.list_tree_nodes(ctx, "places", "date:2019")
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_filter_bar_shortcuts_and_defaults(impl, ctx):
    bar = filters.get_filter_bar_shortcuts(ctx)
    assert bar == {"shortcuts": filters.DEFAULT_SHORTCUTS, "is_default": True}
    bar = filters.set_filter_bar_shortcuts(ctx, ["section:marks", "rule:tag", "filter:1"])
    assert bar["shortcuts"][2] == "filter:1" and not bar["is_default"]
    bar = filters.set_filter_bar_shortcuts(ctx, ["section:whose", "rule:owner"])       # CC-005 item 9
    assert bar["shortcuts"] == ["section:whose", "rule:owner"]
    for bad in (["rule:weather"], ["section:marks", "section:marks"], ["section:who"]):
        with pytest.raises(ServiceError) as e:
            filters.set_filter_bar_shortcuts(ctx, bad)
        assert e.value.code is ErrorCode.INVALID_INPUT
    assert filters.set_filter_bar_shortcuts(ctx, None)["is_default"]
    assert filters.get_filter_defaults(ctx)["default_group_by"] == ["day"]     # CC-016: the boards' By day
    d = filters.set_filter_defaults(ctx, {"default_radius_m": 250})
    assert d["default_radius_m"] == 250 and d["immediate_write_limit"] == 200
    assert filters.set_filter_defaults(ctx, {"default_group_by": []})["default_group_by"] == []   # chosen: kept
    assert filters.get_filter_defaults(ctx)["default_group_by"] == []
    with pytest.raises(ServiceError) as e:
        filters.set_filter_defaults(ctx, {"immediate_write_limit": -1})
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_holidays_calendar_and_rule(impl, ctx):
    found = filters.find_library_holidays(ctx, "sweden")["items"]
    assert "SE:Midsummer Eve" in [h["library_key"] for h in found]          # CC-017: "<calendar>:<name>" keys
    assert all(h["country"] == "SE" for h in found)
    h = filters.add_holiday_from_library(ctx, "SE:Midsummer Eve")
    assert h["library_key"] == "SE:Midsummer Eve" and h["days_after"] == 1
    for key in ("SE:Midsummer Eve", "midsommar_se"):                       # the first catalogue's key still works
        with pytest.raises(ServiceError) as e:
            filters.add_holiday_from_library(ctx, key)
        assert e.value.code is ErrorCode.CONFLICT
    birthday = filters.create_holiday(ctx, {"name": "Anna's birthday", "source": "personal", "month": 6, "day": 15})
    f = flt(group(rule("holidays", holiday_ids=[birthday["holiday_id"]])))
    assert filters.list_photos(ctx, f)["total"] == 7
    dates = {d["label"]: d for d in filters.list_holiday_dates(ctx, 2019)["items"]}
    assert dates["Christmas 2019"]["start"].startswith("2019-12-24") and "Anna's birthday 2019" in dates
    assert filters.check_holiday_dates(ctx) == 0
    saved = filters.create_saved_filter(ctx, "Birthdays", f)
    with pytest.raises(ServiceError) as e:
        filters.delete_holiday(ctx, birthday["holiday_id"])
    assert e.value.code is ErrorCode.CONFLICT and e.value.details["filters"] == [saved["filter_id"]]
    from core.albums import service as albums
    filters.delete_saved_filter(ctx, saved["filter_id"])
    albums.create_album_from_filter(ctx, "Birthday photos", f, None)        # a smart album's rules count too
    with pytest.raises(ServiceError) as e:
        filters.delete_holiday(ctx, birthday["holiday_id"])
    assert e.value.code is ErrorCode.CONFLICT and e.value.details == {"filters": [], "albums": ["Birthday photos"]}
    filters.delete_holiday(ctx, h["holiday_id"])
    with pytest.raises(ServiceError) as e:
        filters.create_holiday(ctx, {"name": "Bad", "source": "custom", "month": 2, "day": 30})
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_holiday_calendars_and_adding_a_whole_calendar(impl, ctx):
    """CC-017: the catalogue's calendars, and every holiday of one added at once."""
    cals = filters.list_holiday_calendars(ctx, page_size=1000)["items"]
    by = {c["calendar"]: c for c in cals}
    assert cals[0]["calendar"] == "World" and by["US"]["name"] == "United States" and by["US"]["kind"] == "country"
    assert by["Jewish"]["kind"] == "religion" and by["Christian"]["in_calendar"] == 2      # Christmas and Easter
    assert "Jewish:Hanukkah" in [h["library_key"] for h in filters.find_library_holidays(ctx, "hebrew")["items"]]
    us = filters.add_calendar_holidays(ctx, "US")
    keys = [h["library_key"] for h in us["added"]]
    assert "US:Thanksgiving Day" in keys and us["already"] == 0
    # the calendar's Christmas falls on the same days: the United States' Christmas Day is left out, and said so
    assert {"library_key": "US:Christmas Day", "name": "Christmas Day", "same_as": "Christmas"} in us["same_days"]
    assert "US:Christmas Day" not in keys
    with pytest.raises(ServiceError) as e:
        filters.add_holiday_from_library(ctx, "US:Christmas Day")
    assert e.value.code is ErrorCode.CONFLICT and e.value.details["same_as"] == "Christmas"
    thanksgiving = next(h for h in us["added"] if h["library_key"] == "US:Thanksgiving Day")
    assert (thanksgiving["country"], thanksgiving["days_after"]) == ("US", 3)
    again = filters.add_calendar_holidays(ctx, "US")
    assert again["added"] == [] and again["already"] == len(keys) and again["same_days"] == us["same_days"]
    after = {c["calendar"]: c for c in filters.list_holiday_calendars(ctx, page_size=1000)["items"]}
    assert after["US"]["in_calendar"] == len(keys)
    dates = {d["label"] for d in filters.list_holiday_dates(ctx, 2021)["items"]}
    assert "Thanksgiving Day 2021" in dates
    for bad, why in (("Narnia", ErrorCode.NOT_FOUND), (None, ErrorCode.NOT_FOUND)):
        with pytest.raises(ServiceError) as e:
            filters.add_calendar_holidays(ctx, bad)
        assert e.value.code is why
    with pytest.raises(ServiceError) as e:
        filters.add_calendar_holidays(ctx, "US", "yes")
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_holidays_feature_off(impl, ctx):
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = ?", ('["tags"]',)))
    for call in (lambda: filters.list_holidays(ctx), lambda: filters.list_holiday_calendars(ctx),
                 lambda: filters.add_calendar_holidays(ctx, "US")):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_AVAILABLE
    with pytest.raises(ServiceError) as e:
        filters.list_photos(ctx, flt(group(rule("holidays", holiday_ids=[1]))))
    assert e.value.code is ErrorCode.NOT_AVAILABLE


def test_viewer_tabs_are_kept_in_order(impl, ctx):
    a = filters.create_viewer_tab(ctx, {"title": "Trip to Spain 2025", "node_ref": "place:Italy"})
    b = filters.create_viewer_tab(ctx, {"title": "Grandkids"}, position=0)
    assert [t["tab_id"] for t in filters.list_viewer_tabs(ctx)["items"]] == [b["tab_id"], a["tab_id"]]
    a = filters.update_viewer_tab(ctx, a["tab_id"], {"pinned": True, "selection": [1, 2], "scroll_anchor": 2})
    tabs = filters.list_viewer_tabs(ctx)["items"]
    assert tabs[0]["tab_id"] == a["tab_id"] and tabs[0]["selection"] == [1, 2]
    with pytest.raises(ServiceError) as e:
        filters.update_viewer_tab(ctx, a["tab_id"], {"title": ""})
    assert e.value.code is ErrorCode.INVALID_INPUT
    filters.delete_viewer_tab(ctx, b["tab_id"])
    with pytest.raises(ServiceError) as e:
        filters.delete_viewer_tab(ctx, b["tab_id"])
    assert e.value.code is ErrorCode.NOT_FOUND


# --- CC-004: owner and photo_ids rules, the next issue, summary badges ---------------------------

def _summary_fields(summary):  # type: ignore[no-untyped-def]
    """PhotoSummary's CC-004 fields; a real summary without them is not built yet."""
    if "has_issue" not in summary:
        raise runtime.NotBuilt("PhotoSummary has_issue, is_edited and stack_id")
    return summary["has_issue"], summary["is_edited"], summary["stack_id"]


def test_owner_rule_finds_whose_photos(impl, ctx):
    hers = flt(group(rule("owner", person_ids=[2])))
    assert ids(filters.list_photos(ctx, hers)) == [i for i in range(19, 33) if i != 20]   # 20 is in review
    not_hers = flt(group(rule("owner", person_ids=[2], negate=True)))
    assert filters.list_photos(ctx, not_hers)["total"] == 32 - 13
    assert filters.list_photos(ctx, flt(group(rule("owner", person_ids=[99]))))["total"] == 0


def test_photo_ids_rule_matches_exactly_those(impl, ctx):
    f = flt(group(rule("photo_ids", photo_ids=[3, 5, 999_999]), rule("favourite"), joins=["and", "or"]))
    assert ids(filters.list_photos(ctx, f)) == [3, 4, 5, 10]
    with pytest.raises(ServiceError) as e:
        filters.list_photos(ctx, flt(group(rule("photo_ids", photo_ids="3"))))
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_find_next_issue_walks_by_photo_id(impl, ctx):
    assert filters.find_next_issue(ctx, 32)["photo_id"] == 33
    assert filters.find_next_issue(ctx, 9105)["photo_id"] == 9106       # waiting photos too
    assert filters.find_next_issue(ctx, 9106) is None
    first = filters.find_next_issue(ctx)
    assert first is not None and first["photo_id"] <= 33


def test_summary_badges(impl, ctx):
    assert _summary_fields(filters.get_photo(ctx, 33)["summary"])[0] is True
    has_issue, is_edited, stack_id = _summary_fields(filters.get_photo(ctx, 9)["summary"])
    assert has_issue is False and is_edited is False and stack_id is None
    assert _summary_fields(filters.get_photo(ctx, 19)["summary"])[2] is not None       # the Venice burst
    assert "similar_stack" in filters.get_photo(ctx, 19)["issues"]


def test_library_and_date_quality_rules(impl, ctx):
    # CC-011: the filter window's Library line and its Date quality lines
    every = filters.list_photos(ctx, flt(group(), include_in_review=True), page_size=500)["total"]

    def found(r, review=True):
        return ids(filters.list_photos(ctx, flt(group(r), include_in_review=review), page_size=500))

    assert found(rule("library", root_ids=[11])) == list(range(1, 19)) + [48]          # the Canon card
    assert found(rule("status_keyword", words=["FAMILY"])) == list(range(33, 43))       # tags, any case
    assert set(range(1, 19)) <= set(found(rule("accepted_by", words=["camera"])))
    assert set(range(1, 8)) <= set(found(rule("folder_photos", number_ranges=[{"min": 5, "max": None}])))
    for r in (rule("date_conflict"), rule("date_flag", issues=["unset_clock", "midnight"]),
              rule("folder_reliability", number_ranges=[{"min": 50, "max": 100}]),
              rule("folder_photos", number_ranges=[{"min": 0, "max": 3}])):
        yes, no = found(r), found({**r, "negate": True})
        assert not set(yes) & set(no) and len(yes) + len(no) == every
        assert filters.preview_filter(ctx, flt(group(r)))["description"]
    for r in (rule("date_flag", issues=["no_date"]), rule("library", root_ids=[]),
              rule("folder_reliability", number_ranges=[{"min": 0, "max": 101}]), rule("accepted_by", words=[" "])):
        with pytest.raises(ServiceError) as e:
            filters.list_photos(ctx, flt(group(r)))
        assert e.value.code == ErrorCode.INVALID_INPUT


def test_list_edited_photos_names_only_edited_ones(impl, ctx):
    # CC-053: the sample library has no edits, so nothing is named; unknown IDs are left out, never an error
    assert filters.list_edited_photos(ctx, [1, 24, 33, 9101, 999_999]) == []
    assert filters.list_edited_photos(ctx, []) == []
    for bad in ("1", [True], list(range(501))):
        with pytest.raises(ServiceError) as e:
            filters.list_edited_photos(ctx, bad)
        assert e.value.code == ErrorCode.INVALID_INPUT


# --- CC-071: every grid cell carries the photo's title and caption -------------------------------

def test_grid_cells_carry_the_title_and_caption(impl, ctx):
    from core.ratings import service as ratings
    ratings.set_photo_text(ctx, [1], title="Siena from the tower", caption="The square at ten in the morning")
    detail = filters.get_photo(ctx, 1)
    assert detail["title"] == "Siena from the tower"
    cells = {p["photo_id"]: p for p in filters.list_photos(ctx, flt(group(rule("photo_ids", photo_ids=[1, 2]))))["items"]}
    assert cells[1]["title"] == detail["title"] and cells[1]["caption"] == detail["caption"]
    assert detail["summary"]["title"] == detail["title"]
    other = filters.get_photo(ctx, 2)
    assert cells[2]["title"] == other["title"] and cells[2]["caption"] == other["caption"]
    found = filters.find_photos(ctx, "tower")
    assert 1 in [p["photo_id"] for p in found["photos"]["items"]]
