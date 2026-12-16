"""Reading a photo's pixels: recognising underwater photos, measuring them, and their depth maps.

What: a small copy of the photo's current file (never written), the colour measurement
that gives the starting touch-ups, the "mostly open water" check, and the depth estimate
kept as a cache file on this machine.
Why: each photo is measured on its own, since the cast and the subject distance change
from shot to shot (Spec 3, Underwater fix).
Outcome: measure() gives (recognised, touch-ups, check reason); depth maps are made once
per photo's pixels and shown light near, dark far.

Depth: until the depth model can run (see _model), the distance is estimated from the
colours: red is lost first with distance, and far water is smooth and blue-green. Depth
maps are stored in the file's own orientation; the photo's orientation flag is applied
when one is shown.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import Database
from core.shared import storage
from core.underwater import _model

WORK_SIDE = 512                     # measurements and depth maps work on this long side
OPEN_WATER_SHARE = 0.6
OPEN_WATER_REASON = "Mostly open water: the distance is a guess"
SHOW_SIDES = {"screen": 1600, "medium": 400, "large": 800}
_TURNS = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM,
          5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
          8: Image.Transpose.ROTATE_90}

try:  # HEIC photos (phones)
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover - pillow_heif is a dependency
    pass


def _current(db: Database, photo_id: int) -> Any:
    return db.query_one(
        "SELECT u.root_id, u.relative_path, COALESCE(u.content_hash, i.first_hash) AS pixels FROM UniquePhotos u "
        "JOIN PhotoIds i ON i.photo_id = u.photo_id WHERE u.photo_id = ? "
        "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
        "ORDER BY u.rowid DESC LIMIT 1", (photo_id,))


def pixels_key(db: Database, photo_id: int) -> str | None:
    """What the depth map cache is keyed by: the pixel hash, else the photo's first file hash, so a
    metadata write (a new file revision with the same pixels) keeps its depth map."""
    row = _current(db, photo_id)
    return None if row is None else row["pixels"]


def current_file(db: Database, photo_id: int) -> tuple[str, Path]:
    """(pixels key, path on this machine) of the photo's current archive file. EXTERNAL_FAILED when none."""
    row = _current(db, photo_id)
    if row is None or row["root_id"] is None or not row["relative_path"]:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"photo {photo_id} has no archive file to read",
                           {"photo_id": photo_id})
    return row["pixels"], storage.resolve(db, row["root_id"], row["relative_path"])


def load_small(path: Path) -> np.ndarray:
    """The picture at about WORK_SIDE on its long side, as floats 0..1, in the file's own orientation."""
    try:
        with Image.open(path) as img:
            img.draft("RGB", (WORK_SIDE, WORK_SIDE))
            img = img.convert("RGB")
            img.thumbnail((WORK_SIDE, WORK_SIDE), Image.Resampling.BILINEAR)
            return np.asarray(img, dtype=np.float32) / 255.0
    except (OSError, ValueError, SyntaxError) as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the photo could not be read: {exc}",
                           {"path": path.name}) from None


def _norm(a: np.ndarray) -> np.ndarray:
    lo, hi = np.percentile(a, 2), np.percentile(a, 98)
    return np.clip((a - lo) / max(hi - lo, 1e-6), 0.0, 1.0)


def _smoothness(rgb: np.ndarray) -> np.ndarray:
    """1 where the picture is flat (open water), 0 where it has texture."""
    y = rgb.mean(axis=2)
    gy, gx = np.gradient(y)
    texture = np.hypot(gx, gy)
    return 1.0 - np.clip(texture / 0.04, 0.0, 1.0)


def recognise(rgb: np.ndarray) -> bool:
    """Underwater photos have lost their red: green or blue well above red."""
    r, g, b = (float(rgb[..., i].mean()) for i in range(3))
    return max(g, b) > 1.3 * r + 0.03


def measure(rgb: np.ndarray) -> tuple[bool, dict[str, Any], str | None]:
    """(recognised, the app's own touch-ups, check reason or None)."""
    r, g, b = (float(rgb[..., i].mean()) for i in range(3))
    red_loss = float(np.clip(1.0 - r / max(g, b, 1e-4), 0.0, 1.0))
    touchups = {"water_type": "green_lake" if g > 1.05 * b else "blue_ocean",
                "depth": int(round(np.clip(35 + 40 * red_loss, 0, 100))), "strength": 100,
                "warmth": 0, "tint": 0, "brightness": 0, "contrast": 0, "saturation": 0}
    blueish = np.maximum(rgb[..., 1], rgb[..., 2]) > rgb[..., 0] + 0.05
    open_water = float((blueish & (_smoothness(rgb) > 0.8)).mean())
    return recognise(rgb), touchups, OPEN_WATER_REASON if open_water > OPEN_WATER_SHARE else None


def estimate_depth(rgb: np.ndarray) -> np.ndarray:
    """Relative distance, 0 near .. 1 far, from the colours (the stand-in for the depth model)."""
    red_lost = _norm(np.maximum(rgb[..., 1], rgb[..., 2]) - rgb[..., 0])
    d = 0.65 * red_lost + 0.35 * _smoothness(rgb)
    img = Image.fromarray((d * 255).astype(np.uint8), "L").filter(ImageFilter.BoxBlur(max(2, rgb.shape[1] // 64)))
    return _norm(np.asarray(img, dtype=np.float32) / 255.0)


# -- the depth map cache on this machine --------------------------------------

def depth_file(key: str) -> Path:
    return _model.settings_folder() / "underwater-depth" / f"{key[:40]}.png"


def depth_ready(key: str | None) -> bool:
    return key is not None and depth_file(key).exists()


def make_depth_map(key: str, path: Path) -> None:
    """Work out and save the depth map (light near, dark far) for one file version."""
    d = estimate_depth(load_small(path))
    out = depth_file(key)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    Image.fromarray(((1.0 - d) * 255 + 0.5).astype(np.uint8), "L").save(tmp, "PNG")
    tmp.replace(out)


def show_depth_map(key: str, orientation: int, size: str) -> tuple[bytes, int, int]:
    """The saved depth map turned like the photo and fitted to the size: (JPEG bytes, width, height)."""
    with Image.open(depth_file(key)) as img:
        img = img.convert("L")
    if orientation in _TURNS:
        img = img.transpose(_TURNS[orientation])
    side = SHOW_SIDES[size]
    scale = side / max(img.size)
    img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))),
                     Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue(), img.width, img.height
