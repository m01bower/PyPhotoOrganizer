"""Fixtures for the filter engine's own tests: the real filters module on a database built by library.py.

Modules that are not built yet (albums) are served from their stand-ins.
"""
from __future__ import annotations

import pytest

from core.db import create_database
from core.shared import fakes, runtime
from tests.modules.filters import library


@pytest.fixture
def engine_db(tmp_path):
    """A running engine on an empty database (real filters, albums from its stand-in)."""
    fakes.reset()
    database = create_database(tmp_path / "filters.db")
    runtime.start_engine(database, standins={"albums"})
    yield database
    runtime.stop_engine()


@pytest.fixture
def sample_db(engine_db):
    """The engine with the shared 48-photo sample library written into its database."""
    library.sample(engine_db)
    return engine_db
