"""Merge tests run the real merge on a fresh database; the file writer, which the merge only
asks to queue writes, is served from its stand-in."""
from __future__ import annotations

import pytest

from core.db import create_database
from core.shared import exiftool, fakes, runtime


@pytest.fixture
def engine(tmp_path):
    if not exiftool.available():
        pytest.skip("ExifTool not installed")
    fakes.reset()
    runtime.start_engine(create_database(tmp_path / "merge.db"), standins={"filewriter"})
    yield runtime.db()
    runtime.stop_engine()
