"""The contract tests' checks, run against the real filter engine on the sample library written into the database.

The contract tests' own real runs start from an empty database until the integration builder's sample loader
lands; this runs the same checks now.
"""
from __future__ import annotations

import inspect

import pytest

from tests.contracts import test_filters as contract

CHECKS = [f for name, f in inspect.getmembers(contract, inspect.isfunction) if name.startswith("test_")]


@pytest.mark.parametrize("check", CHECKS, ids=[f.__name__ for f in CHECKS])
def test_contract_check(check, sample_db, ctx):
    check("real", ctx)
