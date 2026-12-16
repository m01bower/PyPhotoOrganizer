"""find_similar: a NumPy scan over the library's perceptual hashes (Spec 3, Similar photos; SD-11).

Whole library: every live archived photo within the threshold, whatever its date (a WhatsApp
copy, a print scan, a copy with a wrong date). Time window: only shots taken within the
window of the photo, plus the photos it already shares a similar stack with (a stack links
shots through each other, so a long burst reaches past one window). 8 bytes a photo, so
500,000 photos are a 4 MB scan of a few milliseconds; there is no index to keep in step.
"""
from __future__ import annotations

from datetime import timedelta

import numpy as np

from core.contracts.errors import invalid, not_found
from core.contracts.shapes import Page, PhotoId
from core.shared import runtime
from core.similar._common import CURRENT, library_shots, page, settings_row, summary, when
from core.similar._hashing import as_array, distances

SCOPES = ("time_window", "whole_library")


def find(photo_id: PhotoId, scope: str, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    if scope not in SCOPES:
        raise invalid("scope", "must be time_window or whole_library")
    conn = runtime.db().connection()
    if conn.execute("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (photo_id,)).fetchone() is None:
        raise not_found("photo", photo_id)
    _, window_s, threshold = settings_row()
    me = conn.execute(f"SELECT perceptual_hash, create_datetime FROM UniquePhotos u WHERE u.photo_id = ? "
                      f"AND {CURRENT} ORDER BY u.rowid DESC LIMIT 1", (photo_id,)).fetchone()
    found: list[tuple[int, int]] = []
    if me is not None and me[0] is not None:
        shots = [s for s in library_shots(conn) if s.photo_id != photo_id]
        if scope == "time_window":
            stacked = {r[0] for r in conn.execute(
                "SELECT m2.photo_id FROM SimilarGroupMembers m JOIN SimilarGroups g ON g.id = m.group_id "
                "AND g.kind = 'similar' JOIN SimilarGroupMembers m2 ON m2.group_id = g.id WHERE m.photo_id = ?",
                (photo_id,))}
            taken, window = when(me[1]), timedelta(seconds=window_s)
            shots = [s for s in shots if s.photo_id in stacked
                     or (taken is not None and s.taken is not None and abs(s.taken - taken) <= window)]
        if shots:
            d = distances(me[0], as_array([s.phash for s in shots]))
            close = np.nonzero(d <= threshold)[0]
            found = sorted((int(d[i]), shots[i].photo_id) for i in close.tolist())
    items = [{"closeness_bits": bits, "photo_id": pid} for bits, pid in found]
    got = page(items, lambda it: [it["closeness_bits"], it["photo_id"]], cursor, page_size)
    got["items"] = [{"photo": summary(conn, it["photo_id"]), "closeness_bits": it["closeness_bits"]}
                    for it in got["items"]]
    return got
