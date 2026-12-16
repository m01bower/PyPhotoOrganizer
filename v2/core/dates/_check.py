"""Check the archive: read every archive file and compare it with its fingerprint (Utilities window).

What: the check_archive job walks the current file of every photo in the archive (the
newest UniquePhotos row, not in the delete vault), reads it whole and compares its SHA-256
with file_hash. It writes nothing.
Why: disk errors and other programs can change or remove archive files unseen (CC-004
item 25); the operator learns of it from the job's result.
Outcome: a resumable job (a checkpoint after every CHECKPOINT_EVERY photos, by photo ID)
whose result is a BatchResult with changed 0 and a failure per photo whose file is missing
(NOT_FOUND), differs (CONFLICT) or sits on a disk this machine has no location for
(PRECONDITION_FAILED), plus the totals checked, missing, changed_files and unreachable.
"""
from __future__ import annotations

import hashlib
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.contracts.shapes import JobId
from core.shared import runtime, storage
from core.shared.jobs import ACTIVE_STATES, JobHandle, JobRunner

JOB_TYPE = "check_archive"
CHECKPOINT_EVERY = 100
_CURRENT = ("SELECT u.photo_id, u.file_hash, u.root_id, u.relative_path FROM UniquePhotos u WHERE u.photo_id > ? "
            "AND u.root_id IS NOT NULL AND u.relative_path IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash) "
            "AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = u.photo_id AND d.is_restored = 0) "
            "ORDER BY u.photo_id LIMIT ?")
_TOTALS = ("checked", "missing", "changed_files", "unreachable")


def register(runner: JobRunner) -> None:
    runner.register(JOB_TYPE, run, resumable=True)


def start(ctx: RequestContext) -> JobId:
    marks = ",".join("?" * len(ACTIVE_STATES))
    if runtime.db().query_one(f"SELECT 1 FROM Jobs WHERE type = ? AND state IN ({marks})", (JOB_TYPE, *ACTIVE_STATES)):
        raise ServiceError(ErrorCode.CONFLICT, "a check of the archive is already running")
    return runtime.jobs().submit(ctx, JOB_TYPE, {})


def _sha256(path: Any) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def run(job: JobHandle) -> dict[str, Any]:
    db = runtime.db()
    done: dict[str, Any] = job.checkpoint or {"after": 0, "failed": [], **{k: 0 for k in _TOTALS}}
    total = db.query_one("SELECT COUNT(DISTINCT photo_id) FROM UniquePhotos WHERE root_id IS NOT NULL")[0]
    places: dict[int, Any] = {}
    while True:
        rows = db.query(_CURRENT, (done["after"], CHECKPOINT_EVERY))
        if not rows:
            break
        for r in rows:
            pid = r["photo_id"]
            if r["root_id"] not in places:
                try:
                    places[r["root_id"]] = storage.root_location(db, r["root_id"])
                except ServiceError as exc:
                    places[r["root_id"]] = exc
            where = places[r["root_id"]]
            done["checked"] += 1
            if isinstance(where, ServiceError):
                done["unreachable"] += 1
                done["failed"].append({"id": pid, "code": str(ErrorCode.PRECONDITION_FAILED), "reason": where.message})
                continue
            path = where / r["relative_path"]
            try:
                same = _sha256(path) == r["file_hash"]
            except FileNotFoundError:
                done["missing"] += 1
                done["failed"].append({"id": pid, "code": str(ErrorCode.NOT_FOUND),
                                       "reason": f"{r['relative_path']} is missing"})
                continue
            except OSError as exc:
                done["unreachable"] += 1
                done["failed"].append({"id": pid, "code": str(ErrorCode.PRECONDITION_FAILED),
                                       "reason": f"{r['relative_path']} could not be read: {exc}"})
                continue
            if not same:
                done["changed_files"] += 1
                done["failed"].append({"id": pid, "code": str(ErrorCode.CONFLICT),
                                       "reason": f"{r['relative_path']} is not the file that was filed"})
        done["after"] = rows[-1]["photo_id"]
        job.save_checkpoint(done)
        job.progress(done["checked"], total, "Checking the archive")
        if job.should_stop():
            return done
    return {"changed": 0, "failed": done["failed"], **{k: done[k] for k in _TOTALS}}
