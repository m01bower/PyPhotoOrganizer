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


@pytest.fixture
def db(tmp_path):
    database = create_database(tmp_path / "test.db")
    yield database
    database.close()


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture(params=["standin", "real"])
def impl(request, tmp_path):
    """Start an engine on a fresh database, serving every module from its stand-in or from real code."""
    fakes.reset()
    database = create_database(tmp_path / "impl.db")
    runtime.start_engine(database, standins={"all"} if request.param == "standin" else set())
    yield request.param
    runtime.stop_engine()


@pytest.hookimpl(hookwrapper=True)
def pytest_pyfunc_call(pyfuncitem):
    outcome = yield
    exc = outcome.excinfo
    if exc and isinstance(exc[1], runtime.NotBuilt):
        outcome.force_exception(pytest.skip.Exception(f"not built yet: {exc[1]}", _use_item_location=True))
