"""L9 after the copy: every archive file read as 3.0's import reads it (CC-014), on the made-up
version 1 sample (tests/contracts/sample_v1.py: small made-up photos, never the operator's)."""
from __future__ import annotations

from core.jobs import service as jobs
from core.migration import _archive_read
from core.migration import service as migration
from core.shared import runtime
from tests.modules.migration.conftest import fingerprint
from tests.modules.migration.test_migration import migrate, q, v1_write


def _ids() -> dict[str, int]:
    return {r["file_hash"]: r["photo_id"] for r in q("SELECT file_hash, photo_id FROM UniquePhotos")}


def test_fields_and_dates_come_from_the_archive_files(engine, ctx, old):
    job, report = migrate(ctx, old)
    h, ids = old.hashes, _ids()
    read = report["archive_read"]
    assert read == job["result"]["archive_read"]
    assert read["files"] == 7 and read["failed"] == 0          # every version outside the vault (p7 is in it)
    f = q("SELECT * FROM PhotoFields WHERE photo_id = ?", (ids[h["p1"]],))[0]
    assert (f["camera_make"], f["camera_model"], f["width"], f["height"]) == ("Canon", "EOS 80D", 120, 90)
    assert f["taken_local"] == "2019-06-14"                    # the archived date stays
    assert read["with_camera"] == 5 and read["with_size"] == 5  # p1, p2, p3, p5, p6 (the sample video has none)
    up = q("SELECT date_score, date_level, date_precision FROM UniquePhotos WHERE file_hash = ?", (h["p1"],))[0]
    assert up["date_level"] is not None and up["date_precision"] == "time"
    assert q("SELECT COUNT(*) AS n FROM DateEvidence WHERE photo_id = ?", (ids[h["p1"]],))[0]["n"] > 0
    s = q("SELECT status, step, os_modified FROM ImportStaging WHERE session_id = ?",
          (_archive_read.session_id(job["job_id"]),))
    assert {(r["status"], r["step"]) for r in s} == {("Archived", "filed")} and all(r["os_modified"] for r in s)
    assert q("SELECT status, source_device FROM ImportSession WHERE session_id = ?",
             (_archive_read.session_id(job["job_id"]),)) == [{"status": "finished",
                                                              "source_device": _archive_read.SESSION_NAME}]


def test_needs_review_as_an_import_and_corrected_dates_stay(engine, ctx, old):
    job, report = migrate(ctx, old)
    h = old.hashes
    review = {r["file_hash"]: r for r in q("SELECT * FROM UnreliableDates")}
    assert review[h["v4"]]["review_status"] == "Pending" and review[h["v4"]]["date_level"] == 5   # no date found
    assert review[h["v4"]]["original_date"] == "2020-01-02"                # the date it is filed under
    assert review[h["p3"]]["date_level"] == 5 and len([r for r in q("SELECT file_hash FROM UnreliableDates")
                                                       if r["file_hash"] == h["p3"]]) == 1   # its 2.x row, updated
    for key, status in (("p5", "Corrected"), ("p6", "Reorganized")):         # corrected in 2.x: never replaced
        assert review[h[key]]["review_status"] == status and review[h[key]]["date_level"] is None
        assert q("SELECT date_level FROM UniquePhotos WHERE file_hash = ?", (h[key],)) == [{"date_level": None}]
    read = report["archive_read"]
    assert read["to_review"] == 1 and read["filed_elsewhere"] == 0 and read["kept_dates"] == 2
    assert sum(read["levels"]) == 4 and read["levels"][4] == 2               # p1, p2 scored; p3 and v4 level 5


def test_a_missing_archive_file_fails_and_the_rest_go_on(engine, ctx, old):
    (old.place("archive") / "2019/06/14/IMG_0001.jpg").unlink()
    job_id = migration.start_migration(ctx, str(old.db))
    assert runtime.jobs().wait(job_id, timeout=60) == "succeeded"
    read = migration.get_migration_report(ctx, job_id)["archive_read"]
    assert read["failed"] == 1 and read["files"] == 7 and read["with_camera"] == 4


def test_paused_while_reading_resumes_where_it_stopped(engine, ctx, old, monkeypatch):
    monkeypatch.setattr(_archive_read, "BATCH_SIZE", 1)
    monkeypatch.setattr(_archive_read, "worker_count", lambda: 1)
    real = _archive_read.imports.run_read_step
    calls = {"n": 0}

    def read_step(c, sid, limit):
        calls["n"] += 1
        if calls["n"] == 2:
            runtime.jobs().pause_job(ctx, c.job_id)
        return real(c, sid, limit)
    monkeypatch.setattr(_archive_read.imports, "run_read_step", read_step)
    job_id = migration.start_migration(ctx, str(old.db))
    assert runtime.jobs().wait(job_id, timeout=60) == "paused"
    partial = migration.get_migration_report(ctx, job_id)
    assert partial["archive_read"] is None and partial["tables"]          # copied; reading not finished
    assert jobs.get_job(ctx, job_id)["message"] == "Reading the archive's files"
    runtime.jobs().resume_job(ctx, job_id)
    assert runtime.jobs().wait(job_id, timeout=60) == "succeeded"
    read = migration.get_migration_report(ctx, job_id)["archive_read"]
    assert read["files"] == 7 and read["failed"] == 0 and read["with_camera"] == 5
    assert q("SELECT COUNT(*) AS n FROM MetadataEvidence WHERE tag_name = 'Make'")[0]["n"] == 6   # each file read once


def test_a_photo_filed_under_another_date_is_flagged_never_moved(engine, ctx, old):
    v1_write(old, f"UPDATE UniquePhotos SET create_datetime = '2019-06-20', create_day = '20' "
                  f"WHERE file_hash = '{old.hashes['p1']}'")        # 2.x filed it under another day than its EXIF
    before = fingerprint(old.folder)
    _, report = migrate(ctx, old)
    row = q("SELECT * FROM UnreliableDates WHERE file_hash = ?", (old.hashes["p1"],))
    assert len(row) == 1 and row[0]["flag_reason"] == "filed under a different date"
    assert row[0]["review_status"] == "Pending" and row[0]["date_level"] == 2        # Quick review shows it
    assert row[0]["original_date"] == "2019-06-20" and row[0]["suggested_date"].startswith("2019-06-14")
    assert q("SELECT date_level FROM UniquePhotos WHERE file_hash = ?", (old.hashes["p1"],)) == [{"date_level": 1}]
    assert q("SELECT relative_path FROM UniquePhotos WHERE file_hash = ?",
             (old.hashes["p1"],)) == [{"relative_path": "2019/06/14/IMG_0001.jpg"}]
    assert fingerprint(old.folder) == before                                     # nothing moved or changed
    assert report["archive_read"]["filed_elsewhere"] == 1 and report["archive_read"]["to_review"] == 2
