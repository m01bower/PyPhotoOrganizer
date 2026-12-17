"""L9 defects found by the scale runs (big_v1, big_run), one test each."""
from __future__ import annotations

from pathlib import Path

from core.jobs import service as jobs
from core.migration import _archive_read, _old, _run
from core.migration import service as migration
from core.shared import runtime
from tests.modules.migration import big_run, big_v1


def _norm_folder(path: str) -> str:
    return path.replace("\\", "/").rpartition("/")[0]


def test_camera_gps_is_put_on_the_map(engine, ctx, tmp_path):
    # Was: the archive read stored the GPS it found but nothing placed it, so the map stayed empty until the
    # app was started again.
    big = big_v1.build(tmp_path / "old", photos=120, albums=8, big_album=30)
    job, report, _ = big_run.run(ctx, big)
    assert job["state"] == "succeeded"
    place = runtime.db().query_one("SELECT id, state FROM Jobs WHERE type = 'place_photos'")
    assert place is not None and place["state"] == "succeeded"
    placed = {r[0]: (r[1], r[2]) for r in runtime.db().query(
        "SELECT photo_id, latitude, longitude FROM PhotoGPS WHERE status = 'approved' AND method = 'camera'")}
    ids = {r[0]: r[1] for r in runtime.db().query("SELECT file_hash, photo_id FROM UniquePhotos")}
    vault = {r[0] for r in runtime.db().query("SELECT file_hash FROM DeletedFiles WHERE is_restored = 0")}
    want = {ids[c[-1]]: big.truth[c[-1]].gps for c in big.chains if big.truth[c[-1]].gps and c[-1] not in vault}
    assert want and set(placed) == set(want)
    for pid, (lat, lon) in want.items():
        assert abs(placed[pid][0] - lat) < 1e-5 and abs(placed[pid][1] - lon) < 1e-5
    text = (Path(runtime.db().path).parent / job["result"]["report_file"]).read_text(encoding="utf-8")
    assert f"job {place['id']} placed them" in text


def test_nothing_of_the_migration_writes_while_the_places_job_runs(engine, ctx, tmp_path):
    # Was: the places job was started and the migration went on to its last writes at once. The places job
    # writes back to back, so at 10,000 photos those writes stayed busy until they gave up, and the migration
    # job was left 'running' for good. Now the migration writes everything first, then waits for the job.
    big = big_v1.build(tmp_path / "old", photos=120, albums=8, big_album=30)
    job, report, _ = big_run.run(ctx, big)
    assert job["state"] == "succeeded"
    db = runtime.db()
    mig = db.query_one("SELECT id, finished_timestamp FROM Jobs WHERE type = 'migration'")
    place = db.query_one("SELECT started_timestamp, finished_timestamp FROM Jobs WHERE type = 'place_photos'")
    session = db.query_one("SELECT end_timestamp FROM ImportSession WHERE session_id = ?", (f"migration-{mig[0]}",))
    assert session[0] <= place["started_timestamp"] and place["finished_timestamp"] <= mig["finished_timestamp"]
    assert job["result"]["archive_read"]["files"] > 0


def test_dates_are_scored_folder_by_folder_in_large_batches(engine, ctx, tmp_path, monkeypatch):
    # Was: batches of 100 photos taken across every source folder, and each batch reads every file of each folder
    # it touches, so scoring grew with the square of the archive (11 minutes for 10,000 photos).
    big = big_v1.build(tmp_path / "old", photos=420, albums=8, big_album=30)
    import core.dates.service as dates
    real = dates.run_score_step
    calls: list[tuple[int, str | None]] = []

    def spy(c, sid, limit=100):
        job = runtime.db().query_one("SELECT message FROM Jobs WHERE type = 'migration'")
        calls.append((limit, job[0]))
        return real(c, sid, limit)
    monkeypatch.setattr(dates, "run_score_step", spy)
    job, _, _ = big_run.run(ctx, big)
    assert job["state"] == "succeeded"
    assert [limit for limit, _ in calls] == [500]
    assert (_archive_read.score_batch(11_000), _archive_read.score_batch(55_000),
            _archive_read.score_batch(200_000)) == (550, 2_750, 5_000)
    assert calls[0][1] == _archive_read.LABELS["score"]         # the phase shows before its first call ends
    rows = runtime.db().query("SELECT photo_id, source_path FROM ImportStaging WHERE session_id = ? ORDER BY id",
                              (_archive_read.session_id(job["job_id"]),))
    first: dict[int, str] = {}
    for r in rows:
        first.setdefault(r["photo_id"], _norm_folder(r["source_path"]))
    order = [first[r["photo_id"]] for r in rows]
    assert order == sorted(order)                               # one folder after the other
    seen: list[int] = []
    for r in rows:                                              # a photo's versions together
        if not seen or seen[-1] != r["photo_id"]:
            assert r["photo_id"] not in seen
            seen.append(r["photo_id"])


def test_the_snapshot_stays_until_the_archive_step_is_saved(engine, ctx, old, monkeypatch):
    # Was: the snapshot was removed before the checkpoint that no longer needs it was saved, so a crash in
    # between left a job that could not resume (it went back to a copy step without its snapshot).
    from core.shared.jobs import JobHandle
    real = JobHandle.save_checkpoint
    there: list[bool] = []

    def save(self, checkpoint):
        if checkpoint.get("step") == _archive_read.STEP and "phase" not in checkpoint:
            there.append(_old.work_folder(_run._v2_path(), self.params["token"]).is_dir())
        real(self, checkpoint)
    monkeypatch.setattr(JobHandle, "save_checkpoint", save)
    job_id = migration.start_migration(ctx, str(old.db))
    assert runtime.jobs().wait(job_id, timeout=60) == "succeeded", jobs.get_job(ctx, job_id)
    assert there == [True]
    assert not (Path(runtime.db().path).parent / ".v2.db.migration").exists()     # and removed after
