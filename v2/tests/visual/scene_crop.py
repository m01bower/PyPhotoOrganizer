"""State for the `crop-for-me` scene (CC-028): a scanned print and a photo with a clear subject.

What: paint(db, folder) draws two made-up pictures over two archive photos of the scene's copy of
the boards' library: an old print lying 3 degrees crooked on a white scanner lid, and a calm sea
with one bright sailing boat off to the side. It names the two photos in PYPHOTO_CROP_SCENE (JSON
{"scan": id, "subject": id}) for the scene scripts (boards/cropforme.js).
Why: the boards' library has no scan with a scanner border and no photo whose subject stands out;
Crop for me needs both to show its suggestions. Everything is drawn and deterministic.
"""
from __future__ import annotations

import json
import os
import random
import sqlite3
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from tests.visual import scenes

SIZE = (1440, 1080)


def scanned_print(tilt: float = 3.0) -> Image.Image:
    """A sepia print (the scenes' "scan" kind) lying tilt degrees clockwise on an off-white lid."""
    w, h = SIZE
    lid = Image.new("RGB", SIZE, (244, 242, 236))
    d = ImageDraw.Draw(lid)
    for x in range(w):                      # the lid's light falls off a little to the right
        d.line((x, 0, x, h), fill=(244 - x * 6 // w, 242 - x * 6 // w, 236 - x * 6 // w))
    pic = scenes.paint("scan", "crop-scan", (1080, 760)).convert("RGBA")
    pic = pic.rotate(-tilt, expand=True, resample=Image.Resampling.BICUBIC)
    lid.paste(pic, ((w - pic.width) // 2 + 24, (h - pic.height) // 2 - 12), pic)
    return lid


def subject_photo() -> Image.Image:
    """A calm sea under a plain sky, one bright boat on the right third."""
    w, h = SIZE
    img = Image.new("RGB", SIZE)
    d = ImageDraw.Draw(img)
    horizon = int(h * 0.55)
    for y in range(h):
        t = y / horizon if y < horizon else (y - horizon) / (h - horizon)
        top, bottom = ((150, 185, 215), (205, 220, 230)) if y < horizon else ((80, 120, 140), (45, 80, 105))
        d.line((0, y, w, y), fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    r = random.Random("crop-subject")
    for _ in range(140):                    # small ripples
        x, y = r.uniform(0, w), r.uniform(horizon + 10, h)
        d.line((x, y, x + r.uniform(20, 60), y), fill=(110, 150, 170), width=2)
    bx, by = int(w * 0.70), int(h * 0.62)   # the boat: a red hull and two white sails
    d.polygon([(bx - 110, by), (bx + 120, by), (bx + 85, by + 46), (bx - 80, by + 46)], fill=(200, 40, 35))
    d.polygon([(bx - 6, by - 250), (bx - 6, by - 8), (bx - 120, by - 8)], fill=(252, 250, 244))
    d.polygon([(bx + 6, by - 210), (bx + 6, by - 8), (bx + 95, by - 8)], fill=(255, 214, 60))
    d.line((bx, by - 260, bx, by), fill=(60, 40, 30), width=6)
    return img.filter(ImageFilter.GaussianBlur(0.6))


def paint(db_path: Path, folder: Path) -> None:
    from tests.sample_library import FILES_NAME, LOCATIONS
    files = db_path.parent / FILES_NAME
    with sqlite3.connect(db_path) as conn:
        # each photo's current archive file (as core.edits._draw finds it), upright, a JPEG, with no changes yet
        rows = conn.execute(
            "SELECT u.photo_id, u.root_id, u.relative_path FROM UniquePhotos u JOIN PhotoFields f ON f.photo_id = u.photo_id "
            "WHERE f.media_kind = 'photo' AND COALESCE(f.orientation, 1) = 1 AND u.root_id IS NOT NULL "
            "AND lower(u.relative_path) LIKE '%.jpg' AND NOT EXISTS (SELECT 1 FROM PhotoEdits e WHERE e.photo_id = u.photo_id) "
            "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
            "ORDER BY u.photo_id").fetchall()
    picked: list[int] = []
    for pid, rid, rel in rows:
        if pid in picked:
            continue
        path = files / LOCATIONS[rid] / rel if rid in LOCATIONS else None
        if path is None or not path.is_file() or not os.access(path, os.W_OK):
            continue                         # photo 6's file is read-only on purpose
        (scanned_print() if not picked else subject_photo()).save(path, "JPEG", quality=90)
        picked.append(pid)
        if len(picked) == 2:
            break
    if len(picked) < 2:
        raise RuntimeError("the boards' library has no two writable JPEG photos to paint")
    os.environ["PYPHOTO_CROP_SCENE"] = json.dumps({"scan": picked[0], "subject": picked[1]})
