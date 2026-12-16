"""Metadata upgrades: an archived photo takes the better copy found at import (Upgrade Review).

What: the metadata_upgrade job. Each candidate (a copy set aside at import whose own date scores
higher than the archived photo's) becomes the photo's file through the archive writer
(archive.run_add_revision, reason metadata_upgrade, CC-007), as keeping another copy does; the old
file goes to the Prior Revision Archive and the photo ID stays. The change is recorded in
MetadataUpgradeHistory.
Why: today's upgrade path (Spec 3, Step 7); only the archive writer moves archive files.
Outcome: a BatchResult (plus rescore_job_id: the upgraded photos are scored again, so the better
date takes effect); an unknown or already used candidate is NOT_FOUND, a photo whose date the
operator decided is CONFLICT and never replaced.
"""
from __future__ import annotations

from typing import Any

from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.contracts.shapes import Failure
from core.db.connection import utc_now
import core.dates.service as dates
from core.merge import _copies, _details
from core.shared import runtime

JOB_TYPE = "metadata_upgrade"


def register() -> None:
    runtime.jobs().register(JOB_TYPE, handler)


def _candidate(conn: Any, candidate_id: int) -> Any:
    row = conn.execute(
        "SELECT s.* FROM ImportStaging s JOIN UniquePhotos u ON u.photo_id = s.photo_id AND NOT EXISTS "
        "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
        "WHERE s.id = ? AND s.status = 'NotKept' AND s.own_date_score > COALESCE(u.date_score, -1) "
        "AND s.file_hash IS NOT NULL AND NOT EXISTS "
        "(SELECT 1 FROM MetadataUpgradeHistory h WHERE h.incoming_file_hash = s.file_hash)",
        (candidate_id,)).fetchone()
    if row is None:
        raise not_found("candidate", candidate_id)
    return row


def _protected(conn: Any, photo_id: int) -> bool:
    """The operator decided this photo's date: never replace its file."""
    return conn.execute(
        "SELECT 1 FROM UniquePhotos WHERE photo_id = ? AND (date_source = 'operator' "
        "OR revision_reason = 'date_correction') UNION ALL SELECT 1 FROM UnreliableDates "
        "WHERE photo_id = ? AND review_status = 'Corrected' LIMIT 1",
        (photo_id, photo_id)).fetchone() is not None


def upgrade_one(ctx: Any, candidate_id: int) -> int:
    """Upgrade one candidate; returns the photo ID."""
    db = runtime.db()
    conn = db.connection()
    cand = _candidate(conn, candidate_id)
    pid = cand["photo_id"]
    if _protected(conn, pid):
        raise ServiceError(ErrorCode.CONFLICT, "you decided this photo's date, so its file is kept",
                           {"photo_id": pid})
    old = _details.current_revision(conn, pid)
    old_kept = _details.kept_copy(conn, pid)
    incoming = conn.execute("SELECT date_value FROM DateEvidence WHERE staging_id = ? AND role = 'candidate' "
                            "ORDER BY points DESC LIMIT 1", (candidate_id,)).fetchone()
    _copies._replace_archived_file(ctx, pid, old_kept, candidate_id, "metadata_upgrade")
    prior = db.query_one("SELECT relative_path FROM UniquePhotos WHERE file_hash = ?", (old["file_hash"],))
    taken = db.query_one("SELECT taken_local FROM PhotoFields WHERE photo_id = ?", (pid,))
    old_date = taken["taken_local"] if taken else None
    new_date = incoming["date_value"] if incoming else None
    db.write(lambda c: c.execute(
        "INSERT INTO MetadataUpgradeHistory (upgrade_timestamp, session_id, original_file_hash, incoming_file_hash, "
        "original_date_source, original_metadata_score, incoming_date_source, incoming_metadata_score, original_date, "
        "incoming_date, archive_path, prior_revision_path, date_changed) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (utc_now(), cand["session_id"], old["file_hash"], cand["file_hash"], old["date_source"], old["date_score"],
         None, cand["own_date_score"], old_date, new_date, old["relative_path"], prior["relative_path"],
         int(bool(new_date) and new_date != old_date))))
    return int(pid)


def handler(handle: Any) -> dict[str, Any]:
    ids = handle.params["candidate_ids"]
    upgraded: list[int] = []
    failed = []
    for n, cid in enumerate(ids):
        if handle.should_stop():
            break
        try:
            upgraded.append(upgrade_one(handle.ctx, cid))
        except ServiceError as exc:
            failed.append(Failure(id=cid, code=str(exc.code), reason=exc.message))
        handle.progress(n + 1, len(ids))
    rescore = None
    if upgraded:   # the better copy's date takes effect: score the photos again (a rescore job, C3)
        rescore = dates.start_rescore(handle.ctx, photo_ids=list(dict.fromkeys(upgraded)))
    return {"changed": len(upgraded), "failed": failed, "rescore_job_id": rescore}
