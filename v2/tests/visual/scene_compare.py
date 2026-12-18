"""State for the `compare-grid` scene (D-48): a stack of twelve similar photos; and for `compare-again`
(CC-046): a stack of six, to decide and then compare the three kept again.

What: twelve(db, folder) grows the boards' open stack of photo 1 (three photos) with nine more of the
library's writable archive JPEGs that are in no other stack or copy group, and repaints their files
as near-copies of the stack's own scene, so the twelve look like one burst. Their sizes stay as they
are; one is a little larger. Everything is made up and deterministic.
Why: the boards' library has stacks of two and three; the grid layout starts at five.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from PIL import Image

from tests.visual import library, scenes

ADD = 9


def twelve(db_path: Path, folder: Path) -> None:
    _grow(db_path, ADD)


def six(db_path: Path, folder: Path) -> None:
    _grow(db_path, 3)


def _grow(db_path: Path, add: int) -> None:
    from tests.sample_library import FILES_NAME, LOCATIONS
    files = db_path.parent / FILES_NAME
    with sqlite3.connect(db_path) as conn:
        gid = conn.execute("SELECT g.id FROM SimilarGroups g JOIN SimilarGroupMembers m ON m.group_id = g.id "
                           "WHERE g.kind = 'similar' AND g.status = 'open' AND m.photo_id = 1").fetchone()[0]
        first = conn.execute("SELECT MIN(photo_id) FROM SimilarGroupMembers WHERE group_id = ?", (gid,)).fetchone()[0]
        rows = conn.execute(
            "SELECT u.photo_id, u.root_id, u.relative_path FROM UniquePhotos u JOIN PhotoFields f ON f.photo_id = u.photo_id "
            "WHERE f.media_kind = 'photo' AND u.root_id IS NOT NULL AND lower(u.relative_path) LIKE '%.jpg' "
            "AND u.photo_id NOT IN (SELECT photo_id FROM SimilarGroupMembers) "
            "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
            "AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = u.photo_id) "
            "ORDER BY u.photo_id").fetchall()
        picked: list[tuple[int, Path]] = []
        for pid, rid, rel in rows:
            path = files / LOCATIONS[rid] / rel if rid in LOCATIONS else None
            if path is None or not path.is_file() or not os.access(path, os.W_OK):
                continue
            picked.append((pid, path))
            if len(picked) == add:
                break
        if len(picked) < add:
            raise RuntimeError(f"the boards' library has too few writable JPEG photos for a stack of {add + 3}")
        kind = library._kind_of(first)
        for i, (pid, path) in enumerate(picked):
            with Image.open(path) as im:
                w, h = im.size
            pic = scenes.vary(scenes.paint(kind, f"photo-{first}", (w * library.SCALE, h * library.SCALE)), 3 + i % 5,
                              f"photo-{first}-{pid}")
            pic.save(path, "JPEG", quality=88)
        conn.executemany("INSERT INTO SimilarGroupMembers (group_id, photo_id, closeness_bits) VALUES (?, ?, ?)",
                         [(gid, pid, 4 + i % 6) for i, (pid, _) in enumerate(picked)])
        conn.execute("INSERT OR IGNORE INTO PhotoIssues (photo_id, issue, created_timestamp) "
                     "SELECT photo_id, 'similar_stack', '2026-12-17T10:00:00' FROM SimilarGroupMembers WHERE group_id = ?",
                     (gid,))
