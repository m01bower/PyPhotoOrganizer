"""The sample library every stand-in shares.

What: an in-memory library of 48 photos (three trips, a few undated scans,
one video), tags, albums, saved filters and flags. Stand-ins read and change
it, so a rating set through the ratings stand-in shows up in the filters
stand-in's grid.
Why: stand-ins must return believable sample data that hangs together
(Spec 5, "a fake that follows the same contract and returns sample data").
Outcome: screens and dependent modules can be built and demonstrated before
the real modules land. reset() puts the library back to its starting state;
contract tests call it before each test.
"""
from __future__ import annotations

import copy
import threading
from dataclasses import dataclass, field
from typing import Any

from core.contracts.shapes import Album, PhotoSummary

_lock = threading.RLock()


@dataclass
class FakePhoto:
    photo_id: int
    file_name: str
    taken: str | None
    precision: str | None
    place: tuple[str, str, str] | None      # country, region, city
    latlon: tuple[float, float] | None
    camera: str | None
    folder: str
    media_kind: str = "photo"
    rating: int = 0
    colour_label: str | None = None
    favourite: bool = False
    red_x: bool = False
    tags: set[str] = field(default_factory=set)
    date_level: int | None = None
    date_score: int | None = None
    review_status: str | None = None
    stage: str = "archived"
    thumbnail_version: int = 1
    file_hash: str = ""
    edits: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class FakeLibrary:
    photos: dict[int, FakePhoto]
    albums: dict[int, dict[str, Any]]
    album_members: dict[int, list[int]]
    saved_filters: dict[int, dict[str, Any]]
    colour_label_names: dict[str, str]
    applies: list[dict[str, Any]]           # undo stack of rating/label/tag applies
    vault: dict[int, FakePhoto]
    next_ids: dict[str, int]


def _build() -> FakeLibrary:
    photos: dict[int, FakePhoto] = {}
    n = 0

    def add(**kw: Any) -> None:
        nonlocal n
        n += 1
        kw.setdefault("file_hash", f"{n:064x}")
        photos[n] = FakePhoto(photo_id=n, **kw)

    for i in range(18):   # Tuscany, June 2019
        add(file_name=f"2019-06-{14 + i // 6:02d}-1{i:02d}000.jpg", taken=f"2019-06-{14 + i // 6:02d}T1{i % 10}:00:00",
            precision="time", place=("Italy", "Tuscany", ["Siena", "Florence", "Pienza"][i % 3]),
            latlon=(43.3 + i * 0.01, 11.3 + i * 0.01), camera="Canon EOS 80D", folder="D:/Cards/2019 Tuscany",
            date_level=1, date_score=95, rating=[0, 3, 4, 5, 0, 2][i % 6], tags={"Trips|Italy"},
            colour_label="Green" if i % 7 == 0 else None, favourite=i in (3, 9))
    for i in range(14):   # Venice, May 2022
        add(file_name=f"2022-05-0{2 + i // 7}-09{i:02d}00.heic", taken=f"2022-05-0{2 + i // 7}T09:{i:02d}:00",
            precision="time", place=("Italy", "Veneto", "Venice"), latlon=(45.43, 12.33), camera="iPhone 13",
            folder="Phone/DCIM/100APPLE", date_level=1, date_score=92, tags={"Trips|Italy|Venice"},
            red_x=i in (5, 6))
    for i in range(10):   # New Hampshire, scans with weak dates
        add(file_name=f"scan_{i:03d}.tif", taken="1987-08" if i < 6 else "1987", precision="month" if i < 6 else "year",
            place=("United States", "New Hampshire", "Conway") if i < 4 else None, latlon=None, camera=None,
            folder="E:/Scans/Lake house 1987", date_level=2 if i < 6 else 3, date_score=72 if i < 6 else 45,
            review_status="Pending", tags={"Family"})
    for i in range(5):    # no date at all
        add(file_name=f"IMG_{4100 + i}.jpg", taken=None, precision=None, place=None, latlon=None, camera=None,
            folder="F:/Old laptop/Pictures", date_level=5, date_score=12, review_status="Pending")
    add(file_name="2019-06-15-120000.mov", taken="2019-06-15T12:00:00", precision="time",
        place=("Italy", "Tuscany", "Siena"), latlon=(43.32, 11.33), camera="Canon EOS 80D",
        folder="D:/Cards/2019 Tuscany", media_kind="video", date_level=1, date_score=90)

    albums = {
        1: {"album_id": 1, "name": "Trips", "parent_id": None, "membership": "none"},
        2: {"album_id": 2, "name": "Tuscany 2019", "parent_id": 1, "membership": "hand_picked"},
        3: {"album_id": 3, "name": "Venice 2022", "parent_id": 1, "membership": "filter", "filter_id": 2},
        4: {"album_id": 4, "name": "Best of", "parent_id": None, "membership": "filter", "filter_id": 3},
    }
    saved = {
        1: {"filter_id": 1, "name": "Needs a date", "is_system": True, "query": {"version": 1}},
        2: {"filter_id": 2, "name": "Venice", "is_system": False, "query": {"version": 1}},
        3: {"filter_id": 3, "name": "Four stars and up", "is_system": False, "query": {"version": 1}},
    }
    return FakeLibrary(photos=photos, albums=albums, album_members={2: [1, 2, 3, 4, 5, 6]},
                       saved_filters=saved, colour_label_names={}, applies=[], vault={},
                       next_ids={"photo": n + 1, "album": 5, "filter": 4, "job": 1})


_library: FakeLibrary = _build()
_pristine: FakeLibrary = copy.deepcopy(_library)


def library() -> FakeLibrary:
    return _library


def lock() -> threading.RLock:
    return _lock


_reset_hooks: list = []


def on_reset(fn) -> None:  # type: ignore[no-untyped-def]
    """Register a stand-in's own reset function (for sample data it keeps itself)."""
    if fn not in _reset_hooks:
        _reset_hooks.append(fn)


def reset() -> None:
    """Put the sample library, and every stand-in's own sample data, back to its starting state."""
    global _library
    with _lock:
        _library = copy.deepcopy(_pristine)
        for fn in list(_reset_hooks):
            fn()


def summary(p: FakePhoto) -> PhotoSummary:
    taken = None
    if p.taken:
        taken = {"value": p.taken, "precision": p.precision or "day", "source": "camera" if p.camera else "folder"}
    return {
        "photo_id": p.photo_id, "file_name": p.file_name, "media_kind": p.media_kind,  # type: ignore[typeddict-item]
        "taken": taken, "rating": p.rating, "colour_label": p.colour_label,  # type: ignore[typeddict-item]
        "favourite": p.favourite, "red_x": p.red_x, "review_status": p.review_status,  # type: ignore[typeddict-item]
        "date_level": p.date_level, "stage": p.stage, "thumbnail_version": p.thumbnail_version,  # type: ignore[typeddict-item]
        "file_hash": p.file_hash,
    }


def album_shape(a: dict[str, Any]) -> Album:
    members = _library.album_members.get(a["album_id"], [])
    return {
        "album_id": a["album_id"], "name": a["name"], "parent_id": a.get("parent_id"),
        "membership": a.get("membership", "hand_picked"), "filter_id": a.get("filter_id"),
        "scope": a.get("scope", "archive" if a.get("membership") == "filter" else None),
        "group_by": a.get("group_by", []), "write_tags": a.get("write_tags", a.get("membership") == "hand_picked"),
        "is_protected": a.get("is_protected", False), "is_pinned": a.get("is_pinned", False),
        "export_enabled": a.get("export_enabled", False), "export_shape": a.get("export_shape", "one_folder"),
        "target_type": a.get("target_type"), "owner_id": 1, "photo_count": len(members),
    }


def get_photo(photo_id: int) -> FakePhoto:
    from core.contracts.errors import not_found
    p = _library.photos.get(photo_id)
    if p is None:
        raise not_found("photo", photo_id)
    return p


def next_id(kind: str) -> int:
    with _lock:
        value = _library.next_ids[kind]
        _library.next_ids[kind] = value + 1
        return value
