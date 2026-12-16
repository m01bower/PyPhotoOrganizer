"""The 'underwater' edit instruction (D-06), kept by core.edits.

What: read a photo's active 'underwater' instruction (its params are the touch-ups in use),
and hand the wanted instructions to edits.run_set_underwater, which writes PhotoEdits.
Why: edits own PhotoEdits (CC-004 item 18); C16 decides the touch-ups, C12 stores them,
records them for Undo, makes the thumbnails again and queues the files.
Outcome: one active 'underwater' row per photo at most. Photos wanting the same params go in
one call (one Undo step); photos with their own measured values are one step each, because
run_set_underwater takes one params for all its photos.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

import core.edits.service as edits
from core.contracts.context import RequestContext
from core.contracts.shapes import Failure


def active(conn: sqlite3.Connection, photo_id: int) -> tuple[int, dict[str, Any]] | None:
    row = conn.execute("SELECT id, params FROM PhotoEdits WHERE photo_id = ? AND kind = 'underwater' "
                       "AND state = 'active' ORDER BY position DESC LIMIT 1", (photo_id,)).fetchone()
    return None if row is None else (int(row[0]), json.loads(row[1]))


def hand_over(ctx: RequestContext, wanted: dict[int, dict[str, Any] | None]) -> list[Failure]:
    """Set each photo's instruction to wanted[photo] (None removes it), after the caller's own
    transaction has saved its state. Returns edits' failures."""
    groups: dict[str, list[int]] = {}
    for pid, params in wanted.items():
        groups.setdefault(json.dumps(params, sort_keys=True), []).append(pid)
    failed: list[Failure] = []
    for key, ids in groups.items():
        failed += edits.run_set_underwater(ctx, ids, json.loads(key))["failed"]
    return failed
