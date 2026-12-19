"""Files are safe: read every vault file and compare it with its fingerprint (part 1 of Check my library).

What: walks the current file of every photo in the archive (the newest UniquePhotos row, not in
the delete vault), reads it whole and compares its SHA-256 with file_hash. It writes nothing.
A disk that is not connected, or that this computer has no location for, is said once (a
finding of the whole check, CC-079), never as every one of its files missing.
Why: disk errors and other programs can change or remove archive files unseen (CC-004 item 25).
Outcome: files_part runs inside the check_archive job (core.dates._library), a checkpoint after
every CHECKPOINT_EVERY photos (by photo ID); its totals checked, missing, changed_files and
unreachable, and a failure per photo whose file is missing (NOT_FOUND) or differs (CONFLICT).
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode
from core.contracts.shapes import JobId
from core.shared import runtime
from core.shared.jobs import JobHandle

JOB_TYPE = "check_archive"
CHECKPOINT_EVERY = 100
CURRENT = ("SELECT u.photo_id, u.file_hash, u.root_id, u.relative_path FROM UniquePhotos u WHERE u.photo_id > ? "
           "AND u.root_id IS NOT NULL AND u.relative_path IS NOT NULL "
           "AND NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash) "
           "AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = u.photo_id AND d.is_restored = 0) "
           "ORDER BY u.photo_id LIMIT ?")
TOTALS = ("checked", "missing", "changed_files", "unreachable")


def register(runner: Any) -> None:
    from core.dates import _library
    runner.register(JOB_TYPE, _library.run, resumable=True)


def start(ctx: RequestContext, checks: Any = None) -> JobId:
    from core.dates import _library
    return _library.start(ctx, checks)


def run(job: JobHandle) -> dict[str, Any]:
    from core.dates import _library
    return _library.run(job)


def _sha256(path: Any) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def new_state() -> dict[str, Any]:
    return {"after": 0, "failed": [], "examples": {"missing": [], "changed_files": []}, **{k: 0 for k in TOTALS}}


def files_part(job: JobHandle, done: dict[str, Any], disks: dict[int, Any], save: Callable[[], None]) -> bool:
    """Check every current file, calling save after each batch; False when asked to stop."""
    db = runtime.db()
    total = db.query_one("SELECT COUNT(DISTINCT photo_id) FROM UniquePhotos WHERE root_id IS NOT NULL")[0]
    while True:
        rows = db.query(CURRENT, (done["after"], CHECKPOINT_EVERY))
        if not rows:
            return True
        for r in rows:
            pid = r["photo_id"]
            done["checked"] += 1
            disk = disks.get(r["root_id"])
            if disk is None or disk["state"] != "ok":
                done["unreachable"] += 1                  # said once per disk, not per file
                continue
            path = disk["path"] / r["relative_path"]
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
                                       "reason": f"{r['relative_path']} could not be read: {exc.strerror or exc}"})
                continue
            if not same:
                done["changed_files"] += 1
                done["failed"].append({"id": pid, "code": str(ErrorCode.CONFLICT),
                                       "reason": f"{r['relative_path']} is not the file that was filed"})
        done["after"] = rows[-1]["photo_id"]
        save()
        job.progress(done["checked"], total, "Checking that your files are safe")
        if job.should_stop():
            return False
