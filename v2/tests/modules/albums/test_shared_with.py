"""Who an album is shared with (CC-019), on the real albums module: stored as JSON in
Albums.shared_with, in order, without repeats or the operator, people that exist, at most 100,
audited, allowed on a protected album."""
from __future__ import annotations

import json

import pytest

from core.albums import service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import runtime


def code_of(call):
    with pytest.raises(ServiceError) as e:
        call()
    return e.value.code


def add_people(*names):
    def go(c):
        for name in names:
            c.execute("INSERT INTO People (name, created_timestamp) VALUES (?, '2026-01-01')", (name,))
    runtime.db().write(go)
    return [runtime.db().query_one("SELECT person_id FROM People WHERE name = ?", (n,))[0] for n in names]


def stored(album_id):
    return json.loads(runtime.db().query_one("SELECT shared_with FROM Albums WHERE id = ?", (album_id,))[0])


def test_kept_in_order_without_repeats_or_the_operator(impl, ctx):
    sam, = add_people("Sam")
    shared = albums.set_album_shared_with(ctx, 2, [sam, 1, 2, sam])
    assert shared["shared_with"] == [sam, 2] and stored(2) == [sam, 2]
    assert [a["shared_with"] for a in albums.list_albums(ctx, 1)["items"] if a["album_id"] == 2] == [[sam, 2]]
    assert albums.get_album(ctx, 3)["shared_with"] == []
    assert albums.set_album_shared_with(ctx, 2, [])["shared_with"] == [] and stored(2) == []


def test_refused_inputs_change_nothing(impl, ctx):
    albums.set_album_shared_with(ctx, 2, [2])
    assert code_of(lambda: albums.set_album_shared_with(ctx, 2, [2, 999])) is ErrorCode.NOT_FOUND
    assert code_of(lambda: albums.set_album_shared_with(ctx, 2, "2")) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.set_album_shared_with(ctx, 2, [True])) is ErrorCode.INVALID_INPUT
    assert code_of(lambda: albums.set_album_shared_with(ctx, 999, [2])) is ErrorCode.NOT_FOUND
    many = add_people(*(f"Person {n}" for n in range(albums.MAX_SHARED_WITH)))
    assert code_of(lambda: albums.set_album_shared_with(ctx, 2, [2, *many])) is ErrorCode.INVALID_INPUT
    assert len(albums.set_album_shared_with(ctx, 2, many)["shared_with"]) == albums.MAX_SHARED_WITH
    assert stored(2) == many


def test_audited_and_allowed_on_a_protected_album(impl, ctx):
    albums.set_album_protected(ctx, 2, True)
    albums.set_album_shared_with(ctx, 2, [2])
    row = runtime.db().query_one("SELECT old_value, new_value FROM ChangeLog WHERE request_id = ? "
                                 "AND field = 'shared_with'", (ctx.request_id,))
    assert row is not None and json.loads(row["new_value"]) in ([2], "[2]")
    before = runtime.db().query_one("SELECT COUNT(*) FROM ChangeLog")[0]
    albums.set_album_shared_with(ctx, 2, [2])                    # the same list is not a change
    assert runtime.db().query_one("SELECT COUNT(*) FROM ChangeLog")[0] == before


def test_a_person_who_is_gone_drops_out(impl, ctx):
    gone, = add_people("Gone")
    albums.set_album_shared_with(ctx, 2, [gone, 2])
    runtime.db().write(lambda c: c.execute("DELETE FROM People WHERE person_id = ?", (gone,)))
    assert albums.get_album(ctx, 2)["shared_with"] == [2]
