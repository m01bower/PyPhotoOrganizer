"""Job handlers of C3, registered at engine start so an interrupted check resumes, and the look for dates
beside photos dated only by their file date (_found, CC-057), and the rescore of photos waiting in Needs review
that were scored under older rules (CC-066)."""
from __future__ import annotations

from core.dates import _check
from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    _check.register(runner)
    from core.dates import _found, _recheck, _run
    _found.find_at_start()
    _run.rescore_older_rules_at_start()
    _recheck.recheck_at_start()          # accepted photos scored under older rules, once (CC-094)
