"""Live Photos (CC-075): a still and its motion clip are one item, and the clip follows the still.

What: the SQL every list uses to leave a paired clip out (PAIRED_CLIPS, not_paired_clip), motion_of
(the clips of some stills), with_motion (photo IDs plus their stills' clips, for an action that must
change both), only_stills (an action's result counted in the photos the operator chose) and decorate
(grid cells: the LIVE badge's clip, a video's length, a clip whose photo was not found).
Why: a Live Photo is two files (Apple's still and a short .MOV with the same content identifier). The
library shows it as the still with a LIVE badge; the clip is never a video of its own in a grid, a
count, Duplicates or Needs a date, and deleting, restoring, albums, tags, title and owner change both.
Outcome: every module asks here, so they cannot drift apart. LivePhotos is written only by
core.images._live.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from typing import Any

PAIRED_CLIPS = "SELECT motion_id FROM LivePhotos WHERE photo_id IS NOT NULL"
"""The motion clips of Live Photos whose still is in the library: never listed on their own."""


def not_paired_clip(col: str) -> str:
    """An SQL condition: the photo in col is not the motion clip of a Live Photo."""
    return f"{col} NOT IN ({PAIRED_CLIPS})"


def _has_table(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'LivePhotos'").fetchone() is not None


def motion_of(conn: sqlite3.Connection, photo_ids: Iterable[Any]) -> dict[int, int]:
    """{still: its motion clip} for the stills among photo_ids that are Live Photos."""
    ids = [int(i) for i in dict.fromkeys(photo_ids) if isinstance(i, int) and not isinstance(i, bool)]
    if not ids or not _has_table(conn):
        return {}
    out: dict[int, int] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ", ".join("?" * len(chunk))
        for still, clip in conn.execute(f"SELECT photo_id, motion_id FROM LivePhotos WHERE photo_id IN ({marks})", chunk):
            out[int(still)] = int(clip)
    return out


def with_motion(conn: sqlite3.Connection, photo_ids: Any) -> tuple[Any, set[int]]:
    """photo_ids with the motion clips of its Live Photos added at the end (each once), and those clips.
    Anything that is not a list of IDs comes back as it is, for the caller's own input check."""
    if not isinstance(photo_ids, list) or not photo_ids:
        return photo_ids, set()
    chosen = set(i for i in photo_ids if isinstance(i, int) and not isinstance(i, bool))
    clips = [c for c in motion_of(conn, photo_ids).values() if c not in chosen]
    clips = list(dict.fromkeys(clips))
    return list(photo_ids) + clips, set(clips)


def only_stills(result: Any, clips: set[int], chosen: int) -> Any:
    """An action's result (BatchResult and the like) told in the photos the operator chose: failures of
    the clips that followed are left out (their still says it), and no count is more than were chosen."""
    if not clips or not isinstance(result, dict):
        return result
    out = dict(result)
    if isinstance(out.get("failed"), list):
        out["failed"] = [f for f in out["failed"] if not (isinstance(f, dict) and f.get("id") in clips)]
    for key in ("changed", "added", "moved", "restored"):
        if isinstance(out.get(key), int) and not isinstance(out.get(key), bool):
            out[key] = min(out[key], chosen)
    return out


def follow(conn: sqlite3.Connection, photo_ids: Any, run: Any) -> Any:
    """Run an action (run(ids) -> result) on photo_ids and, in the same call (one Undo step), on the
    motion clips of the Live Photos among them; the result counts only what was chosen."""
    ids, clips = with_motion(conn, photo_ids)
    result = run(ids)
    return only_stills(result, clips, len(photo_ids) if isinstance(photo_ids, list) else 0)


def decorate(conn: sqlite3.Connection, cells: list[Any]) -> list[Any]:
    """Grid cells (PhotoSummary) with live_motion_id (a still with motion: the LIVE badge), duration_seconds
    (a video's length, for "▶ 0:42") and motion_without_photo (a Live Photo's clip whose still was never
    found). Changed in place and returned."""
    if not cells:
        return cells
    ids = [c["photo_id"] for c in cells]
    stills: dict[int, int] = {}
    orphans: set[int] = set()
    lengths: dict[int, float | None] = {}
    have_table = _has_table(conn)
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ", ".join("?" * len(chunk))
        if have_table:
            for still, clip in conn.execute(f"SELECT photo_id, motion_id FROM LivePhotos WHERE photo_id IN ({marks})",
                                            chunk):
                stills[int(still)] = int(clip)
            orphans.update(int(r[0]) for r in conn.execute(
                f"SELECT motion_id FROM LivePhotos WHERE photo_id IS NULL AND motion_id IN ({marks})", chunk))
        for pid, length in conn.execute(f"SELECT photo_id, duration_seconds FROM PhotoFields WHERE photo_id IN ({marks}) "
                                        "AND media_kind = 'video'", chunk):
            lengths[int(pid)] = float(length) if length is not None else None
    for c in cells:
        pid = c["photo_id"]
        c["live_motion_id"] = stills.get(pid)
        if c.get("media_kind") == "video":
            c["duration_seconds"] = lengths.get(pid)
        if pid in orphans:
            c["motion_without_photo"] = True
    return cells
