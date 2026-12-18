"""A one-time correction of HEIC photos whose stored orientation was read from their EXIF flag.

What: correct() finds HEIC, HEIF and AVIF photos whose orientation as imported is not their container's
turn (ExifTool's QuickTime:Rotation, read at import into MetadataEvidence), and sets their orientation to
the container's turn with the operator's own turns since import put back on top. Each correction is
audited (field 'orientation', request ID "heic-orientation:<container flag>:<id>", see _store.CORRECTED)
and logged; their thumbnails are drawn again in a low-priority job.
Why: imports before 3.0.x stored a HEIC's EXIF flag, which the HEIF standard makes informative only. A file
keeping its turn only in the irot box (EXIF flag 1) was stored as 1, and is now drawn by its container's
turn, so it showed sideways. The operator's turns are kept: they are the turns between the flag as
imported and the flag now (ChangeLog), and the old drawing showed the container's turn plus those turns,
so the photo looks as it did before (crops and red eyes stay on the same part).
Outcome: run at engine start (jobs.register). A corrected photo is never corrected again (its
correction is in its ChangeLog); a photo whose stored flag already is its container's needs nothing.
Skipped, and said in the log: photos with no import reading (nothing to compare with), photos whose
pixels were rewritten since import (Apply rotations, a check-in: any revision other than tag_write), and
photos whose stored flag is not a turn of the flag as imported (a mirror).
"""
from __future__ import annotations

import logging
import sqlite3
import uuid
from dataclasses import replace
from typing import Any

from core.contracts.context import RequestContext
from core.edits import _store
from core.shared import audit_route, heif, runtime

_log = logging.getLogger(__name__)
_CHUNK = 10_000                      # photos per Rebuild thumbnails job (its limit)


def _candidates(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """HEIC photos not corrected yet, with their stored flag and their container's turn as read at import
    (rotation NULL: no Rotation tag, so no irot box; has_reading 0: no import reading at all)."""
    like = " OR ".join("lower(s.source_path) LIKE ?" for _ in heif.HEIF_SUFFIXES)
    return conn.execute(
        "SELECT f.photo_id, f.orientation, "
        " (SELECT e.value FROM MetadataEvidence e WHERE e.staging_id = s.id AND e.tag_group = 'QuickTime' "
        "  AND e.tag_name = 'Rotation' AND e.value IS NOT NULL ORDER BY e.origin != 'file', e.id LIMIT 1) AS rotation, "
        " EXISTS (SELECT 1 FROM MetadataEvidence e WHERE e.staging_id = s.id) AS has_reading, "
        " EXISTS (SELECT 1 FROM UniquePhotos u WHERE u.photo_id = f.photo_id AND u.revision_reason IS NOT NULL "
        "  AND u.revision_reason != 'tag_write') AS rewritten "
        "FROM PhotoFields f JOIN ImportStaging s ON s.id = (SELECT MIN(k.id) FROM ImportStaging k "
        "  WHERE k.photo_id = f.photo_id AND k.is_kept = 1) "
        f"WHERE f.media_kind = 'photo' AND f.orientation IS NOT NULL AND ({like}) "
        "AND NOT EXISTS (SELECT 1 FROM ChangeLog c WHERE c.target_type = 'photo' "
        "  AND c.target_id = CAST(f.photo_id AS TEXT) AND c.field = 'orientation' AND c.request_id LIKE ?) "
        "ORDER BY f.photo_id",
        (*(f"%{s}" for s in heif.HEIF_SUFFIXES), _store.CORRECTED + "%")).fetchall()


def correct(ctx: RequestContext) -> dict[str, Any]:
    """Correct every HEIC photo that needs it (one transaction). Returns {corrected: [photo IDs], skipped:
    {reason: count}}."""
    corrected: list[int] = []
    skipped: dict[str, int] = {}

    def write(conn: sqlite3.Connection) -> None:
        corrected.clear()
        skipped.clear()
        for r in _candidates(conn):
            pid, now = r["photo_id"], int(r["orientation"])
            box = heif.rotation_flag(r["rotation"] or 0)
            imported = _store.imported_orientation(conn, pid, now)
            if imported == box:
                continue
            why = ("no import reading" if not r["has_reading"] else "pixels rewritten since import"
                   if r["rewritten"] else None)
            turns = _store.turns_between(imported, now)
            if why is None and _store.turn(imported, turns) != now:
                why = "mirrored since import"
            if why is not None:
                skipped[why] = skipped.get(why, 0) + 1
                continue
            target = _store.turn(box, turns)
            step = replace(ctx, request_id=f"{_store.CORRECTED}{box}:{uuid.uuid4().hex[:12]}")
            conn.execute("UPDATE PhotoFields SET orientation = ? WHERE photo_id = ?", (target, pid))
            audit_route.record_change(step, conn, "photo", pid, "orientation", now, target)
            corrected.append(pid)
            _log.info("HEIC photo %d: orientation %d -> %d (imported as %d by its EXIF flag; its container "
                      "says %d; %d quarter turns of your own kept)", pid, now, target, imported, box, turns)

    runtime.db().write(write)
    if skipped:
        _log.info("HEIC orientation check: left as they are: %s", skipped)
    if corrected:
        import core.images.service as images
        for start in range(0, len(corrected), _CHUNK):
            images.start_rebuild_thumbnails(ctx, corrected[start:start + _CHUNK])
    return {"corrected": corrected, "skipped": skipped}


def correct_at_start() -> None:
    """correct() at engine start; a failure is logged, never stops the engine."""
    if runtime.uses_standin("edits"):
        return
    try:
        correct(RequestContext.new("job"))
    except Exception:  # noqa: BLE001 - start-up goes on; the next start tries again
        _log.exception("the HEIC orientation check failed")
