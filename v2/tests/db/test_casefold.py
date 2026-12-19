"""Names compared without case work for every letter, not only A to Z (CC-083).

SQLite's lower() and COLLATE NOCASE fold ASCII only, so "Åre" and "åre" were two different album names and a
search for "östersund" missed a folder named Östersund. Every connection now has casefold(x) (Python's
str.casefold) and the CASEFOLD collation; the name checks and searches use it. Swedish and French names, on
the real albums and filters modules over a copy of the sample library.
"""
from __future__ import annotations

import pytest

from core.albums import service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import Database, utc_now
from core.filters import service as filters
from core.shared import fakes, runtime

STANDINS = {"albumexport", "audit", "checkout", "copies", "dates", "edits", "filewriter", "images", "imports",
            "jobs", "merge", "migration", "places", "ratings", "review", "settings", "similar", "storage",
            "underwater", "utilities", "vault"}
EMPTY = {"version": 1, "include_in_review": True, "root": {"type": "group", "negate": False, "items": []}}


def _filter(rule):
    return {"version": 1, "include_in_review": True, "root": {"type": "group", "negate": False,
                                                              "items": [{"join": "and", "node": rule}]}}


@pytest.fixture
def engine(tmp_path, sample_library_template):
    from tests import sample_library
    fakes.reset()
    database = sample_library.install(sample_library_template, tmp_path)
    runtime.start_engine(database, standins=STANDINS)
    yield runtime.db()
    runtime.stop_engine()


def _ids(ctx, f) -> set[int]:
    out, cursor = set(), None
    while True:
        page = filters.list_photos(ctx, f, cursor=cursor, page_size=1000)
        out |= {p["photo_id"] for p in page["items"]}
        cursor = page["next_cursor"]
        if not cursor:
            return out


def test_every_connection_folds_case_in_every_language(tmp_path):
    db = Database(tmp_path / "x.db")
    c = db.connection()
    assert c.execute("SELECT lower('ÅÄÖ')").fetchone()[0] == "ÅÄÖ"            # why this exists
    assert c.execute("SELECT casefold('ÅÄÖ École Straße')").fetchone()[0] == "åäö école strasse"
    assert tuple(c.execute("SELECT casefold(NULL), casefold(3)").fetchone()) == (None, 3)
    assert c.execute("SELECT 'Örebro' = 'örebro' COLLATE CASEFOLD").fetchone()[0] == 1
    other = []
    import threading
    t = threading.Thread(target=lambda: other.append(db.connection().execute("SELECT casefold('É')").fetchone()[0]))
    t.start()
    t.join()
    assert other == ["é"]                                                     # each thread's own connection too
    db.close()


@pytest.mark.parametrize("first,second", [("Åre", "åre"), ("ÖSTERSUND", "Östersund"), ("École", "école"),
                                          ("Malmö", "MALMÖ")])
def test_album_names_are_unique_ignoring_case_in_every_language(engine, ctx, first, second):
    made = albums.create_album(ctx, {"name": first, "parent_id": None, "membership": "hand_picked"})
    with pytest.raises(ServiceError) as e:
        albums.create_album(ctx, {"name": second, "parent_id": None, "membership": "hand_picked"})
    assert e.value.code == ErrorCode.CONFLICT
    other = albums.create_album(ctx, {"name": "Göteborg", "parent_id": None, "membership": "hand_picked"})
    with pytest.raises(ServiceError) as e:
        albums.update_album(ctx, other["album_id"], {"name": second})
    assert e.value.code == ErrorCode.CONFLICT
    assert albums.update_album(ctx, made["album_id"], {"name": second})["name"] == second   # its own name, new case


def test_tag_and_folder_searches_ignore_case_in_every_language(engine, ctx):
    ids = sorted(_ids(ctx, EMPTY))
    a, b, c = ids[:3]

    def write(conn):
        for pid, path in ((a, "Midsommar|Ängelholm"), (b, "Vacances|Évian")):
            conn.execute("INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, added_timestamp) "
                         "VALUES (?, ?, ?, 'operator', ?)", (pid, path.split("|")[-1], path, utc_now()))
        conn.execute("DELETE FROM PhotoFolders WHERE photo_id = ?", (c,))
        conn.execute("INSERT INTO PhotoFolders (photo_id, folder_path, is_original, added_timestamp) "
                     "VALUES (?, '/d/Bilder/Östersund/Sommar', 1, ?)", (c, utc_now()))
    engine.write(write)

    text = lambda t: _ids(ctx, _filter({"type": "rule", "kind": "text", "text": t}))
    assert a in text("ängelholm") and a in text("ÄNGELHOLM") and a in text("midsommar|ängel")
    assert b in text("évian") and b in text("ÉVIAN")
    words = lambda w: _ids(ctx, _filter({"type": "rule", "kind": "original_folder", "words": [w]}))
    assert c in words("östersund") and c in words("ÖSTERSUND/sommar")
    assert a not in words("östersund")
