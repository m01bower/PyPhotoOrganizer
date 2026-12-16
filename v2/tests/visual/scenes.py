"""Made-up pictures for the board screenshots: hills, towns, canals, the sea, dives and old scans.

What: paint(kind, seed, size) draws a small landscape with Pillow (sky gradient, sun, hills,
cypresses, houses, water), deterministic for a seed; vary() shifts it slightly, so a similar
group's photos look alike but not the same.
Why: the sample library's files are flat colour blobs; a grid of them looks nothing like the
design boards, which show photos. These are drawn, never anyone's real photos.
"""
from __future__ import annotations

import random

from PIL import Image, ImageDraw, ImageFilter

KINDS = ("tuscany", "town", "canal", "sea", "underwater", "scan")


def _lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def _sky(d: ImageDraw.ImageDraw, w: int, h: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> None:
    for y in range(h):
        d.line((0, y, w, y), fill=_lerp(top, bottom, y / max(1, h - 1)))


SKIES = [((70, 120, 190), (190, 215, 235)),      # day
         ((60, 70, 130), (240, 160, 110)),       # sunset
         ((120, 150, 200), (245, 215, 160)),     # golden
         ((25, 30, 60), (90, 80, 120))]          # dusk


def _hills(d: ImageDraw.ImageDraw, r: random.Random, w: int, h: int, base_y: float, colour: tuple[int, int, int]) -> None:
    pts = [(0, h)]
    phase, amp = r.uniform(0, 6.28), r.uniform(0.03, 0.08) * h
    import math
    for x in range(0, w + 8, 8):
        y = base_y * h + amp * math.sin(x / w * r.uniform(2, 5) + phase)
        pts.append((x, y))
    pts.append((w, h))
    d.polygon(pts, fill=colour)


def _cypress(d: ImageDraw.ImageDraw, x: float, y: float, s: float) -> None:
    d.ellipse((x - 4 * s, y - 34 * s, x + 4 * s, y), fill=(40, 60, 35))


def _house(d: ImageDraw.ImageDraw, x: float, y: float, s: float, wall: tuple[int, int, int]) -> None:
    d.rectangle((x, y - 14 * s, x + 22 * s, y), fill=wall)
    d.polygon([(x - 2 * s, y - 14 * s), (x + 11 * s, y - 21 * s), (x + 24 * s, y - 14 * s)], fill=(160, 70, 50))
    for wx in (x + 4 * s, x + 14 * s):
        d.rectangle((wx, y - 9 * s, wx + 4 * s, y - 4 * s), fill=(60, 45, 40))


def paint(kind: str, seed: str, size: tuple[int, int] = (480, 360)) -> Image.Image:
    r = random.Random(seed)
    w, h = size
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    s = w / 480
    if kind == "underwater":
        _sky(d, w, h, _lerp((20, 110, 150), (10, 60, 110), r.random() * 0.5), (5, 30, 60))
        _hills(d, r, w, h, r.uniform(0.75, 0.85), (150, 140, 110))
        for _ in range(r.randint(3, 7)):                        # fish
            x, y, f = r.uniform(0, w), r.uniform(0.2, 0.7) * h, r.uniform(6, 14) * s
            c = r.choice([(240, 160, 40), (230, 230, 80), (90, 180, 230), (240, 110, 90)])
            d.ellipse((x, y, x + 2.4 * f, y + f), fill=c)
            d.polygon([(x, y + f / 2), (x - f, y), (x - f, y + f)], fill=c)
        for _ in range(r.randint(3, 6)):                        # coral
            x = r.uniform(0, w)
            d.ellipse((x, 0.78 * h, x + r.uniform(20, 50) * s, h), fill=r.choice([(200, 90, 110), (220, 140, 80), (160, 80, 160)]))
    elif kind == "scan":
        top, bottom = r.choice(SKIES[:3])
        _sky(d, w, h, top, bottom)
        _hills(d, r, w, h, r.uniform(0.45, 0.6), (80, 110, 80))
        d.rectangle((0, int(0.72 * h), w, h), fill=(70, 100, 130))
        for i in range(r.randint(2, 5)):                        # people
            x = w * (0.2 + 0.15 * i) + r.uniform(-10, 10)
            y = 0.68 * h
            d.ellipse((x - 7 * s, y - 52 * s, x + 7 * s, y - 38 * s), fill=(200, 160, 130))
            d.rectangle((x - 9 * s, y - 38 * s, x + 9 * s, y), fill=r.choice([(160, 50, 50), (50, 70, 140), (220, 200, 90)]))
        img = img.convert("L").convert("RGB")
        sepia = Image.new("RGB", size, (190, 150, 100))
        img = Image.blend(img, sepia, 0.35)
        d = ImageDraw.Draw(img)
        b = int(10 * s)
        d.rectangle((0, 0, w - 1, h - 1), outline=(240, 235, 220), width=b)
    else:
        top, bottom = r.choice(SKIES)
        _sky(d, w, h, top, bottom)
        sun = _lerp(bottom, (255, 245, 210), 0.7)
        sx, sy = r.uniform(0.2, 0.8) * w, r.uniform(0.15, 0.4) * h
        d.ellipse((sx - 14 * s, sy - 14 * s, sx + 14 * s, sy + 14 * s), fill=sun)
        if kind == "tuscany":
            _hills(d, r, w, h, 0.5, _lerp((120, 140, 90), top, 0.35))
            _hills(d, r, w, h, 0.62, (150, 160, 90))
            _hills(d, r, w, h, 0.75, (170, 150, 80))
            for _ in range(r.randint(1, 2)):
                _house(d, r.uniform(0.1, 0.8) * w, r.uniform(0.6, 0.7) * h, s * r.uniform(0.8, 1.4), (225, 200, 160))
            for _ in range(r.randint(4, 9)):
                _cypress(d, r.uniform(0, w), r.uniform(0.65, 0.95) * h, s * r.uniform(0.8, 1.6))
        elif kind == "town":
            base = r.uniform(0.55, 0.65) * h
            dome = r.uniform(0.3, 0.7) * w
            d.ellipse((dome - 30 * s, base - 70 * s, dome + 30 * s, base - 10 * s), fill=(190, 100, 70))
            d.rectangle((dome + 50 * s, base - 90 * s, dome + 60 * s, base), fill=(210, 190, 160))
            for row in range(6):
                y = base + row * 0.07 * h
                x = -r.uniform(0, 20)
                while x < w:
                    bw = r.uniform(14, 30) * s
                    bh = r.uniform(18, 40) * s
                    c = _lerp((215, 170, 120), (180, 110, 80), r.random())
                    d.rectangle((x, y - bh, x + bw, y + 0.08 * h), fill=c)
                    for wy in range(int(y - bh + 4), int(y), int(8 * s) or 1):
                        d.rectangle((x + 3, wy, x + 6, wy + 3), fill=(90, 60, 50))
                    x += bw
        elif kind == "canal":
            water = int(0.6 * h)
            d.rectangle((0, water, w, h), fill=_lerp(bottom, (40, 90, 110), 0.6))
            for side in (0, 1):
                for i in range(7):
                    x0 = i * w * 0.05 if side == 0 else w - (i + 1) * w * 0.05
                    top_y = water - (180 - i * 22) * s
                    c = r.choice([(200, 90, 70), (230, 180, 120), (190, 130, 90), (220, 200, 170)])
                    d.rectangle((x0, top_y, x0 + w * 0.05, water), fill=c)
                    d.rectangle((x0, water, x0 + w * 0.05, water + (water - top_y) * 0.4), fill=_lerp(c, (40, 90, 110), 0.6))
            bx = r.uniform(0.35, 0.6) * w
            d.polygon([(bx, water + 20 * s), (bx + 60 * s, water + 20 * s), (bx + 50 * s, water + 28 * s), (bx + 8 * s, water + 28 * s)], fill=(30, 25, 25))
        else:  # sea
            hor = int(r.uniform(0.5, 0.6) * h)
            d.rectangle((0, hor, w, h), fill=_lerp(top, (20, 70, 120), 0.5))
            _hills(d, r, w, hor + 2, 0.92, _lerp(top, (90, 100, 120), 0.5))
            for _ in range(r.randint(0, 2)):
                bx, by = r.uniform(0.1, 0.8) * w, hor + r.uniform(10, 50) * s
                d.polygon([(bx, by), (bx + 18 * s, by - 40 * s), (bx + 18 * s, by)], fill=(245, 245, 240))
                d.polygon([(bx - 6 * s, by), (bx + 30 * s, by), (bx + 24 * s, by + 6 * s), (bx, by + 6 * s)], fill=(70, 50, 40))
            d.rectangle((0, int(0.85 * h), w, h), fill=(225, 205, 160))
    return img.filter(ImageFilter.GaussianBlur(0.6 * s))


def vary(img: Image.Image, amount: int, seed: str) -> Image.Image:
    """A near-copy: shifted a few pixels and a little brighter or darker (a similar shot)."""
    if not amount:
        return img
    r = random.Random(seed)
    dx, dy = r.randint(-amount, amount), r.randint(-amount, amount)
    w, h = img.size
    big = img.resize((w + 2 * amount, h + 2 * amount))
    out = big.crop((amount + dx, amount + dy, amount + dx + w, amount + dy + h))
    return Image.eval(out, lambda v: max(0, min(255, int(v * (1 + r.uniform(-0.06, 0.06))))))
