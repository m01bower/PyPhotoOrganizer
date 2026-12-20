"""The filter engine on a small library built for it: every rule kind, AND/OR, negation, partial dates,
which photos are seen, grouping, paging, and sidebar counts that equal grid counts."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.filters import service as filters
from core.shared import runtime
from tests.modules.filters import library as lib

VISIBLE = {1, 2, 4, 5, 6, 9, 10}      # 3 is in review, 7 waits for approval, 8 is in the delete vault


def build(conn) -> None:
    lib.add_session(conn, "s1", "2020-03-12T10:00:00Z", "Card")
    lib.add_session(conn, "s2", "2022-01-02T10:00:00Z", "Phone")
    lib.add_photo(conn, 1, taken="2020-03-10T12:00:00", camera="Canon EOS R", folder="D:/Trips/Spain",
                  other_folders=("E:/Backup/Spain",), rating=5, label="Red", favourite=True,
                  tags=("Family|Anna", "Trips"), place=("Spain", "Andalusia", "Nerja"), latlon=(36.75, -3.87),
                  title="Beach sunset", session="s1")
    lib.add_photo(conn, 2, taken="2020-03-10", folder="D:/Trips/Spain/Day2", rating=3, label="Blue",
                  tags=("Family|Ben",), place=("Spain", "Andalusia", "Malaga"), latlon=(36.72, -4.42),
                  gps_precision="estimated", caption="The harbour", session="s1")
    lib.add_photo(conn, 3, taken="2020-03", folder="E:/Scans", review="Pending", issues=("partial_date",),
                  date_level=3, session="s1")
    lib.add_photo(conn, 4, taken="2020", folder="E:/Scans", issues=("partial_date",), date_level=4, date_score=40,
                  session="s1")
    lib.add_photo(conn, 5, taken=None, folder="F:/Old", issues=("no_date",), date_level=5, date_score=10,
                  red_x=True, session="s1")
    lib.add_photo(conn, 6, taken="2021-12-24T20:00:00", camera="iPhone 13", folder="Phone/DCIM",
                  tags=("Christmas",), latlon=(0.0, 0.0), session="s2")
    lib.add_photo(conn, 7, taken="2021-12-31T19:00:00", camera="iPhone 13", folder="Phone/DCIM", session="s2",
                  stage="queued")
    lib.add_photo(conn, 8, taken="2020-03-10T13:00:00", folder="D:/Trips/Spain", session="s1", in_vault=True)
    lib.add_photo(conn, 9, taken="2020-03-11T09:00:00", media_kind="video", camera="Canon EOS R",
                  folder="/home/me/Videos", rating=4, session="s1")
    lib.add_photo(conn, 10, taken="2019-06-15T10:00:00", folder="D:/Italy", place=("Italy", "Tuscany", "Siena"),
                  session="s1")
    lib.add_saved_filter(conn, 1, "Favourites", {"version": 1, "include_in_review": False, "root": group(rule("favourite"))})
    lib.add_album(conn, 1, "Spain", members=(1, 2))
    lib.add_album(conn, 2, "Nerja", parent_id=1, members=(9,))
    lib.add_album(conn, 3, "Best of Spain", parent_id=1, membership="filter",     # favourites within Spain
                  rules={"version": 1, "include_in_review": False, "root": group(
                      rule("favourite"), rule("in_album", album_ids=[1], include_sub_albums=True))})
    lib.add_album(conn, 4, "Everything")                    # hand-picked, holding nothing


@pytest.fixture
def photos_db(engine_db):
    engine_db.write(build)
    return engine_db


def rule(kind, **kw):
    return {"type": "rule", "kind": kind, **kw}


def group(*nodes, joins=None, negate=False):
    joins = joins or ["and"] * len(nodes)
    return {"type": "group", "negate": negate, "items": [{"join": j, "node": n} for j, n in zip(joins, nodes)]}


def flt(*nodes, review=False, joins=None):
    return {"version": 1, "root": group(*nodes, joins=joins), "include_in_review": review}


def found(ctx, f, **kw):
    page = filters.list_photos(ctx, f, page_size=1000, **kw)
    assert page["total"] == len(page["items"])
    return {p["photo_id"] for p in page["items"]}


def dates(*ranges):
    return rule("date_window", ranges=[{"start": s, "end": e} for s, e in ranges])


def place(level, name, **kw):
    return rule("gps_area", area={"shape": "place", "place_level": level, "place_name": name, **kw})


# --- Which photos are seen -------------------------------------------------------------------

def test_review_queue_and_vault(photos_db, ctx):
    assert found(ctx, None) == VISIBLE
    assert found(ctx, flt(review=True)) == VISIBLE | {3, 7}
    queued = filters.get_photo(ctx, 7)["summary"]
    assert queued["stage"] == "queued" and queued["review_status"] == "Pending"
    with pytest.raises(ServiceError) as e:
        filters.get_photo(ctx, 8)
    assert e.value.code is ErrorCode.NOT_FOUND


# --- Every rule kind -------------------------------------------------------------------------

@pytest.mark.parametrize("node, review, expected", [
    (dates(("2020-03-10", "2020-03-10")), False, {1, 2}),
    (dates(("2020-03-01", "2020-03-31")), True, {1, 2, 3, 9}),
    (dates(("2020-01-01", "2020-12-31")), True, {1, 2, 3, 4, 9}),
    (dates(("2020-03-10", "2020-12-30")), True, {1, 2, 9}),
    (dates(("2021-01-01", None)), False, {6}),
    (dates((None, "2019-12-31")), False, {10}),
    (dates(("2020-03-10T11:00:00", "2020-03-10T12:30:00")), False, {1}),
    (dates(("2019-06-15", "2019-06-15"), ("2021-12-24", "2021-12-24")), False, {6, 10}),
    (rule("duration", start="2021-12-24T18:00:00", hours=3), False, {6}),
    (rule("duration", start="2020-03-10", days=1), False, {1, 2}),
    (rule("years", years=[2020]), False, {1, 2, 4, 9}),
    (rule("years", years=[2019, 2021]), True, {6, 7, 10}),
    (place("city", "nerja"), False, {1}),
    (place("country", "Spain"), False, {1, 2}),
    (place("country", "Spain", include_estimated=False), False, {1}),
    (place("city", "Siena"), False, {10}),
    (rule("gps_area", area={"shape": "radius", "latitude": 36.75, "longitude": -3.87, "radius_m": 1000}), False, {1}),
    (rule("gps_area", area={"shape": "radius", "latitude": 36.75, "longitude": -3.87, "radius_m": 100_000}), False,
     {1, 2}),
    (rule("gps_area", area={"shape": "box", "south": -1, "west": -1, "north": 1, "east": 1}), False, set()),
    (rule("gps_area", area={"shape": "box", "south": 30, "west": -5, "north": 40, "east": 0}), False, {1, 2}),
    (rule("original_folder", folder="D:/Trips/Spain"), False, {1, 2}),
    (rule("original_folder", folder="D:/Trips/Spain/"), False, {1, 2}),
    (rule("original_folder", folder="D:/Trips/Spa"), False, set()),
    (rule("original_folder", folder="E:/Backup"), False, {1}),
    (rule("original_folder", folder="/home/me"), False, {9}),
    (rule("original_folder", words=["SPAIN"]), False, {1, 2}),
    (rule("rating", number_ranges=[{"min": 4, "max": None}]), False, {1, 9}),
    (rule("rating", number_ranges=[{"min": None, "max": 0}]), False, {4, 5, 6, 10}),
    (rule("rating", number_ranges=[{"min": 0, "max": 0}, {"min": 5, "max": 5}]), False, {1, 4, 5, 6, 10}),
    (rule("colour_label", labels=["Red"]), False, {1}),
    (rule("colour_label", labels=["none"]), False, {4, 5, 6, 9, 10}),
    (rule("colour_label", labels=["Blue", "none"]), False, {2, 4, 5, 6, 9, 10}),
    (rule("favourite"), False, {1}),
    (rule("red_x"), False, {5}),
    (rule("date_level", levels=[4, 5]), False, {4, 5}),
    (rule("date_score", number_ranges=[{"min": 0, "max": 50}]), False, {4, 5}),
    # CC-068: a photo waiting for import approval (7) has no review yet; Pending is the archive's review queue
    (rule("review_status", statuses=["Pending"]), True, {3}),
    (rule("issue", issues=["partial_date"]), True, {3, 4}),
    (rule("in_album", album_ids=[1]), False, {1, 2}),
    (rule("in_album", album_ids=[1], include_sub_albums=True), False, {1, 2, 9}),
    (rule("in_album", album_ids=[3]), False, {1}),
    (rule("in_album", album_ids=[4]), False, set()),
    (rule("in_album", album_ids=[999]), False, set()),
    (rule("in_album", album_ids=[]), False, {4, 5, 6, 10}),
    (rule("tag", tag_paths=["Family"]), False, {1, 2}),
    (rule("tag", tag_paths=["Family"], include_below=False), False, set()),
    (rule("tag", tag_paths=["Family|Anna", "Christmas"]), False, {1, 6}),
    (rule("camera", cameras=["canon eos r"]), False, {1, 9}),
    (rule("import_session", session_ids=["s2"]), False, {6}),
    (rule("import_session", session_ids=["s2"]), True, {6, 7}),
    (rule("text", text="sunset"), False, {1}),
    (rule("text", text="HARBOUR"), False, {2}),
    (rule("text", text="anna"), False, {1}),
    (rule("text", text="beach sunset"), False, {1}),
    (rule("text", text="beach harbour"), False, set()),
])
def test_rule(photos_db, ctx, node, review, expected):
    assert found(ctx, flt(node, review=review)) == expected
    negated = {**node, "negate": True}
    everything = VISIBLE | ({3, 7} if review else set())
    assert found(ctx, flt(negated, review=review)) == everything - expected


def test_holiday_rule_and_window_over_new_year(photos_db, ctx):
    holidays = {h["name"]: h["holiday_id"] for h in filters.list_holidays(ctx)["items"]}
    assert found(ctx, flt(rule("holidays", holiday_ids=[holidays["Christmas"]]))) == {6}
    assert found(ctx, flt(rule("holidays", holiday_ids=[holidays["Christmas"]], years=[2020]))) == set()
    new_year = rule("holidays", holiday_ids=[holidays["New Year"]])
    assert found(ctx, flt(new_year, review=True)) == {7}           # 31 December 19:00 is in New Year 2022
    assert found(ctx, flt({**new_year, "negate": True}, review=True)) == VISIBLE | {3}


def test_an_undated_photo_fails_every_date_rule_and_passes_it_negated(photos_db, ctx):
    for node in (dates(("1900-01-01", None)), rule("years", years=[2020]), rule("duration", start="1990-01-01", days=99999)):
        assert 5 not in found(ctx, flt(node))
        assert 5 in found(ctx, flt({**node, "negate": True}))


def test_invalid_rules(photos_db, ctx):
    for bad in (rule("rating", number_ranges=[{"min": 4, "max": 2}]), rule("duration", start="2020-01-01"),
                rule("gps_area", area={"shape": "radius", "latitude": 1}), rule("original_folder", words=[]),
                rule("issue", issues=["weather"]), rule("years", years=["2020"]), dates((None, None))):
        with pytest.raises(ServiceError) as e:
            filters.list_photos(ctx, flt(rule("favourite"), group(bad)))
        assert e.value.code is ErrorCode.INVALID_INPUT and e.value.details["node"].startswith("root.items[1]")


# --- AND, OR, groups and negation ------------------------------------------------------------

def test_and_binds_tighter_than_or_and_groups_nest(photos_db, ctx):
    fav, y2021, canon = rule("favourite"), rule("years", years=[2021]), rule("camera", cameras=["Canon EOS R"])
    # favourite and 2021, or Canon  =  (fav and 2021) or Canon
    assert found(ctx, flt(fav, y2021, canon, joins=["and", "and", "or"])) == {1, 9}
    # Canon or favourite and 2021  =  Canon or (fav and 2021)
    assert found(ctx, flt(canon, fav, y2021, joins=["and", "or", "and"])) == {1, 9}
    # brackets: (Canon or favourite) and 2020
    assert found(ctx, flt(group(canon, fav, joins=["and", "or"]), rule("years", years=[2020]))) == {1, 9}
    # not (Canon or favourite), several levels deep
    inner = group(group(canon), group(group(fav)), joins=["and", "or"], negate=True)
    assert found(ctx, flt(inner)) == VISIBLE - {1, 9}
    assert found(ctx, flt(group())) == VISIBLE           # an empty group is every photo


def test_preview_sentence(photos_db, ctx):
    f = flt(dates(("2019-06-01", "2019-06-30")), {**rule("tag", tag_paths=["Family"]), "negate": True},
            group(rule("rating", number_ranges=[{"min": 4, "max": None}]), rule("favourite"), joins=["and", "or"]))
    p = filters.preview_filter(ctx, f)
    assert p["count"] == 0
    assert p["description"] == "Taken 2019-06-01 to 2019-06-30, and not tagged Family, and (4 stars or more or favourite)"


# --- Grouping --------------------------------------------------------------------------------

def test_a_photo_in_two_groups_counts_once(photos_db, ctx):
    result = filters.list_photo_groups(ctx, None, ["tag"])
    groups = {g["label"]: g["count"] for g in result["groups"]["items"]}
    assert groups == {"Christmas": 1, "Family > Anna": 1, "Family > Ben": 1, "Trips": 1, "No tags": 4}
    assert result["photo_count"] == 7 and result["groups"]["items"][-1]["keys"] == ["none"]
    picked = filters.list_group_photo_ids(ctx, None, ["tag"], [["Family|Anna"], ["Trips"]])
    assert picked["items"] == [1]


def test_grouping_by_album_holiday_and_place(photos_db, ctx):
    albums = filters.list_photo_groups(ctx, None, ["album"])["groups"]["items"]
    assert [(g["label"], g["count"]) for g in albums] == [("Best of Spain", 1), ("Nerja", 1), ("Spain", 2),
                                                          ("No album", 4)]
    hol = filters.list_photo_groups(ctx, flt(review=True), ["holiday"])["groups"]["items"]
    assert [g["label"] for g in hol] == ["Christmas 2021", "New Year 2022", "No holiday"]
    nested = filters.list_photo_groups(ctx, None, ["country", "year"], newest_first=True)["groups"]["items"]
    assert [(g["keys"], g["count"]) for g in nested] == [
        (["Italy"], 1), (["Italy", "2019"], 1), (["Spain"], 2), (["Spain", "2020"], 2),
        (["none"], 4), (["none", "2021"], 1), (["none", "2020"], 2), (["none", "none"], 1)]
    in_group = filters.list_photos(ctx, None, group_by=["country", "year"], group_keys=["none", "2020"])
    assert {p["photo_id"] for p in in_group["items"]} == {4, 9}


def test_group_pages_follow_on(photos_db, ctx):
    everything = [g["keys"] for g in filters.list_photo_groups(ctx, None, ["day"])["groups"]["items"]]
    paged, cursor = [], None
    while True:
        page = filters.list_photo_groups(ctx, None, ["day"], cursor=cursor, page_size=2)["groups"]
        paged += [g["keys"] for g in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert paged == everything and len(everything) == 6   # photos 1 and 2 share a day


# --- Sorting and paging ----------------------------------------------------------------------

@pytest.mark.parametrize("sort", [None, [{"field": "date_taken", "descending": True}],
                                  [{"field": "rating", "descending": True}],
                                  [{"field": "file_name", "descending": False}],
                                  [{"field": "colour_label", "descending": False},
                                   {"field": "date_taken", "descending": True}],
                                  [{"field": "original_folder", "descending": True}],
                                  [{"field": "file_size", "descending": False}],
                                  [{"field": "date_score", "descending": False}]])
def test_pages_join_up_to_the_whole_list(photos_db, ctx, sort):
    whole = [p["photo_id"] for p in filters.list_photos(ctx, flt(review=True), sort=sort)["items"]]
    paged, cursor = [], None
    while True:
        page = filters.list_photos(ctx, flt(review=True), sort=sort, cursor=cursor, page_size=2)
        assert page["total"] == 9
        paged += [p["photo_id"] for p in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert paged == whole and sorted(whole) == sorted(VISIBLE | {3, 7})


def test_default_order_is_oldest_first_undated_last(photos_db, ctx):
    order = [p["photo_id"] for p in filters.list_photos(ctx)["items"]]
    assert order == [10, 4, 2, 1, 9, 6, 5]
    newest = [p["photo_id"] for p in filters.list_photos(ctx, sort=[{"field": "date_taken", "descending": True}])["items"]]
    assert newest == [6, 9, 1, 2, 4, 10, 5]


def test_paging_is_stable_when_photos_arrive(photos_db, ctx):
    first = filters.list_photos(ctx, page_size=3)
    assert [p["photo_id"] for p in first["items"]] == [10, 4, 2]
    photos_db.write(lambda c: lib.add_photo(c, 50, taken="1950-01-01T00:00:00"))   # sorts before the cursor
    rest = filters.list_photos(ctx, cursor=first["next_cursor"], page_size=10)
    assert [p["photo_id"] for p in rest["items"]] == [1, 9, 6, 5]


def test_bad_cursor_and_sort(photos_db, ctx):
    for kw in ({"cursor": "nonsense!"}, {"cursor": "eyJwaCI6IDV9"}, {"sort": [{"field": "colour"}]},
               {"sort": [{"field": "rating"}] * 2}, {"page_size": 0}, {"group_by": ["year"], "group_keys": []}):
        with pytest.raises(ServiceError) as e:
            filters.list_photos(ctx, **kw)
        assert e.value.code is ErrorCode.INVALID_INPUT


# --- Sidebar trees equal the grid ------------------------------------------------------------

def _walk(ctx, tree, parent=None):
    for node in filters.list_tree_nodes(ctx, tree, parent)["items"]:
        yield node
        if node["has_children"]:
            yield from _walk(ctx, tree, node["node_ref"])


@pytest.mark.parametrize("tree", ["library", "needs_review", "archive_folders", "places", "original_folders",
                                  "ratings_colours", "import_sessions"])
@pytest.mark.parametrize("data", ["photos_db", "sample_db"])
def test_tree_counts_equal_grid_counts(request, data, ctx, tree):
    request.getfixturevalue(data)
    nodes = list(_walk(ctx, tree))
    assert nodes
    for node in nodes:
        f = filters.get_node_filter(ctx, node["node_ref"])
        assert filters.list_photos(ctx, f, page_size=1)["total"] == node["count"], node


def test_tree_shapes(photos_db, ctx):
    folders = filters.list_tree_nodes(ctx, "original_folders")["items"]
    assert [n["label"] for n in folders] == ["/home", "D:", "E:", "F:", "Phone"]
    d = filters.list_tree_nodes(ctx, "original_folders", "folder:D:/Trips")["items"]
    assert [(n["node_ref"], n["count"], n["has_children"]) for n in d] == [("folder:D:/Trips/Spain", 2, True)]
    sessions = filters.list_tree_nodes(ctx, "import_sessions")["items"]
    assert [n["label"] for n in sessions] == ["2022-01-02 Phone", "2020-03-12 Card"]
    with pytest.raises(ServiceError) as e:
        filters.list_tree_nodes(ctx, "original_folders", "folder:Z:/Nowhere")
    assert e.value.code is ErrorCode.NOT_FOUND
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = '[\"tags\"]'"))
    marks = [n["node_ref"] for n in filters.list_tree_nodes(ctx, "ratings_colours")["items"]]
    assert marks == ["flag:favourite", "flag:red_x"]


# --- Plain-words search ----------------------------------------------------------------------

def test_search_reads_phrases(photos_db, ctx):
    found_ = filters.find_photos(ctx, "best of spain 2020 beach")
    assert [c["label"] for c in found_["chips"]] == ["Album: Best of Spain", "Taken in 2020", "Anywhere: beach"]
    assert [p["photo_id"] for p in found_["photos"]["items"]] == [1]
    s = filters.find_search_suggestions(ctx, "spa")["items"]
    assert ("Place: Spain", 2) in [(x["label"], x["count"]) for x in s]
    assert ("Album: Spain", 3) in [(x["label"], x["count"]) for x in s]


def test_the_top_folders_every_photo_shares_find_nothing():
    from core.filters import _plainwords
    paths = [p.split("/") for p in ("/home/anna/Pictures/Italy", "/home/anna/Pictures/Anna at school")]
    assert _plainwords.below_common(paths) == [["Italy"], ["Anna at school"]]
    assert _plainwords.below_common([["", "home", "anna"]]) == [["anna"]]


def test_a_folder_named_as_a_year_does_not_hide_the_year(photos_db, ctx):
    runtime.db().write(lambda c: c.execute("INSERT INTO PhotoFolders (photo_id, folder_path, is_original, "
                                           "added_timestamp) VALUES (2, 'D:/Sorted/2020', 0, '2022-01-01T00:00:00Z')"))
    assert [c["label"] for c in filters.find_photos(ctx, "2020")["chips"]] == ["Taken in 2020"]
    labels = [s["label"] for s in filters.find_search_suggestions(ctx, "2020")["items"]]
    assert labels[0] == "Taken in 2020" and "Original folder: 2020" in labels


def test_get_photo_details(photos_db, ctx):
    d = filters.get_photo(ctx, 1)
    assert d["original_folder"] == "D:/Trips/Spain" and d["also_found_in"] == ["E:/Backup/Spain"]
    assert d["albums"] == [1, 3] and d["tags"] == ["Family|Anna", "Trips"] and d["camera"] == "Canon EOS R"
    assert d["place"]["city"] == "Nerja" and d["session_id"] == "s1" and d["title"] == "Beach sunset"
    s = d["summary"]
    assert (s["favourite"], s["rating"], s["colour_label"], s["stage"]) == (True, 5, "Red", "archived")
    assert s["taken"] == {"value": "2020-03-10T12:00:00", "precision": "time", "source": "camera"}
    assert filters.get_photo(ctx, 3)["summary"]["taken"]["precision"] == "month"
