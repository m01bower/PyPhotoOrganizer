"""CC-004 for the filter engine: the owner and photo_ids rules (in saved filters, filter albums, counts and with
sidebar nodes), the Next issue walk, and the grid badges."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.filters import service as filters
from tests.modules.filters import library as lib
from tests.modules.filters.test_engine import VISIBLE, build, flt, found, group, rule

ANNA = 2


def _build(conn) -> None:  # type: ignore[no-untyped-def]
    build(conn)
    conn.execute("INSERT INTO People (person_id, name, created_timestamp) VALUES (?, 'Anna', '2026-01-01')", (ANNA,))
    conn.execute("UPDATE PhotoIds SET owner_id = ? WHERE photo_id IN (2, 6, 7, 8)", (ANNA,))
    lib.add_saved_filter(conn, 2, "Anna's photos", flt(rule("owner", person_ids=[ANNA])))
    lib.add_album(conn, 5, "Anna", membership="filter", rules=flt(rule("owner", person_ids=[ANNA])))
    conn.execute("INSERT INTO PhotoEdits (photo_id, position, kind, request_id, created_timestamp) "
                 "VALUES (1, 1, 'crop', 'r', '2026')")
    conn.execute("INSERT INTO SimilarGroups (id, kind, status, created_timestamp) VALUES (1, 'similar', 'open', '2026')")
    conn.execute("INSERT INTO SimilarGroupMembers (group_id, photo_id) VALUES (1, 1), (1, 2)")


@pytest.fixture
def owners_db(engine_db):
    engine_db.write(_build)
    return engine_db


def test_owner_is_and_is_not(owners_db, ctx):
    assert found(ctx, flt(rule("owner", person_ids=[ANNA]))) == {2, 6}             # 7 waits, 8 is in the vault
    assert found(ctx, flt(rule("owner", person_ids=[ANNA]), review=True)) == {2, 6, 7}
    assert found(ctx, flt(rule("owner", person_ids=[ANNA], negate=True))) == VISIBLE - {2, 6}
    assert found(ctx, flt(rule("owner", person_ids=[1, ANNA]))) == VISIBLE
    assert found(ctx, flt(rule("owner", person_ids=[99]))) == set()
    for bad in ([], ["2"], [True], None):
        with pytest.raises(ServiceError) as e:
            filters.list_photos(ctx, flt(rule("owner", person_ids=bad)))
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_owner_in_saved_filters_albums_counts_and_sidebar(owners_db, ctx):
    saved = filters.get_saved_filter(ctx, 2)
    assert found(ctx, saved["filter"]) == {2, 6}
    assert found(ctx, flt(rule("in_album", album_ids=[5]))) == {2, 6}             # a filter album of her photos
    her_2020 = flt(rule("owner", person_ids=[ANNA]), rule("years", years=[2020]))
    preview = filters.preview_filter(ctx, her_2020)
    assert preview["count"] == 1 and preview["description"] == "Owned by Anna and taken in 2020"
    assert "Not owned by Anna" in filters.preview_filter(ctx, flt(rule("owner", person_ids=[ANNA], negate=True)))[
        "description"]
    node = filters.get_node_filter(ctx, "library:all")
    combined = flt(node["root"], rule("owner", person_ids=[ANNA]))
    assert filters.list_photos(ctx, combined)["total"] == 2


def test_photo_ids_rule(owners_db, ctx):
    assert found(ctx, flt(rule("photo_ids", photo_ids=[1, 7, 8, 999]))) == {1}
    assert found(ctx, flt(rule("photo_ids", photo_ids=[1, 7, 8]), review=True)) == {1, 7}
    assert found(ctx, flt(rule("photo_ids", photo_ids=list(range(1, 50_001))))) == VISIBLE   # beyond SQL's limit
    with pytest.raises(ServiceError) as e:
        filters.list_photos(ctx, flt(rule("photo_ids", photo_ids=[])))
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_next_issue_walks_by_photo_id(owners_db, ctx):
    # Issues: 3 (in review, still shown), 4, 5. 8 is in the vault and gets one too: it is skipped.
    owners_db.write(lambda c: c.execute("INSERT INTO PhotoIssues (photo_id, issue, created_timestamp) "
                                        "VALUES (8, 'no_date', '2026'), (7, 'midnight', '2026')"))
    walk, at = [], None
    while (nxt := filters.find_next_issue(ctx, at)) is not None:
        walk.append(nxt["photo_id"])
        at = nxt["photo_id"]
    assert walk == [3, 4, 5, 7]
    assert filters.find_next_issue(ctx, 4.5) is not None                         # odd starts begin again
    assert filters.find_next_issue(ctx, -1)["photo_id"] == 3


def test_badges(owners_db, ctx):
    s = {p["photo_id"]: p for p in filters.list_photos(ctx, None, page_size=100)["items"]}
    assert (s[1]["has_issue"], s[1]["is_edited"], s[1]["stack_id"]) == (False, True, 1)
    assert (s[4]["has_issue"], s[4]["is_edited"], s[4]["stack_id"]) == (True, False, None)
    owners_db.write(lambda c: c.execute("UPDATE SimilarGroupMembers SET decision = 'separate' WHERE photo_id = 2"))
    assert filters.get_photo(ctx, 2)["summary"]["stack_id"] is None
