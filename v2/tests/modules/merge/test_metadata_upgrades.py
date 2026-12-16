"""Metadata upgrades: a better copy found at import replaces the archived file through the archive
writer; the old file goes to the Prior Revision Archive, and a photo whose date the operator decided
is never replaced."""
from __future__ import annotations

import hashlib

from core.db.connection import utc_now
from core.jobs import service as jobs
from core.merge import service as merge
from core.shared import runtime, storage
from tests.modules.merge import _data
from tests.photo_factory import make_photo


def _located(engine, tmp_path, kind: str) -> int:
    (tmp_path / kind).mkdir(exist_ok=True)

    def add(c):  # type: ignore[no-untyped-def]
        rid = c.execute("INSERT INTO StorageRoots (kind, name, created_timestamp) VALUES (?, ?, ?)",
                        (kind, kind, utc_now())).lastrowid
        c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                  (rid, storage.machine_id(), str(tmp_path / kind)))
        return rid
    return engine.write(add)


def _setup(engine, tmp_path, name: str, card: int, session: str) -> tuple[int, int, bytes]:
    """An archived photo (score 95) and a better copy of it on a card (score 99), set aside at import."""
    root = engine.query_one("SELECT id FROM StorageRoots WHERE kind = 'archive'")[0]
    pid = _data.archived(tmp_path, root, name)
    rel = _data.rows("SELECT relative_path FROM UniquePhotos WHERE photo_id = ?", (pid,))[0][0]
    _data.copy(session, tmp_path / "archive" / rel, pid=pid, group=name, score=95, kept=True, status="Archived",
               step="filed")
    better = make_photo(tmp_path / "source" / f"DCIM/{name}", size=(1600, 1200), seed=name)
    cid = _data.copy(session, better, pid=pid, group=name, score=99, status="NotKept", step="filed")
    engine.write(lambda c: c.execute("UPDATE ImportStaging SET source_root_id = ?, source_relative_path = ? "
                                     "WHERE id = ?", (card, f"DCIM/{name}", cid)))
    return pid, cid, better.read_bytes()


def test_upgrades_replace_the_file_and_protect_operator_dates(engine, ctx, tmp_path):
    _data.roots(tmp_path)
    _located(engine, tmp_path, "prior_revision")
    card = _located(engine, tmp_path, "source")
    s = _data.session()
    pid, cid, new_bytes = _setup(engine, tmp_path, "A.jpg", card, s)
    kept_pid, kept_cid, _ = _setup(engine, tmp_path, "B.jpg", card, s)
    engine.write(lambda c: c.execute("UPDATE UniquePhotos SET date_source = 'operator' WHERE photo_id = ?",
                                     (kept_pid,)))
    old = _data.rows("SELECT file_hash, relative_path FROM UniquePhotos WHERE photo_id = ?", (pid,))[0]
    engine.write(lambda c: c.execute(   # A still waits in Needs review, so a rescore may change its date
        "INSERT INTO UnreliableDates (file_hash, source_path, photo_id, date_score, date_level, review_status) "
        "VALUES (?, 'D:/Cards/A.jpg', ?, 95, 2, 'Pending')", (old["file_hash"], pid)))
    assert {c["candidate_id"] for c in merge.list_upgrade_candidates(ctx)["items"]} == {cid, kept_cid}

    job = merge.start_metadata_upgrades(ctx, [cid, kept_cid, 999_999, cid])
    assert runtime.jobs().wait(job) == "succeeded"
    res = jobs.get_job(ctx, job)["result"]
    assert res["changed"] == 1
    assert sorted((f["id"], f["code"]) for f in res["failed"]) == [(kept_cid, "CONFLICT"), (999_999, "NOT_FOUND")]

    new = _data.rows("SELECT * FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS "
                     "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash)", (pid,))[0]
    assert (new["file_hash"], new["revised_photo"], new["revision_reason"]) == \
        (hashlib.sha256(new_bytes).hexdigest(), old["file_hash"], "metadata_upgrade")
    rescore = res["rescore_job_id"]                                     # the better date takes effect
    assert runtime.jobs().wait(rescore) == "succeeded"
    assert jobs.get_job(ctx, rescore)["result"]["changed"] == 1
    assert (tmp_path / "archive" / old["relative_path"]).read_bytes() == new_bytes
    assert (tmp_path / "prior_revision" / old["relative_path"]).is_file()
    [h] = _data.rows("SELECT * FROM MetadataUpgradeHistory")
    assert (h["original_file_hash"], h["incoming_file_hash"], h["incoming_metadata_score"], h["session_id"]) == \
        (old["file_hash"], hashlib.sha256(new_bytes).hexdigest(), 99, s)
    assert [c["candidate_id"] for c in merge.list_upgrade_candidates(ctx)["items"]] == [kept_cid]
    assert [(c["copy_id"], c["kept"]) for c in merge.list_copies(ctx, pid)][0] == (cid, True)

    again = merge.start_metadata_upgrades(ctx, [cid])                  # used already: no longer a candidate
    assert runtime.jobs().wait(again) == "succeeded"
    assert [f["code"] for f in jobs.get_job(ctx, again)["result"]["failed"]] == ["NOT_FOUND"]
