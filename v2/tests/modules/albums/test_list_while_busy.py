"""CC-045: the album list never waits behind another writer, and a smart album's count worked out while one
held the database is reused for a moment instead of being worked out again on every list."""
from __future__ import annotations

import threading

from core.albums import _members, _sync
from core.albums import service as albums
from tests.modules.albums.test_empty_smart_album import EMPTY, STANDINS, engine  # noqa: F401  (fixture)

assert STANDINS


def test_list_albums_while_another_writer_holds_the_database(engine, ctx, monkeypatch):  # noqa: F811
    smart = albums.create_album(ctx, {"name": "Everything", "parent_id": None, "membership": "filter",
                                      "rules": EMPTY})
    engine.write(lambda c: c.execute("UPDATE Albums SET cached_count = NULL WHERE id = ?", (smart["album_id"],)))
    _sync._unsaved.clear()
    worked_out = []
    real = _members.members
    monkeypatch.setattr(_members, "members", lambda ctx, a: worked_out.append(a["id"]) or real(ctx, a))
    holding, release = threading.Event(), threading.Event()

    def other_writer() -> None:
        with engine.transaction() as c:
            c.execute("UPDATE DatabaseMetadata SET last_used_date = 'x' WHERE id = 1")
            holding.set()
            release.wait(10)
        engine.close()
    t = threading.Thread(target=other_writer)
    t.start()
    try:
        holding.wait(5)
        first = {a["album_id"]: a["photo_count"] for a in albums.list_albums(ctx, None)["items"]}
        second = {a["album_id"]: a["photo_count"] for a in albums.list_albums(ctx, None)["items"]}
    finally:
        release.set()
        t.join()
    assert first == second and first[smart["album_id"]] > 0
    assert worked_out.count(smart["album_id"]) == 1                  # reused, not worked out again
    assert engine.query_one("SELECT cached_count FROM Albums WHERE id = ?", (smart["album_id"],))[0] is None
    albums.list_albums(ctx, None)                                    # the database is free: the count is kept
    assert engine.query_one("SELECT cached_count FROM Albums WHERE id = ?", (smart["album_id"],))[0] == \
        first[smart["album_id"]]
