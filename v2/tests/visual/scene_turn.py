"""State for the `turn-heic` scene: one archive photo of the boards' library becomes a generated iPhone-style HEIC.

What: heic(db, folder) draws a 4032 x 3024 picture (sky above, sea below, a red sun top left and a boat
bottom right, so its way up is plain), saves it as HEIC with EXIF flag 6 (which carries an irot box of the
same turn, as an iPhone's file does), puts it in place of the first writable JPEG archive photo, and points
that photo's rows at it (relative path, file name, size, orientation 6). It names the photo in
PYPHOTO_TURN_SCENE (JSON {"heic": id}) for boards/turnheic.js.
Why: Turn left did nothing to the edit view's picture of a HEIC once the turn was written into the file
(EXIF flag rewritten, irot box not); the boards' library has only JPEGs.
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from PIL import Image, ImageDraw


def picture() -> Image.Image:
    w, h = 4032, 3024
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        top, bottom = ((120, 170, 225), (200, 220, 235)) if y < h * 0.6 else ((60, 110, 140), (30, 70, 100))
        t = y / (h * 0.6) if y < h * 0.6 else (y - h * 0.6) / (h * 0.4)
        d.line((0, y, w, y), fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    d.ellipse((300, 250, 1000, 950), fill=(235, 70, 40))                     # the sun, top left
    bx, by = 3000, 2300                                                      # a boat, bottom right
    d.polygon([(bx - 400, by), (bx + 420, by), (bx + 300, by + 180), (bx - 280, by + 180)], fill=(40, 30, 25))
    d.polygon([(bx - 20, by - 900), (bx - 20, by - 20), (bx - 420, by - 20)], fill=(250, 248, 240))
    return img


def heic(db_path: Path, folder: Path) -> None:
    import pillow_heif
    pillow_heif.register_heif_opener()
    from tests.sample_library import FILES_NAME, LOCATIONS
    files = db_path.parent / FILES_NAME
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT u.photo_id, u.root_id, u.relative_path, u.file_hash FROM UniquePhotos u "
            "JOIN PhotoFields f ON f.photo_id = u.photo_id WHERE f.media_kind = 'photo' AND u.root_id IS NOT NULL "
            "AND lower(u.relative_path) LIKE '%.jpg' AND NOT EXISTS (SELECT 1 FROM PhotoEdits e WHERE e.photo_id = u.photo_id) "
            "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) ORDER BY u.photo_id").fetchall()
        for pid, rid, rel, old_hash in rows:
            path = files / LOCATIONS[rid] / rel if rid in LOCATIONS else None
            if path is None or not path.is_file() or not os.access(path, os.W_OK):
                continue                     # photo 6's file is read-only on purpose
            new_rel = str(Path(rel).with_suffix(".heic"))
            dest = path.with_suffix(".heic")
            ex = Image.Exif()
            ex[0x0112] = 6
            picture().save(dest, "HEIF", exif=ex.tobytes(), quality=70)
            path.unlink()
            # the hash stays (other tables name the photo's file by it), as scene_crop leaves its painted files
            conn.execute("UPDATE UniquePhotos SET relative_path = ?, file_name = ?, file_size = ? WHERE file_hash = ?",
                         (new_rel, dest.name, dest.stat().st_size, old_hash))
            conn.execute("UPDATE PhotoFields SET orientation = 6, width = 4032, height = 3024 WHERE photo_id = ?", (pid,))
            conn.execute("DELETE FROM ThumbnailCache WHERE file_hash = ?", (old_hash,))
            # nothing else waits to be written into it, so the scene sees what a turn alone writes (nothing)
            conn.execute("DELETE FROM PendingFileWrites WHERE photo_id = ?", (pid,))
            conn.execute("UPDATE PhotoTags SET written_to_file = 1 WHERE photo_id = ?", (pid,))
            conn.execute("UPDATE PhotoMarks SET written_to_file = 1 WHERE photo_id = ?", (pid,))
            os.environ["PYPHOTO_TURN_SCENE"] = json.dumps({"heic": pid})
            return
    raise RuntimeError("the boards' library has no writable JPEG photo to make a HEIC of")
