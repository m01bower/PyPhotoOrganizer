"""Fixtures for the filter engine's own tests: the real filters module on a database built by library.py,
or on the shared sample library (tests/sample_library.py).

Modules that are not built yet (albums) are served from their stand-ins.
"""
from __future__ import annotations

import pytest

from core.db import create_database
from core.shared import fakes, runtime


@pytest.fixture
def engine_db(tmp_path):
    """A running engine on an empty database (real filters, albums from its stand-in)."""
    fakes.reset()
    database = create_database(tmp_path / "filters.db")
    runtime.start_engine(database, standins={"albums"})
    yield database
    runtime.stop_engine()


@pytest.fixture
def sample_db(tmp_path, sample_library_template):
    """A running engine on a copy of the shared sample library (real filters, albums from its stand-in)."""
    from tests import sample_library
    fakes.reset()
    runtime.start_engine(sample_library.install(sample_library_template, tmp_path), standins={"albums"})
    yield runtime.db()
    runtime.stop_engine()
