"""State for the `fixes` scene: the Edited badge in every grid, the sidebar's Trash counts and the selection after
a delete, and compare's filled-in list (CC-053).

What: edited(db, folder) gives every third photo of the boards' library, the similar stack of photo 1 (photos 1
to 3), the red-X photos and the photos in the delete vault a brightness instruction (PhotoEdits, made up, the
same every run), so albums, Similar photos, compare and Trash all hold edited photos; photo 3 gets a caption.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

WHEN = "2026-12-17T08:00:00"


def edited(db_path: Path, folder: Path) -> None:  # noqa: ARG001 (a scene's prepare)
    with sqlite3.connect(db_path) as conn:
        ids = {r[0] for r in conn.execute(
            "SELECT photo_id FROM PhotoIds WHERE photo_id % 3 = 0 OR photo_id IN (1, 2, 3) "
            "OR photo_id IN (SELECT photo_id FROM TriageActions WHERE action_type = 'delete' AND unmarked_timestamp IS NULL) "
            "OR photo_id IN (SELECT photo_id FROM DeletedFiles)")}
        conn.executemany(
            "INSERT OR IGNORE INTO PhotoEdits (photo_id, position, kind, params, request_id, created_timestamp) "
            "VALUES (?, 1, 'brightness', '{\"amount\": 4}', 'scene-fixes', ?)", [(i, WHEN) for i in sorted(ids) if i])
        # C of photo 1's stack has a caption A and B lack: keeping A and B fills it into both, listed once
        conn.execute("UPDATE PhotoFields SET caption = 'Evening over the hills' WHERE photo_id = 3")
