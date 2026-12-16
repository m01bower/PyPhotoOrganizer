"""Run the migration from a terminal: python -m core.migration <today's database> <version 2 database>.

What: create the version 2 database if it is not there yet, show what will be
copied and any blockers, run the migration job with progress, and print where
the report is.
Why: the operator runs the first real migration on a copy of today's database
(Spec 3, Testing) before any screen exists for it.
Outcome: exit code 0 when the report says everything matched and the sampled
files were found, 1 when something needs a look, 2 when it could not start.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError
from core.db import create_database, open_database
from core.migration import service as migration
from core.shared import runtime


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m core.migration", description=__doc__.split("\n\n")[0])
    parser.add_argument("old", help="today's database file (work on a copy)")
    parser.add_argument("new", help="the PyPhotoOrganizer 3.0 database to fill (created when it does not exist)")
    parser.add_argument("--preview", action="store_true", help="only show what would be copied")
    args = parser.parse_args(argv)
    new = Path(args.new).resolve()
    runtime.start_engine(open_database(new) if new.exists() else create_database(new), standins=set())
    ctx = RequestContext.new("migration")
    try:
        check = migration.preview_migration(ctx, str(Path(args.old).resolve()))
        print(f"{check['old_database_name']}: {check['photos']} file versions, {check['revision_chains']} photos")
        for t in check["tables"]:
            print(f"  {t['table']:<36} {t['rows']:>8}  {t['action']}")
        for b in check["blockers"]:
            print(f"BLOCKED: {b['table']} has {b['rows']} rows. {b['message']}.")
        if args.preview or not check["can_start"]:
            return 0 if check["can_start"] else 2
        job_id = migration.start_migration(ctx, str(Path(args.old).resolve()))
        while (job := runtime.jobs().get_job(ctx, job_id))["state"] in ("queued", "running", "cancelling"):
            print(f"\r  {job['progress_done']} / {job['progress_total'] or '?'}  {job['message'] or ''}"[:100]
                  .ljust(100), end="", flush=True)
            time.sleep(0.5)
        print()
        report = migration.get_migration_report(ctx, job_id)
        result = job["result"] or {}
        print(f"Migration {report['state']}. Report: {new.parent / result.get('report_file', '(none)')}")
        for e in job["errors"][:20]:
            print(f"  failed: {e['id']}: {e['reason']}")
        print("Everything matches." if report["ok"] else "SOMETHING NEEDS A LOOK: read the report.")
        return 0 if report["ok"] else 1
    except ServiceError as exc:
        print(f"{exc.code}: {exc.message} {exc.details or ''}", file=sys.stderr)
        return 2
    finally:
        runtime.stop_engine()


if __name__ == "__main__":
    sys.exit(main())
