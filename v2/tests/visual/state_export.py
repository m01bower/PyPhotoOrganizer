"""State for the Refresh preview of Export to a photo frame (scene export-refresh, CC-025).

What: in album 2's export folder ("Frame SD card", root 15), one copy the album made is deleted
and one is cut short (missing and damaged, put back by a Refresh); a dozen files the album did
not make are added (a flyer, an old trip's photos in a subfolder); and the files an OS leaves on
a card (.DS_Store, Thumbs.db, a System Volume Information folder).
Why: the sample library's frame folder holds only the album's own copies, so the preview would
have nothing to list. Everything is made up and deterministic.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path


def add(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT path FROM RootLocations WHERE root_id = 15").fetchone()
    if row is None:
        return
    frame = Path(row[0])
    names = [r[0].rsplit("/", 1)[-1] for r in conn.execute(
        "SELECT relative_path FROM FileLocations WHERE location_type LIKE 'album_export:2:%' ORDER BY relative_path")]
    if len(names) >= 2:
        (frame / names[0]).unlink(missing_ok=True)                  # missing
        (frame / names[1]).write_bytes(b"cut short")               # damaged
    (frame / "Holiday flyer.pdf").write_bytes(b"%PDF-1.4 made up")
    (frame / "Old trip").mkdir(exist_ok=True)
    for i in range(10):
        (frame / "Old trip" / f"IMG_{4100 + i}.JPG").write_bytes(b"old trip " + bytes([i]))
    (frame / "frame-settings.txt").write_text("brightness=70\n")
    (frame / ".DS_Store").write_bytes(b"made by a Mac")
    (frame / "Thumbs.db").write_bytes(b"made by Windows")
    (frame / "System Volume Information").mkdir(exist_ok=True)


def one_video(db_path: Path, folder: Path) -> None:  # noqa: ARG001 (a scene's prepare)
    """Scene export-picture: the newest archived photo is marked a video, so the Export dialog's
    selection holds something that always goes out as it is (the sample library has no videos)."""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE PhotoFields SET media_kind = 'video' WHERE photo_id = (SELECT MAX(photo_id) FROM PhotoFields "
                     "WHERE photo_id IN (SELECT photo_id FROM UniquePhotos WHERE root_id IS NOT NULL))")
        conn.commit()
    finally:
        conn.close()
