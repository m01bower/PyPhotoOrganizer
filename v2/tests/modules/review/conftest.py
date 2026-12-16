"""C11 module tests run on the sample library with real code for every module."""
from __future__ import annotations

import pytest

import core.filewriter.service as filewriter
from core.shared import fakes, runtime


@pytest.fixture
def lib(tmp_path, sample_library_template, monkeypatch):
    """The sample library (tests/sample_library.py) with the real engine; date writes are captured,
    not run, so no ExifTool job runs behind the test. Yields the list of queued writes."""
    from tests import sample_library
    fakes.reset()
    database = sample_library.install(sample_library_template, tmp_path)
    runtime.start_engine(database, standins=set())
    queued: list[tuple[list[int], list[str]]] = []
    monkeypatch.setattr(filewriter, "run_queue_writes",
                        lambda ctx, ids, fields: queued.append((sorted(ids), fields)) or {"changed": len(ids),
                                                                                         "failed": []})
    yield queued
    runtime.stop_engine()
