"""Board state for the Edit view, Underwater fix and Delete marked photos boards.

What: photo 1 gets the edits the Edit view boards show (Quick Fix, straightened -3 degrees,
saturation +12, one earlier change); photos 3, 9 and 14 are marked with Red X, so with the
sample's 24 and 25 five photos wait in Delete marked photos (3 a similar shot of 2, 9 a copy of 10); and this machine's depth model
counts as downloaded (a placeholder file with its record, in the run's own settings folder).
Why: the sample library has no edits and only two marked photos, and the Underwater fix shows
only a download button until the model is on the machine. The engine does not run the model
yet (core/underwater/_model.py: depth comes from the colours), so a placeholder is enough
and nothing is ever downloaded.
"""
from __future__ import annotations

import json
import sqlite3

from core.underwater import _model

STAMP = "2026-12-01T12:00:00Z"
EDITS = [("quick_fix", {}), ("straighten", {"angle": -3.0}), ("saturation", {"amount": 12})]
RED_X = (3, 9, 14)
# Why they are marked (CC-012): 3 is a similar shot of 2, kept instead; 9 a copy of 10.
GROUPS = (("similar", {2: "keep", 3: "reject"}), ("duplicate", {10: None, 9: None}))


def add(conn: sqlite3.Connection) -> None:
    for position, (kind, params) in enumerate(EDITS, start=1):
        conn.execute("INSERT INTO PhotoEdits (photo_id, position, kind, params, state, request_id, created_timestamp) "
                     "VALUES (?, ?, ?, ?, 'active', 'visual-board-edits', ?)", (1, position, kind, json.dumps(params), STAMP))
    for pid in RED_X:
        conn.execute("INSERT INTO TriageActions (file_hash, action_type, marked_timestamp, photo_id, origin) "
                     "SELECT file_hash, 'delete', ?, photo_id, 'operator' FROM UniquePhotos WHERE photo_id = ? "
                     "AND revised_photo IS NULL LIMIT 1", (STAMP, pid))
    for kind, members in GROUPS:
        gid = conn.execute("INSERT INTO SimilarGroups (kind, status, created_timestamp) VALUES (?, 'settled', ?)",
                           (kind, STAMP)).lastrowid
        conn.executemany("INSERT OR IGNORE INTO SimilarGroupMembers (group_id, photo_id, decision) VALUES (?, ?, ?)",
                         [(gid, pid, decision) for pid, decision in members.items()])
    folder = _model.model_folder()
    folder.mkdir(parents=True, exist_ok=True)
    placeholder = b"placeholder: the engine estimates depth from colours\n"
    (folder / "model.onnx").write_bytes(placeholder)
    (folder / "model.json").write_text(json.dumps({"name": _model.NAME, "licence": _model.LICENCE, "url": "placeholder",
                                                   "size_bytes": len(placeholder), "sha256": "", "downloaded": STAMP}),
                                       encoding="utf-8")
