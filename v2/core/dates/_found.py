"""Dates found beside photos imported with only their file date (CC-057), at engine start.

What: find() looks at photos waiting in Needs review whose date came only from the file system
('os') or that have none, and whose scoring has not seen the newer clues yet: a timestamp file name
(core.dates._evidence.timestamp_name_date) and a display copy beside the original, which
core.imports reads into their evidence (imports.run_read_siblings) while its folder is reachable.
The photos with a clue are scored again by the rescore job, which puts the new suggestion on their
Needs review row (at Quick review or worse while the photo is filed under another date).
Why: an Apple Photos export through Mylio strips the EXIF of recent phone photos; imports before
3.0.x dated them by the export day. Their file names and Mylio's copies still say when they were taken.
Outcome: logged "Found dates for N photos from their file names and Mylio copies"; the archive date is
never changed here: the operator accepts the suggestion in Needs review. A date the operator gave or
decided, and a camera date, are never touched (only Pending photos dated by 'os' or by nothing are
looked at, and the rescore skips decided photos). Safe to run again: a photo whose scoring already
holds such a clue is not looked at again, a copy is read once, and photos with no clue only cost a look
at their folder.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

import core.imports.service as imports
from core.contracts.context import RequestContext
from core.dates import _evidence as ev
from core.dates._run import submit_rescore
from core.shared import runtime

_log = logging.getLogger(__name__)
_CHUNK = 10_000

_CANDIDATES = """
SELECT ud.photo_id FROM UnreliableDates ud
JOIN UniquePhotos u ON u.photo_id = ud.photo_id AND NOT EXISTS
     (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash)
WHERE ud.review_status = 'Pending'
  AND ud.id = (SELECT MAX(x.id) FROM UnreliableDates x WHERE x.photo_id = ud.photo_id)
  AND (u.date_source = 'os' OR u.date_source IS NULL)
  AND NOT EXISTS (SELECT 1 FROM UniquePhotos o WHERE o.photo_id = ud.photo_id
                  AND (o.date_source = 'operator' OR o.date_score = 100))
  AND NOT EXISTS (SELECT 1 FROM DateEvidence d WHERE d.photo_id = ud.photo_id AND (
       (d.family = 'filename' AND d.source_label LIKE 'Date in the file name (% time, UTC)')
       OR (d.family = 'sidecar' AND d.source_label LIKE 'Date from a copy beside the original%')))
  AND NOT EXISTS (SELECT 1 FROM DeletedFiles v WHERE v.photo_id = ud.photo_id AND COALESCE(v.is_restored, 0) = 0)
ORDER BY ud.photo_id
"""


def _named(db: Any, ids: list[int], today: date) -> set[int]:
    """Photos with a copy whose file name is a timestamp."""
    out: set[int] = set()
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for r in db.query(f"SELECT photo_id, original_filename FROM ImportStaging WHERE photo_id IN "
                          f"({','.join('?' * len(chunk))}) AND step != 'failed'", chunk):
            if r["original_filename"] and ev.timestamp_name_date(r["original_filename"].rsplit(".", 1)[0], today):
                out.add(r["photo_id"])
    return out


def find(ctx: RequestContext, today: date | None = None) -> dict[str, Any]:
    """Look for the clues; start a rescore of the photos that have one. Returns {looked_at, from_names,
    from_copies, found, rescore_job_id}."""
    db = runtime.db()
    ids = sorted({r[0] for r in db.query(_CANDIDATES)})
    named = _named(db, ids, today or date.today())
    copies: set[int] = set()
    for i in range(0, len(ids), _CHUNK):
        copies |= set(imports.run_read_siblings(ctx, ids[i:i + _CHUNK]))
    found = sorted(named | copies)
    job = None
    if found:
        job = submit_rescore(ctx, None, found)
        _log.info("Found dates for %d photos from their file names and Mylio copies (%d by the name, %d by a copy "
                  "beside the original); they wait in Needs review with that date (rescore job %s)",
                  len(found), len(named), len(copies), job)
    return {"looked_at": len(ids), "from_names": len(named), "from_copies": len(copies), "found": len(found),
            "rescore_job_id": job}


def find_at_start() -> None:
    """find() at engine start; a failure is logged, never stops the engine."""
    if runtime.uses_standin("dates"):
        return
    try:
        find(RequestContext.new("job"))
    except Exception:  # noqa: BLE001 - start-up goes on; the next start tries again
        _log.exception("looking for dates beside photos dated by their file date failed")
