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

### CC-002 · Rulings from the first merges
- Asked by: C2, C3, C5, C6, C7 and C17, 2026-12-16
- Change:
  - ImportStaging gains `source_root_id` and `source_relative_path`. Steps open source
    files through `storage.resolve`; `source_path` stays as history.
  - ThumbnailCache gains `machine_id`; rows are per machine.
  - `core/shared/exiftool.py` always starts ExifTool with the shipped `exiftool.config`
    (the private XMP section). C6's process-wide EXIFTOOL_HOME workaround is removed.
  - `runtime.open_engine(path, ...)` opens a database and starts the engine, so C17 never
    imports `core.db`.
  - Engine start calls `register(runner)` in every `core/<module>/jobs.py`, and with
    `resume=True` continues interrupted jobs.
  - The filewriter `service.py` imports BatchResult.
  - `pyproject.toml` packages `api` and the config and schema files.
  - Ownership additions in BUILDERS.md:
    - C6 sets `written_to_file` in PhotoTags and PhotoMarks, and adds `tag_write`
      revision rows to UniquePhotos.
    - C2 writes `MetadataEvidence.file_hash`.
    - C3 may update `UnreliableDates.date_score` and `date_level` when it rescores.
  - Confirmed as built:
    - C5 keeps a photo Pending in UnreliableDates after approval while it still needs a look (D-02).
    - C12 calls `images.run_make_thumbnails` after an edit, to raise the version.
    - Only the phone size is WebP.
- Status: done

### CC-003 · Sending photos to the delete vault
- Asked by: vault, ratings and merge, 2026-12-16
- Change:
  - Engine-only `vault.run_send_to_vault(ctx, photo_ids, reason)`, returning BatchResult.
    The reason is one of deleted, red_x, rejected, duplicate or other.
  - Ratings' Delete marked photos and archive's reject send photos to the vault through it.
  - Merge's direct DeletedFiles writes are to switch to it.
  - The sample library gains a backup root (16), where audit exports go (Q-45).
- Status: done (the merge switch is pending)

### CC-004a · Serving map files
- Asked by: places (L3), 2026-12-16
- Change: `places.get_map_file(ctx, relative)` returns `{path, size}` for world.pmtiles,
  area/<id>.pmtiles or fonts/<font>/<range>.pbf. The web layer serves it as GET/HEAD
  /maps/<relative> with range requests, never under /api (api.routes.FILE_FUNCTIONS).
  The web layer keeps importing services only.
- Status: done
