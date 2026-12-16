"""CC-004 for C1: a source's owner (audited), Watched folders, and waiting copies counting as checked copies."""
from __future__ import annotations

import json

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.imports import service as imports
from core.jobs import service as jobs
from core.shared import runtime
from tests.photo_factory import make_photo


def _wait(ctx, job_id):  # type: ignore[no-untyped-def]
    """Wait for an import; then file what it staged, as the stand-in steps 3 to 10 leave it Staged."""
    assert runtime.jobs().wait(job_id) == "succeeded", jobs.get_job(ctx, job_id)
    runtime.db().write(lambda c: c.execute("UPDATE ImportStaging SET status = 'Archived' WHERE status = 'Staged'"))
    return jobs.get_job(ctx, job_id)


def test_source_owner_is_audited_once(engine, source, ctx):
    anna = engine.write(lambda c: c.execute("INSERT INTO People (name, created_timestamp) VALUES ('Anna', '2026')")
                        .lastrowid)
    assert imports.set_source_owner(ctx, source, anna)["owner_id"] == anna
    imports.set_source_owner(ctx, source, anna)                       # the same again: nothing recorded
    rows = engine.query("SELECT target_type, target_id, old_value, new_value FROM ChangeLog WHERE field = 'owner_id'")
    assert [(r[0], r[1], json.loads(r[2]), json.loads(r[3])) for r in rows] == [("storage_root", str(source), 1, anna)]
    with pytest.raises(ServiceError) as e:
        imports.set_source_owner(ctx, source, 999)
    assert e.value.code is ErrorCode.NOT_FOUND
    assert engine.query_one("SELECT owner_id FROM SourceDirectories WHERE root_id = ?", (source,))[0] == anna


def test_watched_folders_imports_only_sources_with_new_files(engine, source, ctx, tmp_path):
    empty = tmp_path / "Empty phone"
    empty.mkdir()
    idle = imports.add_import_source(ctx, str(empty), name="Empty phone")["root_id"]
    gone = tmp_path / "Old laptop"
    make_photo(gone / "a.jpg")
    laptop = imports.add_import_source(ctx, str(gone), name="Old laptop")["root_id"]
    off = tmp_path / "Switched off"
    make_photo(off / "b.jpg")
    disabled = imports.add_import_source(ctx, str(off), name="Switched off")["root_id"]
    engine.write(lambda c: c.execute("UPDATE SourceDirectories SET enabled = 0 WHERE root_id = ?", (disabled,)))
    (gone / "a.jpg").unlink()
    gone.rmdir()

    job = _wait(ctx, imports.start_watched_folders(ctx))
    assert job["type"] == "auto_import"
    roots = [imports.get_import_session(ctx, sid)["source_root_id"] for sid in job["result"]["session_ids"]]
    assert roots == [source]                                          # not the empty, gone or disabled ones
    assert [(f["id"], f["code"]) for f in job["result"]["failed"]] == [(laptop, "PRECONDITION_FAILED")]
    assert idle not in roots

    again = _wait(ctx, imports.start_watched_folders(ctx))            # nothing new now
    assert again["result"]["session_ids"] == []


def test_watched_folders_waits_for_a_running_import(engine, source, ctx):
    first = imports.start_import(ctx, {"sources": [{"root_id": source}]})
    with pytest.raises(ServiceError) as e:
        imports.start_watched_folders(ctx)
    assert e.value.code is ErrorCode.CONFLICT
    _wait(ctx, first)


def test_a_waiting_photo_needs_its_staging_copy(engine, source, ctx):
    [sid] = _wait(ctx, imports.start_import(ctx, {"sources": [{"root_id": source}]}))["result"]["session_ids"]
    engine.write(lambda c: c.execute("UPDATE ImportStaging SET status = 'Queued', staging_root_id = NULL "
                                     "WHERE id = (SELECT MIN(id) FROM ImportStaging WHERE session_id = ? "
                                     "AND status != 'Skipped' AND status != 'Unpaired')", (sid,)))
    assert not imports.get_import_session(ctx, sid)["safe_to_delete_originals"]
    root = engine.query_one("SELECT id FROM StorageRoots WHERE kind = 'archive'")[0]
    engine.write(lambda c: c.execute("UPDATE ImportStaging SET staging_root_id = ?, staging_relative_path = 'x.jpg' "
                                     "WHERE session_id = ? AND status = 'Queued'", (root, sid)))
    s = imports.get_import_session(ctx, sid)
    assert s["state"] == "waiting_for_approval" and s["safe_to_delete_originals"]
