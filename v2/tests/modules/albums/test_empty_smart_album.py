"""A smart album with no rules holds every photo, exactly Photos › All photos (D-47), on the real albums and
filters: its members and counts (own, with sub-albums, the album list), an in_album rule naming it, and as
photos are added or deleted. One rule narrows it."""
from __future__ import annotations

import pytest

from core.albums import service as albums
from core.db.connection import utc_now
from core.filters import service as filters
from core.shared import fakes, runtime

STANDINS = {"albumexport", "audit", "checkout", "copies", "dates", "edits", "filewriter", "images", "imports",
            "jobs", "merge", "migration", "places", "ratings", "review", "settings", "similar", "storage",
            "underwater", "utilities", "vault"}
EMPTY = {"version": 1, "include_in_review": False, "root": {"type": "group", "negate": False, "items": []}}
FOUR_UP = {"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]}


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


def _all_photos(ctx) -> set[int]:
    return _ids(ctx, filters.get_node_filter(ctx, "library:all"))


def _album_ids(ctx, album_id, below=False) -> set[int]:
    out, cursor = set(), None
    while True:
        page = albums.list_album_photos(ctx, album_id, include_sub_albums=below, cursor=cursor, page_size=1000)
        out |= {p["photo_id"] for p in page["items"]}
        cursor = page["next_cursor"]
        if not cursor:
            return out


def _smart(ctx, name, rules=EMPTY, parent=None):
    return albums.create_album(ctx, {"name": name, "parent_id": parent, "membership": "filter", "rules": rules})


def _listed(ctx, album_id, parent=None):
    page = albums.list_albums(ctx, parent, include_filter_albums=True, page_size=500)["items"]
    return next(a for a in page if a["album_id"] == album_id)


def _clone_photo(db, source: int) -> int:
    """A new photo: a copy of `source`'s rows under a new photo ID and hash (as if just imported)."""
    def write(c):
        new = c.execute("SELECT MAX(photo_id) + 1 FROM PhotoIds").fetchone()[0]
        h = f"clone{new:060d}"
        for table, changes in (("PhotoIds", {"photo_id": new, "first_hash": h, "created_timestamp": utc_now()}),
                               ("PhotoFields", {"photo_id": new}),
                               ("UniquePhotos", {"photo_id": new, "file_hash": h, "revised_photo": None,
                                                 "revision_reason": None})):
            cols = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
            row = c.execute(f"SELECT * FROM {table} WHERE photo_id = ? ORDER BY rowid DESC LIMIT 1",
                            (source,)).fetchone()
            values = [changes.get(col, row[i]) for i, col in enumerate(cols)]
            c.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", values)
        return new
    return db.write(write)


def _delete(db, photo_id: int) -> None:
    """The photo goes to the delete vault (the vault's own rows; the vault module is a stand-in here)."""
    db.write(lambda c: c.execute(
        "INSERT INTO DeletedFiles (file_hash, photo_id, deletion_timestamp, is_restored) VALUES ("
        "(SELECT file_hash FROM UniquePhotos WHERE photo_id = ? ORDER BY rowid DESC LIMIT 1), ?, ?, 0)",
        (photo_id, photo_id, utc_now())))


def test_no_rules_holds_exactly_all_photos(engine, ctx):
    everything = _all_photos(ctx)
    assert len(everything) > 30                                   # photos still in review are in All photos too
    a = _smart(ctx, "Everything")
    assert a["photo_count"] == len(everything)
    assert _album_ids(ctx, a["album_id"]) == everything
    d = albums.get_album(ctx, a["album_id"])
    assert d["photo_count"] == d["photo_count_with_sub_albums"] == len(everything)
    assert _listed(ctx, a["album_id"])["photo_count"] == len(everything)
    # an in_album rule naming it (how sub-albums, grouping and other albums read it) sees the same photos
    named = {"version": 1, "include_in_review": True, "root": {"type": "group", "negate": False, "items": [
        {"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": [a["album_id"]]}}]}}
    assert _ids(ctx, named) == everything
    assert filters.list_photos(ctx, named, page_size=1)["total"] == len(everything)


def test_it_follows_photos_added_and_deleted(engine, ctx):
    a = _smart(ctx, "Everything")
    added = _clone_photo(engine, 1)
    assert added in _all_photos(ctx)
    assert _album_ids(ctx, a["album_id"]) == _all_photos(ctx)
    assert albums.get_album(ctx, a["album_id"])["photo_count"] == len(_all_photos(ctx))
    _delete(engine, 2)
    after = _all_photos(ctx)
    assert 2 not in after and added in after
    assert _album_ids(ctx, a["album_id"]) == after
    assert albums.get_album(ctx, a["album_id"])["photo_count"] == len(after)


def test_one_rule_narrows_it(engine, ctx):
    a = _smart(ctx, "Everything")
    every = albums.get_album(ctx, a["album_id"])["photo_count"]
    rules = {**EMPTY, "root": {**EMPTY["root"], "items": [{"join": "and", "node": FOUR_UP}]}}
    d = albums.update_album(ctx, a["album_id"], {"rules": rules})
    assert 0 < d["photo_count"] < every
    assert _album_ids(ctx, a["album_id"]) == _ids(ctx, rules)
    back = albums.update_album(ctx, a["album_id"], {"rules": EMPTY})          # taking the rule away widens it again
    assert back["photo_count"] == every


def test_sub_album_counts(engine, ctx):
    everything = _all_photos(ctx)
    holder = albums.create_album(ctx, {"name": "Holder", "parent_id": None, "membership": "hand_picked"})
    inner = _smart(ctx, "Everything inside", parent=holder["album_id"])
    assert inner["photo_count"] == len(everything)
    h = albums.get_album(ctx, holder["album_id"])
    assert h["photo_count"] == 0 and h["photo_count_with_sub_albums"] == len(everything)
    assert _listed(ctx, holder["album_id"])["photo_count_with_sub_albums"] == len(everything)
    assert _album_ids(ctx, holder["album_id"], below=True) == everything
    # a narrowed smart album under an empty one: the parent still counts every photo once
    outer = _smart(ctx, "Everything outer")
    narrowed = {**EMPTY, "root": {**EMPTY["root"], "items": [{"join": "and", "node": FOUR_UP}]}}
    _smart(ctx, "Best inside", narrowed, parent=outer["album_id"])
    assert albums.get_album(ctx, outer["album_id"])["photo_count_with_sub_albums"] == len(everything)
