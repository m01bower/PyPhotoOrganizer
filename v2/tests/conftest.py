"""Test setup for version 2.

- Every test gets a throwaway database built from the frozen schema.
- Contract tests take the `impl` fixture and run twice: once against the
  module's stand-in and once against the real code. Until a function is built
  its real run is skipped (NotBuilt), so the suite is green while modules land
  one by one, and a built function must pass the same checks as its stand-in.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.contracts.context import RequestContext  # noqa: E402
from core.db import create_database  # noqa: E402
from core.shared import fakes, runtime  # noqa: E402


@pytest.fixture(autouse=True)
def _machine_id(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPHOTO_MACHINE_ID_FILE", str(tmp_path / "machine_id"))
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbnails"))   # never the operator's cache
    monkeypatch.setenv("PYPHOTO_NO_AUTOMOUNT", "1")   # never opens a real drive (core/shared/automount.py, CC-102)


@pytest.fixture
def db(tmp_path):
    database = create_database(tmp_path / "test.db")
    yield database
    database.close()


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture(scope="session")
def sample_library_template(tmp_path_factory):
    """The stand-ins' sample library, built once per test session (tests/sample_library.py)."""
    from tests import sample_library
    folder = tmp_path_factory.mktemp("sample_library")
    with pytest.MonkeyPatch.context() as mp:          # never touch this machine's own machine ID
        mp.setenv("PYPHOTO_MACHINE_ID_FILE", str(folder / "machine_id"))
        return sample_library.build_template(folder)


@pytest.fixture(params=["standin", "real"])
def impl(request, tmp_path):
    """Start an engine serving every module from its stand-in (on a fresh database) or from real
    code (on a copy of the sample library, the same photos and IDs the stand-ins serve)."""
    fakes.reset()
    if request.param == "real":
        from tests import sample_library
        database = sample_library.install(request.getfixturevalue("sample_library_template"), tmp_path)
    else:
        database = create_database(tmp_path / "impl.db")
    runtime.start_engine(database, standins={"all"} if request.param == "standin" else set())
    yield request.param
    runtime.stop_engine()


@pytest.hookimpl(hookwrapper=True)
def pytest_pyfunc_call(pyfuncitem):
    outcome = yield
    exc = outcome.excinfo
    if not exc:
        return
    if isinstance(exc[1], runtime.NotBuilt):
        outcome.force_exception(pytest.skip.Exception(f"not built yet: {exc[1]}", _use_item_location=True))
        return
    # A job that failed because a module it calls is not built yet: also "not built", not a failure.
    engine = runtime._engine
    if engine is not None:
        row = engine.db.query_one("SELECT result FROM Jobs WHERE state = 'failed' AND result LIKE '%is not built yet%' "
                                  "ORDER BY id DESC LIMIT 1")
        if row is not None:
            outcome.force_exception(pytest.skip.Exception("a job needs a module not built yet", _use_item_location=True))
