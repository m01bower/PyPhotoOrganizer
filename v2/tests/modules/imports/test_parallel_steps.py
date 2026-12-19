"""The steps after reading run their per-file work on the import's worker pool: the results are the
same as one by one, and a restart in the middle of a parallel stage (filing) resumes correctly."""
from __future__ import annotations

import hashlib
import os
import threading

from core.archive import _filing
import core.archive.service as archive
from core.db import create_database
from core.db.connection import open_database
from core.imports import _job, _workers, service as imports
from core.jobs import service as jobs
from core.shared import fakes, runtime, storage
from tests import real_import
from tests.modules.imports.conftest import add_archive_root
from tests.photo_factory import make_photo


def _card(root):  # type: ignore[no-untyped-def]
    for i in range(9):
        make_photo(root / "Trip" / f"IMG_{i:04d}.jpg", taken=f"2019-06-{10 + i} 10:00:00")
    make_photo(root / "Backup" / "IMG_0000.jpg", seed="IMG_0000.jpg", taken="2019-06-10 10:00:00")   # a copy
    (root / "Trip" / "IMG_0001.myb").write_bytes(os.urandom(2 * 1024 * 1024))       # a large sidecar
    return root


def test_a_restart_in_the_middle_of_parallel_filing_resumes(tmp_path, ctx, monkeypatch):
    fakes.reset()
    runtime.start_engine(create_database(tmp_path / "p.db"), standins=set())
    try:
        add_archive_root(runtime.db(), tmp_path / "archive")
        card = _card(tmp_path / "card")
        monkeypatch.setattr(_job, "BATCH_SIZE", 3)
        monkeypatch.setattr(_workers, "worker_count", lambda speed, folder: 4)
        threads: set[str] = set()
        copy = _filing._copy

        def spy(f):  # type: ignore[no-untyped-def]
            threads.add(threading.current_thread().name)
            return copy(f)
        monkeypatch.setattr(_filing, "_copy", spy)
        calls, entered, go = [0], threading.Event(), threading.Event()
        file_step = archive.run_file_step

        def held(ctx, session_id, limit=100):  # type: ignore[no-untyped-def]
            calls[0] += 1
            if calls[0] == 2:                   # the second batch of filing: the test stops the job here
                entered.set()
                assert go.wait(10)
            return file_step(ctx, session_id, limit)
        monkeypatch.setattr(archive, "run_file_step", held)

        rid = imports.add_import_source(ctx, str(card), name="Card", kind="card")["root_id"]
        # no folders skipped: the card's Backup copy must reach filing as NotKept
        job_id = imports.start_import(ctx, {"sources": [{"root_id": rid}], "skip_folder_names": []})
        assert entered.wait(60)
        jobs.pause_job(ctx, job_id)
        go.set()
        runtime.jobs().wait(job_id, timeout=60)
        sid = runtime.db().query_one("SELECT session_id FROM ImportSession WHERE job_id = ?", (job_id,))[0]
        assert runtime.db().query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND step = 'filed'",
                                      (sid,))[0] == 6

        # the process dies: the job is left 'running' in the database
        runtime.db().write(lambda c: c.execute("UPDATE Jobs SET state = 'running' WHERE id = ?", (job_id,)))
        runtime.stop_engine()
        runtime.start_engine(open_database(tmp_path / "p.db"), standins=set())
        assert runtime.jobs().resume_interrupted() == [job_id]
        assert runtime.jobs().wait(job_id, timeout=60) == "succeeded"
        real_import.wait_for_background_jobs(job_id)         # its file writes go through a temporary file

        db = runtime.db()
        job = jobs.get_job(ctx, job_id)
        assert job["progress_done"] == job["progress_total"]
        assert any(t.startswith("import-work") for t in threads)              # filing ran on the pool
        rows = db.query("SELECT source_path, file_hash, status, step FROM ImportStaging WHERE session_id = ? "
                        "AND media_kind != 'sidecar'", (sid,))
        for r in rows:                                                       # hashed in parallel, hashed right
            assert r["file_hash"] == hashlib.sha256(open(r["source_path"], "rb").read()).hexdigest()
        assert sorted(r["status"] for r in rows if r["step"] == "filed") == ["Archived"] * 9 + ["NotKept"]
        files = [p for p in (tmp_path / "archive").rglob("*") if p.is_file()
                 and p.name != storage.FOLDER_MARK]                     # the folder's mark, written at the restart
        assert not [p for p in files if p.name.endswith(".part")]           # no temporary copy left behind
        assert sorted(p.suffix for p in files) == [".jpg"] * 9     # each filed once, no sidecar in the archive (CC-058)
        assert db.query_one("SELECT COUNT(DISTINCT photo_id) FROM UniquePhotos")[0] == 9
        assert db.query_one("SELECT COUNT(DISTINCT file_hash) FROM ThumbnailCache")[0] == 9
    finally:
        runtime.stop_engine()
