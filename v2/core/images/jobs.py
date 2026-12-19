"""C7 at engine start: the Rebuild thumbnails handler, Live Photos paired (CC-075), and HEIC photos drawn by an
older rule drawn again.

What: register() registers the rebuild_thumbnails handler (so an interrupted rebuild resumes, CC-002) and,
when this machine's cache holds images of HEIC photos drawn with another edit state than they have now
(drawn by the EXIF flag before HEIC photos were drawn by their container's turn, or before
core.edits corrected their orientation), starts one low-priority Rebuild thumbnails job for them.
Why: a HEIC turned before the fix kept thumbnails drawn the old way, and a cached image is never
looked at again while its state matches; the state of a HEIC now names the drawing rule.
Outcome: the job raises their thumbnail versions, so every screen fetches the new images. Once they are
drawn again their state matches and nothing is started at the next start.
"""
from __future__ import annotations

import logging
from typing import Any

from core.contracts.context import RequestContext

_log = logging.getLogger(__name__)


def register(runner: Any) -> None:
    from core.images import _images
    from core.shared import runtime
    runner.register(_images.JOB_TYPE, _images._rebuild, resumable=True)
    if runtime.uses_standin("images"):
        return
    from core.images import _live, _playback
    _playback.check_soon()               # what the computer's ffmpeg can do, learnt in the background (CC-075)
    _live.pair_at_start()                # Live Photos of a library imported before they were paired (CC-075)
    try:
        db = runtime.db()
        if db.query_one("SELECT 1 FROM Jobs WHERE type = ? AND state IN ('queued', 'running', 'paused', 'cancelling', "
                        "'interrupted')", (_images.JOB_TYPE,)) is not None:
            return                       # a rebuild is under way (or resumes); the next start looks again
        stale = _images.stale_heif_photos(db)
        if stale:
            for start in range(0, len(stale), _images.MAX_IDS):
                _images.start_rebuild_thumbnails(RequestContext.new("job"), stale[start:start + _images.MAX_IDS])
            _log.info("drawing the thumbnails of %d HEIC photos again (drawn by their container's turn now)",
                      len(stale))
    except Exception:  # noqa: BLE001 - start-up goes on; the images are drawn again when next shown
        _log.exception("could not start drawing HEIC thumbnails again")
