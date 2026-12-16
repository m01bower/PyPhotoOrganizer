"""C9 tests: the real albums module on a copy of the sample library, every other module from its
stand-in. The filters stand-in (C8) keeps saved filters in memory, so the ones it creates are also
written to SavedQueries here (as the real C8 does), for the Albums foreign keys."""
from __future__ import annotations

import json

import pytest

from core.db.connection import utc_now
from core.shared import fakes, runtime

OTHER_MODULES = {"albumexport", "audit", "checkout", "copies", "dates", "edits", "filewriter", "filters",
                 "images", "imports", "jobs", "merge", "migration", "places", "ratings", "review", "settings",
                 "similar", "storage", "underwater", "utilities", "vault"}


@pytest.fixture
def impl(tmp_path, monkeypatch, sample_library_template):
    """The contract tests' `impl`, here: real albums, everything else from its stand-in."""
    import core.filters.standin as filters_standin
    from tests import sample_library

    fakes.reset()
    database = sample_library.install(sample_library_template, tmp_path)
    made = filters_standin.create_saved_filter

    def create_saved_filter(ctx, name, filter, description=None, group_by=None, sort=None):  # type: ignore[no-untyped-def]
        saved = made(ctx, name, filter, description, group_by, sort)
        runtime.db().write(lambda c: c.execute(
            "INSERT INTO SavedQueries (id, name, query_json, created_date) VALUES (?, ?, ?, ?)",
            (saved["filter_id"], saved["name"], json.dumps(saved["filter"]), utc_now())))
        return saved

    monkeypatch.setattr(filters_standin, "create_saved_filter", create_saved_filter)
    runtime.start_engine(database, standins=OTHER_MODULES)
    yield "real"
    runtime.stop_engine()


@pytest.fixture
def db(impl):
    return runtime.db()
