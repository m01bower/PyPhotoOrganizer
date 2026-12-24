"""The owner's corrections to similar and same-picture groups, written down for 4.0 learning (CC-093).

What: made_with(), the similar settings to store on a group as it is made; record(), one
SimilarCorrections row with the numbers that made two photos look alike: seconds apart, pHash distance,
metres apart (both with an approved position), cameras and kinds, plus the settings then and now.
Why: 4.0 learns what "alike" means for this owner; the numbers are only sure at the moment of the
correction (a later edit changes the hash, a move changes the place).
Outcome: rows only; nothing in 3.0 reads them. Written in the caller's transaction.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime
from typing import Any

from core.db.connection import utc_now

ACTIONS = ("take_out", "add", "keep_all", "pick_change", "separate", "linked_edit")


def settings(conn: sqlite3.Connection) -> dict[str, int]:
    row = conn.execute("SELECT similar_time_window, similar_threshold FROM DatabaseMetadata WHERE id = 1").fetchone()
    return {"time_window_seconds": int(row[0]), "threshold_bits": int(row[1])} if row else {}


def made_with(conn: sqlite3.Connection) -> str:
    return json.dumps(settings(conn), sort_keys=True)


def _facts(conn: sqlite3.Connection, pid: int) -> dict[str, Any]:
    f = conn.execute("SELECT taken_local, media_kind, camera_make, camera_model FROM PhotoFields WHERE photo_id = ?",
                     (pid,)).fetchone()
    h = conn.execute("SELECT u.perceptual_hash FROM UniquePhotos u WHERE u.photo_id = ? AND u.perceptual_hash IS NOT "
                     "NULL AND NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash) "
                     "ORDER BY u.rowid DESC LIMIT 1", (pid,)).fetchone()
    g = conn.execute("SELECT latitude, longitude FROM PhotoGPS WHERE photo_id = ? AND status = 'approved' "
                     "AND latitude IS NOT NULL", (pid,)).fetchone()
    camera = " ".join(v for v in ((f["camera_make"] or "").strip(), (f["camera_model"] or "").strip()) if v) if f else ""
    taken = None
    if f and f["taken_local"] and len(f["taken_local"]) >= 19:
        try:
            taken = datetime.fromisoformat(f["taken_local"][:19].replace(" ", "T"))
        except ValueError:
            taken = None
    return {"taken": taken, "kind": f["media_kind"] if f else None, "camera": camera or None,
            "hash": h[0] if h else None, "spot": (g[0], g[1]) if g else None}


def _metres(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    x = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6_371_000.0 * math.asin(math.sqrt(x))


def record(conn: sqlite3.Connection, request_id: str | None, group_id: int, action: str, photo_id: int,
           other_photo_id: int | None) -> None:
    if action not in ACTIONS:
        raise ValueError(action)
    g = conn.execute("SELECT kind, made_with FROM SimilarGroups WHERE id = ?", (group_id,)).fetchone()
    a = _facts(conn, photo_id)
    b = _facts(conn, other_photo_id) if other_photo_id is not None else None
    seconds = phash = metres = same = None
    if b is not None:
        if a["taken"] and b["taken"]:
            seconds = abs((a["taken"] - b["taken"]).total_seconds())
        if a["hash"] is not None and b["hash"] is not None:
            phash = bin((a["hash"] ^ b["hash"]) & (2 ** 64 - 1)).count("1")
        if a["spot"] and b["spot"]:
            metres = round(_metres(a["spot"], b["spot"]), 1)
        if a["camera"] and b["camera"]:
            same = int(a["camera"] == b["camera"])
    conn.execute(
        "INSERT INTO SimilarCorrections (group_id, group_kind, action, photo_id, other_photo_id, seconds_apart, "
        "phash_distance, metres_apart, same_camera, camera, other_camera, media_kind, other_media_kind, made_with, "
        "settings_now, request_id, created_timestamp) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (group_id, g["kind"] if g else "similar", action, photo_id, other_photo_id, seconds, phash, metres, same,
         a["camera"], b["camera"] if b else None, a["kind"], b["kind"] if b else None, g["made_with"] if g else None,
         json.dumps(settings(conn), sort_keys=True), request_id, utc_now()))
