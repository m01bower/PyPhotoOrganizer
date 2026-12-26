"""C1's job handlers, registered at engine start (CC-002), so an import interrupted by a restart
resumes before anyone calls the module again; and the one-time absorbing of sidecars kept as files
(_absorb, CC-058)."""
from __future__ import annotations

from core.shared.jobs import JobRunner


def register(runner: JobRunner) -> None:
    from core.imports import _job
    runner.register("import", _job.handle, resumable=True)
    runner.register("auto_import", _job.handle_watched, resumable=True)
    from core.imports import _absorb
    _absorb.absorb_at_start()
    from core.imports import _damaged
    _damaged.sync_at_start()        # damaged files asked about in Needs review, those imported before too (CC-103)
