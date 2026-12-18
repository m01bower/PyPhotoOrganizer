"""Opt-in speed checks: absolute time limits that only hold on a quiet machine.

The default suite checks the work instead (no second decode, a reduced decode); these check the
time it takes. Run them on a quiet machine from v2/:
    PYPHOTO_PERF=1 ../.venv/bin/python -m pytest -p no:cacheprovider tests/perf
"""
from __future__ import annotations

import os

import pytest

perf_only = pytest.mark.skipif(os.environ.get("PYPHOTO_PERF") != "1",
                               reason="absolute time limit, true only on a quiet machine: set PYPHOTO_PERF=1")
