"""CC-013: Settings › Keys keeps the changed keys in photo_review_state, audited, leaving its other keys."""
from __future__ import annotations

import json

import pytest

from core.contracts.context import RequestContext
from core.db import create_database
from core.settings import service as settings
from core.shared import fakes, runtime


@pytest.fixture
def db(tmp_path):
    fakes.reset()
    database = create_database(tmp_path / "settings.db")
    runtime.start_engine(database, standins=set())
    yield database
    runtime.stop_engine()


def test_bindings_are_audited_and_keep_the_rest_of_the_state(db):
    ctx = RequestContext.new("test")
    db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET photo_review_state = ? WHERE id = 1",
                                 (json.dumps({"splitter": [1, 2]}),)))
    settings.set_key_bindings(ctx, {"red_x": "X"})
    settings.set_key_bindings(ctx, {"red_x": "X"})            # the same again: nothing recorded
    state = json.loads(db.query_one("SELECT photo_review_state FROM DatabaseMetadata")[0])
    assert state == {"splitter": [1, 2], "key_bindings": {"red_x": "X"}}
    rows = db.query("SELECT old_value, new_value FROM ChangeLog WHERE field = 'key_bindings'")
    assert [(json.loads(r[0]), json.loads(r[1])) for r in rows] == [({}, {"red_x": "X"})]
