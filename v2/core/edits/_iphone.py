"""Edits made on an iPhone, read as this app's own edits (CC-058).

What: decode() reads Apple's edit record (an .AAE beside IMG_1234.*, or the Adjustments.plist in a
Mylio .myb): a property list whose adjustmentData is JSON or a property list, usually raw-deflate
compressed, with the master's size and orientation and a list of adjustments. It gives the iPhone's
quarter turns, straighten angle and crop in this app's terms; colour looks and adjustments that cannot
be drawn the same way are only named ("Vivid", "Light"). compare() works the turn and crop out of
the iPhone's edited copy instead (FullSizeRender, IMG_E1234.*) when there is no record it can read,
by matching the copy against the photo at a reduced size.
Why: the iPhone keeps the original and records its edits beside it; the archive keeps the original
too, so its edits become instructions here and the original file is never changed.
Outcome: an IPhoneEdit (or None), measured on the photo as imported.

How Apple's numbers map (checked against the iPhone's own edited copies): the crop rectangle is in
the stored pixels before any orientation, origin bottom left (Core Image); the straighten angle is in
radians, positive turning the picture clockwise as shown; metadata.orientation is the EXIF flag the
edited picture is shown with, so the iPhone's quarter turns are the turns from the photo's own flag to
it. masterWidth and masterHeight are the master's size as shown with its own flag.
"""
from __future__ import annotations

import json
import math
import plistlib
import re
import zlib
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PIL import Image

from core.edits import _store

APPLE_FORMAT = "com.apple.photo"
FULL = 0.004
"""A crop this close to every edge is no crop."""
MATCH_SIZE = 360
"""Longest side, in pixels, the photo is reduced to before matching the edited copy."""
MATCH_MIN = 0.72
"""Lowest match score taken as the edited copy's place in the photo."""

LOOKS = {"SmartTone": "Light", "SmartColor": "Colour", "SmartBlackAndWhite": "Black & White",
         "WhiteBalance": "White balance", "RKProSharpenOperation": "Sharpness",
         "DGDefinition2Operation": "Definition", "RKNoiseReductionOperation": "Noise reduction",
         "DGVignetteEffectOperation": "Vignette", "DepthEffect": "Portrait depth", "PortraitEffect": "Portrait",
         "PortraitLighting": "Portrait lighting", "RedEyeBB": "Red-eye", "RedEye": "Red-eye",
         "Retouch": "Retouch", "RKRetouchOperation": "Retouch", "Levels": "Levels", "Curves": "Curves",
         "SelectiveColor": "Selective colour", "Mute": "Sound off", "Trim": "Trim", "SlowMotion": "Slow motion",
         "LivePhotoKeyFrame": "Key photo", "AutoLoop": "Loop", "Semantic": "Photographic style"}
"""Apple's adjustment names in plain words (only noted: this app does not draw them the iPhone's way)."""
FILTERS = {"Silverplate": "Silvertone", "Mono": "Mono", "Tonal": "Tonal", "Noir": "Noir", "Chrome": "Chrome",
           "Fade": "Fade", "Instant": "Instant", "Process": "Process", "Transfer": "Transfer"}
NOT_LOOKS = ("Crop", "Orientation")


@dataclass
class IPhoneEdit:
    """The iPhone's edits on one photo, measured on the photo as imported."""
    turns: int = 0                         # clockwise quarter turns from the photo's own flag
    angle: float = 0.0                     # straighten, degrees clockwise
    crop: tuple[float, float, float, float] | None = None   # left, top, right, bottom: fractions of the
                                           # picture as shown after the turns and the straighten
    notes: list[str] = field(default_factory=list)          # looks only noted
    how: str = "record"                    # record or compared

    def instructions(self) -> list[dict[str, Any]]:
        """The straighten and crop as PhotoEdits entries, marked as the iPhone's."""
        out: list[dict[str, Any]] = []
        if self.angle:
            out.append({"kind": "straighten", "params": {"angle": round(self.angle, 3), "source": "iphone"}})
        if self.crop is not None:
            l, t, r, b = (round(v, 6) for v in self.crop)
            out.append({"kind": "crop", "params": {"shape": "free", "orientation": "wide" if r - l >= b - t
                                                   else "tall", "left": l, "top": t, "right": r, "bottom": b,
                                                   "source": "iphone"}})
        return out


# -- the record -------------------------------------------------------------------------------

def _payload(data: Any) -> Any:
    """adjustmentData unpacked: raw deflate, zlib or plain; JSON or a property list."""
    if isinstance(data, (dict, list)):
        return data
    if not isinstance(data, (bytes, bytearray)):
        return None
    for unpack in (lambda b: zlib.decompress(b, -15), zlib.decompress, lambda b: b):
        try:
            raw = unpack(bytes(data))
        except zlib.error:
            continue
        for parse in (json.loads, plistlib.loads):
            try:
                return parse(raw)
            except (ValueError, plistlib.InvalidFileException, TypeError, UnicodeDecodeError, OverflowError):
                continue
    return None


def _filter_name(settings: dict[str, Any]) -> str:
    name = str(settings.get("effectName") or settings.get("filterName") or "Filter")
    name = re.sub(r"^(3D|CIPhotoEffect)", "", name)
    words = " ".join(re.findall(r"[A-Z][a-z]*|[a-z]+|\d+", name)) or name
    return FILTERS.get(name, words)


def _map(flag: int, u: float, v: float) -> tuple[float, float]:
    """A point (fractions, y down) of the stored pixels, as shown with an EXIF flag."""
    return {1: (u, v), 2: (1 - u, v), 3: (1 - u, 1 - v), 4: (u, 1 - v), 5: (v, u), 6: (1 - v, u),
            7: (1 - v, 1 - u), 8: (v, 1 - u)}.get(flag, (u, v))


def _straightened(box: tuple[float, float, float, float], angle: float, w: float, h: float
                  ) -> tuple[float, float, float, float]:
    """A box (fractions of a w x h picture) as fractions of that picture after core.shared.edit_maths
    straightens it by angle (turned about its centre, the angled edges cut away)."""
    if not angle:
        return box
    t = math.radians(abs(angle))
    scale = min(w / (w * math.cos(t) + h * math.sin(t)), h / (w * math.sin(t) + h * math.cos(t)))
    cw, ch = w * scale, h * scale
    ox, oy = (w - cw) / 2, (h - ch) / 2
    l, tp, r, b = box
    return ((l * w - ox) / cw, (tp * h - oy) / ch, (r * w - ox) / cw, (b * h - oy) / ch)


def _clean(box: tuple[float, float, float, float]) -> tuple[float, float, float, float] | None:
    l, t, r, b = (min(1.0, max(0.0, v)) for v in box)
    if r - l < 0.01 or b - t < 0.01:
        return None
    if l < FULL and t < FULL and r > 1 - FULL and b > 1 - FULL:
        return None
    return (l, t, r, b)


def is_apple_record(record: bytes) -> bool:
    try:
        d = plistlib.loads(record)
    except (plistlib.InvalidFileException, ValueError, TypeError, OverflowError):
        return False
    return isinstance(d, dict) and str(d.get("adjustmentFormatIdentifier", "")).startswith(APPLE_FORMAT)


def decode(record: bytes, own_flag: int) -> IPhoneEdit | None:
    """The edits in an Apple edit record, for a photo imported with EXIF flag own_flag; None when the
    record cannot be read (another app's format, or a shape this does not know)."""
    if not is_apple_record(record):
        return None
    d = plistlib.loads(record)
    payload = _payload(d.get("adjustmentData"))
    if not isinstance(payload, dict) or not isinstance(payload.get("adjustments"), list):
        return None
    meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    own = own_flag if own_flag in range(1, 9) else 1
    shown = meta.get("orientation") if meta.get("orientation") in range(1, 9) else own
    out = IPhoneEdit()
    crop: dict[str, Any] | None = None
    for a in payload["adjustments"]:
        if not isinstance(a, dict) or a.get("enabled") is False:
            continue
        ident, settings = str(a.get("identifier", "")), a.get("settings") or {}
        if ident == "Crop" and isinstance(settings, dict):
            crop = settings
        elif ident == "Orientation" and isinstance(settings, dict) and settings.get("value") in range(1, 9):
            shown = settings["value"]
        elif ident == "Effect" and isinstance(settings, dict):
            out.notes.append(_filter_name(settings))
        elif ident not in NOT_LOOKS:
            out.notes.append(LOOKS.get(ident, " ".join(re.findall(r"[A-Z][a-z]+", ident)) or ident))
    out.turns = _store.turns_between(own, shown)
    flag = _store.turn(own, out.turns)                   # the flag the photo is shown with here
    if crop is not None:
        try:
            mw, mh = float(meta.get("masterWidth") or 0), float(meta.get("masterHeight") or 0)
            x, y, w, h = (float(crop[k]) for k in ("xOrigin", "yOrigin", "width", "height"))
            angle = math.degrees(float(crop.get("straightenAngle") or 0.0))
        except (KeyError, TypeError, ValueError):
            return None
        if mw <= 0 or mh <= 0:
            mw, mh = x + w, y + h                          # no size: the crop's own extent (a guess)
        w0, h0 = (mh, mw) if own in (5, 6, 7, 8) else (mw, mh)   # the stored pixels
        corners = [_map(flag, x / w0, (h0 - y - h) / h0), _map(flag, (x + w) / w0, (h0 - y) / h0)]
        box = (min(c[0] for c in corners), min(c[1] for c in corners),
               max(c[0] for c in corners), max(c[1] for c in corners))
        out.angle = max(-45.0, min(45.0, angle)) if abs(angle) >= 0.05 else 0.0
        ws, hs = (h0, w0) if flag in (5, 6, 7, 8) else (w0, h0)
        out.crop = _clean(_straightened(box, out.angle, ws, hs))
        if float(crop.get("pitch") or 0) or float(crop.get("yaw") or 0):
            out.notes.append("Perspective")
    out.notes = list(dict.fromkeys(n for n in out.notes if n))
    return out


# -- comparing the edited copy -----------------------------------------------------------------

def _grey(img: Image.Image, size: tuple[int, int]) -> np.ndarray:
    return np.asarray(img.convert("L").resize(size, Image.Resampling.BILINEAR), dtype=np.float32)


def compare(original: Image.Image, render: Image.Image) -> IPhoneEdit | None:
    """The turn and crop that make the photo (as shown with its own flag) look like the iPhone's edited
    copy (upright), worked out at a reduced size; None when the copy is not found in it."""
    import cv2
    ow, oh = original.size
    rw, rh = render.size
    if min(ow, oh, rw, rh) < 8:
        return None
    k = MATCH_SIZE / max(ow, oh)
    base = _grey(original, (max(8, round(ow * k)), max(8, round(oh * k))))
    best: tuple[float, int, tuple[float, float, float, float] | None] = (-1.0, 0, None)
    for turns in range(4):
        page = np.ascontiguousarray(np.rot90(base, -turns))  # turned clockwise
        ph, pw = page.shape
        for scale in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4):    # the copy at the photo's scale, or made smaller
            tw, th = round(rw * k / scale), round(rh * k / scale)
            if tw > pw or th > ph or min(tw, th) < 8:
                continue
            if tw >= pw - 1 and th >= ph - 1:               # the whole picture: compare it as it is
                a = _grey(render, (pw, ph)).ravel()
                b = page.ravel()
                a, b = a - a.mean(), b - b.mean()
                score = float((a * b).sum() / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-6))
                if score > best[0]:
                    best = (score, turns, None)
                continue
            found = cv2.matchTemplate(page, _grey(render, (tw, th)), cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(found)
            if score > best[0]:
                best = (float(score), turns, (x / pw, y / ph, (x + tw) / pw, (y + th) / ph))
    score, turns, box = best
    if score < MATCH_MIN:
        return None
    return IPhoneEdit(turns=turns, crop=_clean(box) if box else None, how="compared")
