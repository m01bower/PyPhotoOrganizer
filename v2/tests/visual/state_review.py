"""State for the Photo Review boards (PhotoReview, LargePhoto...): pinned albums and a photo title.

What: pins the albums "Tuscany 2019" and "Best of" (the boards' Pinned box: Events, Grandkids),
protects "Tuscany 2019" (its lock), and gives photo 4 a title, "Farmhouse at sunset" (the large
view's name in the top bar).
Why: the sample library pins nothing and titles only photo 1; the boards show both.
"""
from __future__ import annotations

import sqlite3


def add(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE Albums SET is_pinned = 1 WHERE album_name IN ('Tuscany 2019', 'Best of')")
    conn.execute("UPDATE Albums SET is_protected = 1 WHERE album_name = 'Tuscany 2019'")
    conn.execute("UPDATE PhotoFields SET title = 'Farmhouse at sunset' WHERE photo_id = 4")
