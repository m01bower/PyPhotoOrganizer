"""Fixtures for L9 tests: the real migration module over a new, empty version 2 database, and a made-up
version 1 database with its archive (tests/contracts/sample_v1.py). Never the operator's own database."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.db import create_database
from core.shared import fakes, runtime
from tests.contracts import sample_v1


@pytest.fixture
def engine(tmp_path):
    fakes.reset()
    (tmp_path / "new").mkdir()
    yield runtime.start_engine(create_database(tmp_path / "new" / "v2.db"), standins=set())
    runtime.stop_engine()


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def old(tmp_path) -> sample_v1.Sample:
    return sample_v1.build(tmp_path / "old")


def fingerprint(folder: Path) -> dict[str, str]:
    """Every file under folder and its SHA-256: the old database and the archive must not change."""
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}
