# PyPhotoOrganizer version 2: the engine

This folder holds version 2 while it is built. Today's app, in the folder above, is left
untouched and keeps working until the migration (L9) moves its database across.

The design is in `../docs/v2/` (Specs 1 to 7 and the screen design). Spec 5 is the build plan.

## Layout

| Folder | What it holds |
|---|---|
| `core/contracts/` | Shapes, error codes, request context and paging every contract uses |
| `core/db/` | The schema (`schema.sql`) and the connection rules (WAL, busy wait, batches) |
| `core/shared/` | Architect-owned parts: the job runner, the audit route, storage roots, feature switches, the stand-in switch, the shared sample library |
| `core/jobs/` | Job status and control (get, list, cancel, pause, resume) |
| `core/<module>/service.py` | A module's contract: the only thing other modules and the web layer may import |
| `core/<module>/standin.py` | A working fake of that contract with sample data |
| `tests/contracts/` | Contract tests; each runs against the stand-in and against the real code |
| `tests/architecture/` | Checks that enforce the style guide and the import rules |
| `docs/PHASE1_DECISIONS.md` | Decisions where the specs left a gap |
| `CONTRACT_CHANGES.md` | How a builder asks for a frozen contract to change |

## Rules for builders

1. Build the real code behind your module's `service.py`, in your own folder. Do not change
   a signature, a shape or an error code; ask in `CONTRACT_CHANGES.md`.
2. Use another module only through `core.<other>.service`. Never import its other files,
   and never read its tables directly.
3. Every change goes through `core.shared.audit_route.record_change` in the same
   transaction. Setting a value that is already there records nothing and is not counted.
4. Long work is a job: `start_` functions submit to the runner and return the job ID. Save a
   checkpoint about every 100 photos and stop when `should_stop()` says so.
5. Store files as a root ID and a relative path; find them with `core.shared.storage.resolve`.
6. Optional features begin with `core.shared.features.require_feature`.
7. Replace each `raise NotBuilt(...)` with the real code. The contract tests then run
   against your code as well as the stand-in, and both must pass.

## The web layer (C17)

`python -m api --db <path> [--standins all] [--port 0]`, run from `v2/`, opens the database
with `core.shared.runtime.open_engine`. It serves every contract function at
`POST /api/v1/<module>/<function>`, except the engine-only `run_` functions, and prints one
JSON line when ready: `{"event": "ready", "url", "port", "key", "launch_url"}`.

Besides the codes in `core.contracts.errors`, the web layer answers 500 `INTERNAL_ERROR`
(a bug; only a request ID is returned) and 501 `NOT_BUILT` (a function whose module is
still a stand-in-only contract).

## Running

```bash
cd v2
../.venv/bin/python -m pip install -e '.[test]'   # once
../.venv/bin/python -m pytest -q
```

Set `PYPHOTO_STANDINS` to `all`, or to a comma-separated list of modules, to serve those
modules from their stand-ins (for example, while building screens before the engine is done).
