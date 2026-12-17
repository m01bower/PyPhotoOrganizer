"""Pictures for the framing's face check (Crop for me): generated, never real faces or the operator's photos.

What: no_faces() yields pictures with no face in them: the print finder benchmark's prints on desks,
scanners and ordinary photos, and plain textures (wood, carpet, fabric, granite, foliage, blobs).
faces() yields pictures with drawn faces (shaded skin, eyes, brows, nose, mouth, hair) and where
they are, in colour, grey or sepia. Every picture is at the framing's analysis size (640 long side).
Why: the operator was told "Puts the two faces on the lower third" of a print on brown wood that has
no faces (2026-12-17). The face check is measured here: no false faces at all on the no-face
pictures, and as many drawn faces found as may be. Drawn faces are not real ones: how many real
faces are found is not measured here.
"""
from __future__ import annotations

from collections.abc import Iterator

import cv2
import numpy as np
from PIL import Image

from tests.modules.edits.print_finder_bench import generate as g

Box = tuple[float, float, float, float]
SIDE = 640
TEXTURES = ("wood_light", "wood_mid", "wood_dark", "carpet", "fabric", "granite", "foliage", "blobs")
SKIN = ((224, 172, 140), (198, 140, 105), (160, 110, 80), (110, 75, 55), (236, 196, 170))


def small(img: Image.Image) -> Image.Image:
    out = img.copy()
    out.thumbnail((SIDE, SIDE), Image.Resampling.BILINEAR)
    return out


def foliage(rng: np.random.Generator, h: int, w: int) -> np.ndarray:
    out = np.zeros((h, w, 3), np.float32)
    out[:] = rng.uniform(20, 60, 3) * np.array([0.6, 1.2, 0.5])
    for _ in range(int(rng.integers(300, 900))):
        r = rng.uniform(4, 30)
        col = (rng.uniform(20, 120), rng.uniform(80, 200), rng.uniform(10, 90))
        cv2.ellipse(out, (int(rng.uniform(0, w)), int(rng.uniform(0, h))), (int(r), int(r * rng.uniform(0.3, 0.7))),
                    rng.uniform(0, 180), 0, 360, col, -1)
    return cv2.GaussianBlur(out, (0, 0), 1.0)


def blobs(rng: np.random.Generator, h: int, w: int) -> np.ndarray:
    """Blobs on a mottled ground, some of them skin-coloured."""
    out = np.zeros((h, w, 3), np.float32)
    out[:] = rng.uniform(40, 220, 3)
    out *= (1 + 0.2 * g.smooth_noise(rng, h, w, 6))[..., None]
    for _ in range(int(rng.integers(5, 40))):
        r = rng.uniform(5, 0.2 * min(h, w))
        col = rng.uniform(0, 255, 3)
        if rng.random() < 0.4:
            col = np.array([rng.uniform(170, 230), rng.uniform(120, 180), rng.uniform(90, 150)])
        cv2.ellipse(out, (int(rng.uniform(0, w)), int(rng.uniform(0, h))), (int(r), int(r * rng.uniform(0.5, 1.5))),
                    rng.uniform(0, 180), 0, 360, col.tolist(), -1)
    return cv2.GaussianBlur(out, (0, 0), rng.uniform(0.5, 3))


def texture(i: int, seed: int = 50_000) -> tuple[str, Image.Image]:
    rng = np.random.default_rng(seed + i)
    w, h = g.SIZES[i % 4]
    kind = TEXTURES[i % len(TEXTURES)]
    a = foliage(rng, h, w) if kind == "foliage" else blobs(rng, h, w) if kind == "blobs" else g.background(rng, kind, h, w)
    a = np.clip(a + rng.normal(0, 3, a.shape), 0, 255).astype(np.uint8)
    return f"texture_{kind}_{i}", small(g.to_jpeg(a, rng.integers(60, 93)))


def no_faces(split: str = "holdout", textures: int = 300) -> Iterator[tuple[str, Image.Image]]:
    """Every case of the print finder benchmark's split (412), then `textures` plain textures."""
    for case in g.cases(split):
        yield case.name, small(case.image())
    seed = {"dev": 50_000, "test": 55_000, "holdout": 60_000}[split]
    for i in range(textures):
        yield texture(i, seed)


def draw_face(out: np.ndarray, rng: np.random.Generator, cx: float, cy: float, s: float) -> Box:
    """A shaded frontal face s pixels wide, with hair and neck; returns the face's box."""
    h, w = out.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    skin = np.array(SKIN[int(rng.integers(len(SKIN)))], np.float32) * rng.uniform(0.9, 1.05)
    rx, ry = s / 2, s * 0.65
    hair = np.array(rng.choice([(30, 20, 15), (80, 50, 30), (150, 110, 60), (60, 60, 60)]), np.float32)
    out[((xx - cx) / (rx * 1.15)) ** 2 + ((yy - (cy - 0.15 * s)) / (ry * 1.05)) ** 2 < 1] = hair
    out[(abs(xx - cx) < 0.28 * s) & (yy > cy) & (yy < cy + 1.2 * s)] = skin * 0.8
    d = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
    m = d < 1
    shade = 1.0 - 0.25 * d - 0.1 * (xx - cx) / rx
    out[m] = skin[None, :] * shade[m][:, None]

    def ell(x: float, y: float, ax: float, ay: float, col) -> None:
        cv2.ellipse(out, (int(x), int(y)), (max(1, int(ax)), max(1, int(ay))), 0, 0, 360, col, -1, cv2.LINE_AA)

    ey, ex = cy - 0.12 * s, 0.21 * s
    for side in (-1, 1):
        x = cx + side * ex
        ell(x, ey - 0.02 * s, 0.13 * s, 0.07 * s, (skin * 0.65).tolist())     # eye socket
        ell(x, ey, 0.09 * s, 0.04 * s, (235, 235, 230))                      # white of the eye
        ell(x, ey, 0.04 * s, 0.04 * s, (60, 40, 30))                         # iris
        cv2.line(out, (int(x - 0.11 * s), int(ey - 0.11 * s)), (int(x + 0.11 * s), int(ey - 0.12 * s)),
                 hair.tolist(), max(1, int(0.035 * s)), cv2.LINE_AA)         # brow
    ell(cx, cy + 0.12 * s, 0.07 * s, 0.03 * s, (skin * 0.6).tolist())        # under the nose
    ell(cx, cy + 0.3 * s, 0.15 * s, 0.035 * s, (150, 70, 70))                # mouth
    return (cx - rx, cy - ry, cx + rx, cy + ry)


def face_picture(i: int, look: str = "colour", seed: int = 70_000) -> tuple[Image.Image, list[Box]]:
    """One to three drawn faces, 10 to 30% of the short side, on a blurred photo-like scene."""
    rng = np.random.default_rng(seed + i)
    w, h = g.SIZES[i % 3]
    a = cv2.GaussianBlur(g.scene(rng, h, w), (0, 0), 4)
    n = int(rng.integers(1, 4))
    truth = [draw_face(a, rng, (k + 0.5) * w / n + rng.uniform(-0.05, 0.05) * w, rng.uniform(0.3, 0.6) * h,
                       rng.uniform(0.1, 0.3) * min(h, w)) for k in range(n)]
    a = cv2.GaussianBlur(a, (0, 0), rng.uniform(0.8, 2.0))
    if look == "grey":
        a = np.repeat(a.mean(axis=2, keepdims=True), 3, axis=2)
    elif look == "sepia":
        a = a.mean(axis=2, keepdims=True) * np.array([1.07, 0.86, 0.62], np.float32) + 15
    a = np.clip(a + rng.normal(0, 3, a.shape), 0, 255).astype(np.uint8)
    k = SIDE / max(w, h)
    return small(g.to_jpeg(a, rng.integers(70, 93))), [(x0 * k, y0 * k, x1 * k, y1 * k) for x0, y0, x1, y1 in truth]


def faces(n: int = 100, look: str = "colour") -> Iterator[tuple[Image.Image, list[Box]]]:
    for i in range(n):
        yield face_picture(i, look)


def found(box: Box, truth: Box) -> bool:
    """A found box matches a drawn face when its centre lies inside the face."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return truth[0] <= cx <= truth[2] and truth[1] <= cy <= truth[3]
