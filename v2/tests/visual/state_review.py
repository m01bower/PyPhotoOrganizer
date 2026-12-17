"""State for the Photo Review boards (PhotoReview, LargePhoto...): a photo title and
archived photos whose dates wait in Needs review.

What: gives photo 4 a title, "Farmhouse at sunset" (the large view's name in the top bar). The
pinned and protected albums are state_albums.py's (Pinned: Grandkids, Kitchen frame; Italy locked).
Archived photos 5, 9 and 12 get date levels 2, 3 and 4 with a Pending date review (as 313 archived
photos of a real archive have), so All photos shows their numbered level badges.
Why: the sample library titles only photo 1 and has no archived photo waiting in
Needs review; the boards show both.
"""
from __future__ import annotations

import sqlite3


def add(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE PhotoFields SET title = 'Farmhouse at sunset' WHERE photo_id = 4")

    for photo_id, level, score in ((5, 2, 72), (9, 3, 55), (12, 4, 35)):
        conn.execute("UPDATE UniquePhotos SET date_level = ?, date_score = ? WHERE photo_id = ?", (level, score, photo_id))
        conn.execute(
            "INSERT INTO UnreliableDates (file_hash, source_path, photo_id, date_score, date_level, flag_reason, review_status) "
            "SELECT file_hash, IFNULL(relative_path, ''), photo_id, ?, ?, 'weak date', 'Pending' FROM UniquePhotos "
            "WHERE photo_id = ? ORDER BY rowid DESC LIMIT 1", (score, level, photo_id))
