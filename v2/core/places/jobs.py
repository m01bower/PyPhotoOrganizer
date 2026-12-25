"""L3's job handlers, registered by the engine at start (CC-002): working out location
suggestions (resumable from its checkpoint) and downloading a map area. Also the start-up
catch-up that places the camera GPS of photos already in the archive."""
from __future__ import annotations

import logging

from core.contracts.context import RequestContext
from core.shared.jobs import JobRunner

_log = logging.getLogger(__name__)


def register(runner: JobRunner) -> None:
    from core.places import _areas, _suggest, _world
    runner.register(_suggest.JOB_TYPE, _suggest.run, resumable=True)
    runner.register(_areas.JOB_TYPE, _areas.download)
    runner.register(_world.JOB_TYPE, _world.download, resumable=True)
    try:
        from core.places import _positions
        back = _positions.turn_back_unapproved()
        if back:
            _log.warning("%d photos had a place the app worked out with nobody's OK; each is a suggestion again "
                         "in Location review (nothing was deleted, no file was changed)", len(back))
    except Exception:  # noqa: BLE001 - start-up goes on; the next start tries again
        _log.exception("turning places nobody approved back into suggestions failed")


def catch_up_camera_positions() -> int | None:
    """At engine start: when live photos have camera GPS read at import but no position yet, start
    the location suggestions job over the whole archive once, which places them first (method
    camera, exact) and then offers suggestions for the rest. Spec 3: photos archived before the
    change "need the step 2 read run once over the archive (read-only, resumable ...) to fill
    PhotoGPS"; the GPS was read at import, so only this step is needed. Returns the job ID, or None
    when nothing waits, map_places is off, or the job is already queued or running."""
    from core.places import _common, _suggest
    from core.shared import features, runtime
    db = runtime.db()
    if "map_places" not in features.enabled_features(db):
        return None
    if db.query_one("SELECT 1 FROM Jobs WHERE type = ? AND state IN ('queued', 'running', 'interrupted', "
                    "'cancelling', 'paused')", (_suggest.JOB_TYPE,)) is not None:
        return None
    who = _common.EVIDENCE_PHOTO
    waiting = db.query_one(
        f"SELECT 1 FROM MetadataEvidence e LEFT JOIN ImportStaging s ON s.id = e.staging_id "
        "WHERE e.tag_name = 'GPSLatitude' AND e.tag_group IN ('Composite', 'XMP-exif') "
        f"AND {_common.OWN_GPS} "
        f"AND {who} IS NOT NULL AND CAST(e.value AS REAL) != 0 AND {_common.LIVE.format(col=who)} "
        f"AND NOT EXISTS (SELECT 1 FROM PhotoGPS g WHERE g.photo_id = {who} "
        "AND (g.status = 'approved' OR g.method = 'camera')) LIMIT 1")
    if waiting is None:
        return None
    return _suggest.start(RequestContext.new("job"), None)
