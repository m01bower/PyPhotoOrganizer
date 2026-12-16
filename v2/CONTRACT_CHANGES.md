# Contract changes

The schema (`core/db/schema.sql`), the shared shapes and errors (`core/contracts/`), the
shared parts (`core/shared/`) and every `core/<module>/service.py` signature are **frozen**
once the operator approves phase 1. A builder who needs one changed does not change it:
they add an entry here and keep building against the current contract or their stand-in.

The architect decides each entry. An approved change is made by the architect in one
commit that updates the contract, the stand-in and the contract tests together, and
names the entry.

## How to ask

Copy this block to the end of the file:

```
### CC-nnn · <short title>
- Asked by: <module>, <date>
- Change: <the exact signature, shape, column, error code or job type>
- Why: <what cannot be built without it>
- Who calls it / who is affected: <modules and screens>
- Status: asked | approved | refused (reason) | done (commit)
```

## Entries

### CC-001 · Engine-only import steps and cross-module calls
- Asked by: the architect, 2026-12-16, before the first builders started
- Change:
  - Engine-only `run_` functions (never published by C17): copies.run_filter_step,
    run_hash_step and run_group_step; dates.run_score_step; merge.run_choose_step and
    run_merge_step; archive.run_file_step, run_finish_step and run_refile_photos;
    images.run_make_thumbnails; filewriter.run_queue_writes.
  - The StepProgress shape.
  - ImportStaging gains the columns `step` and `problem`.
  - `run_` joins the allowed verbs.
  - core/shared/exiftool.py, the one ExifTool wrapper.
- Why: the import job (C1) has to drive steps 3 to 10, which belong to other modules,
  through their service.py. C11, C5 and C12 also need refiling, thumbnails and file
  writes from other modules.
- Who calls it: C1's import job; C5, C11 and C12.
- Status: done
