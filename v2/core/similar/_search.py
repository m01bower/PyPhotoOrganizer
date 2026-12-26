"""find_similar: a NumPy scan over the library's perceptual hashes (Spec 3, Similar photos; SD-11).

Whole library: every live archived photo within the threshold, whatever its date (a WhatsApp
copy, a print scan, a copy with a wrong date). Time window: only shots taken within the
window of the photo, plus the photos it already shares a similar stack with (a stack links
shots through each other, so a long burst reaches past one window). 8 bytes a photo, so
500,000 photos are a 4 MB scan of a few milliseconds; there is no index to keep in step.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta

import numpy as np

from core.contracts.errors import invalid, not_found
from core.contracts.shapes import Page, PhotoId
from core.shared import runtime
from core.similar._common import CURRENT, Shot, date_only_bits, day_of, facts, library_shots, page, settings_row, summary, when
from core.similar._hashing import as_array, distances

SCOPES = ("time_window", "whole_library")


def find(photo_id: PhotoId, scope: str, cursor: str | None, page_size: int | None,
         keep: Callable[[list[int]], set[int]] | None = None) -> Page:  # type: ignore[type-arg]
    if scope not in SCOPES:
        raise invalid("scope", "must be time_window or whole_library")
    conn = runtime.db().connection()
    if conn.execute("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (photo_id,)).fetchone() is None:
        raise not_found("photo", photo_id)
    _, window_s, threshold = settings_row()
    me = conn.execute(f"SELECT perceptual_hash, create_datetime FROM UniquePhotos u WHERE u.photo_id = ? "
                      f"AND {CURRENT} ORDER BY u.rowid DESC LIMIT 1", (photo_id,)).fetchone()
    found: list[tuple[int, int]] = []
    by_id: dict[int, Shot] = {}
    taken, my_day = (when(me[1]), day_of(me[1])) if me is not None else (None, None)
    stacked = {r[0] for r in conn.execute(
        "SELECT m2.photo_id FROM SimilarGroupMembers m JOIN SimilarGroups g ON g.id = m.group_id "
        "AND g.kind = 'similar' JOIN SimilarGroupMembers m2 ON m2.group_id = g.id WHERE m.photo_id = ?",
        (photo_id,))}
    if me is not None and me[0] is not None:
        shots = [s for s in library_shots(conn) if s.photo_id != photo_id]
        by_id = {s.photo_id: s for s in shots}
        if shots:
            d = distances(me[0], as_array([s.phash for s in shots]))
            strict = date_only_bits(threshold)
            window = timedelta(seconds=window_s)
            for i, s in enumerate(shots):
                bits_ = int(d[i])
                if bits_ > threshold:
                    continue
                if scope == "time_window" and s.photo_id not in stacked:
                    timed = taken is not None and s.taken is not None and abs(s.taken - taken) <= window
                    same_day = (my_day is not None and s.day == my_day and (taken is None or s.taken is None)
                                and bits_ <= strict)
                    if not (timed or same_day):
                        continue
                found.append((bits_, s.photo_id))
            found.sort()
            if keep is not None and found:          # the filter bar (CC-102)
                matched = keep([pid for _, pid in found])
                found = [f for f in found if f[1] in matched]
    items = [{"closeness_bits": bits_, "photo_id": pid} for bits_, pid in found]
    got = page(items, lambda it: [it["closeness_bits"], it["photo_id"]], cursor, page_size)
    why = _Why(conn, photo_id, taken, my_day, window_s, threshold)
    got["items"] = [{"photo": summary(conn, it["photo_id"]), "closeness_bits": it["closeness_bits"],
                     "facts": facts(conn, it["photo_id"]),
                     "why_not_stacked": why(by_id.get(it["photo_id"]), it["photo_id"], it["closeness_bits"])}
                    for it in got["items"]]
    return got


def _span(seconds: float) -> str:
    """3 seconds, 3 minutes, 2 hours, 4 days: rounded, in plain words."""
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            n = round(seconds / size)
            return f"{n} {unit}{'' if n == 1 else 's'}"
    n = round(seconds)
    return f"{n} second{'' if n == 1 else 's'}"


def _window_words(seconds: int) -> str:
    """The Shots taken within setting as an adjective: "10-second", "2-minute"."""
    return f"{seconds // 60}-minute" if seconds >= 60 and seconds % 60 == 0 else f"{seconds}-second"


class _Why:
    """Why a look-alike is not stacked with the photo searched from, in plain words (CC-100)."""

    def __init__(self, conn: sqlite3.Connection, me: int, taken: datetime | None, day: str | None,
                 window_s: int, threshold: int):
        self.conn, self.me, self.taken, self.day = conn, me, taken, day
        self.window_s, self.threshold = int(window_s), int(threshold)
        groups = conn.execute("SELECT m.group_id, g.status, m2.photo_id FROM SimilarGroupMembers m "
                              "JOIN SimilarGroups g ON g.id = m.group_id AND g.kind = 'similar' "
                              "JOIN SimilarGroupMembers m2 ON m2.group_id = g.id WHERE m.photo_id = ?",
                              (me,)).fetchall()
        self.together_open = {r[2] for r in groups if r[1] == "open"}
        self.together_decided = {r[2] for r in groups if r[1] != "open"}
        self.not_alike = {r[0] if r[0] != me else r[1] for r in conn.execute(
            "SELECT photo_id, other_photo_id FROM SimilarCorrections WHERE action IN ('take_out', 'separate') "
            "AND (photo_id = ? OR other_photo_id = ?)", (me, me))}

    def __call__(self, shot: Shot | None, pid: int, closeness: int) -> str | None:
        if pid in self.together_open:
            return None
        if pid in self.not_alike:
            return "You said these are not alike."
        if pid in self.together_decided:
            return "You already looked at these together in a stack."
        other = self.conn.execute("SELECT 1 FROM SimilarGroupMembers m JOIN SimilarGroups g ON g.id = m.group_id "
                                  "WHERE g.kind = 'similar' AND g.status = 'open' AND m.photo_id = ?",
                                  (pid,)).fetchone()
        if other is not None:
            return "It is already in another stack."
        taken = shot.taken if shot is not None else None
        day = shot.day if shot is not None else None
        if self.taken is None or taken is None:
            if self.day is None or day is None:
                return "One of them has no date."
            if self.day != day:
                return "No time of day, and taken on another day."
            if closeness > date_only_bits(self.threshold):
                return "No time of day, so only near copies of the same day are stacked."
            return "No time of day. Find similar photos (in Utilities) will stack these."
        apart = abs((taken - self.taken).total_seconds())
        if apart > self.window_s:
            return f"Taken {_span(apart)} apart, over your {_window_words(self.window_s)} setting."
        if closeness > self.threshold:
            return "Less alike than your How alike setting."
        return "Not compared yet. Find similar photos (in Utilities) will stack these."
