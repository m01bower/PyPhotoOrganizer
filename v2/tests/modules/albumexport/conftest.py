"""L1 tests: every module real, on a copy of the sample library; secrets in an in-memory keyring and
Google Photos faked (tests/modules/albumexport/fakes.py)."""
from __future__ import annotations

import pytest

from core.shared import fakes, runtime
from tests.modules.albumexport.fakes import keyring_and_google  # noqa: F401 - fixture


@pytest.fixture
def engine(tmp_path, sample_library_template):
    from tests import sample_library
    fakes.reset()
    database = sample_library.install(sample_library_template, tmp_path)
    runtime.start_engine(database, standins=set())
    yield runtime.db()
    runtime.stop_engine()
