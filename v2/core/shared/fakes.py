"""The sample library every stand-in shares.

What: an in-memory library of 48 photos (three trips, a few undated scans,
one video), tags, albums, saved filters, flags and two people: the operator
(1, "Me") and Anna (2), whose phone took the Venice photos 19-32 (CC-004). Stand-ins read and change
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

from core.contracts.shapes import Album, IssueKind, PhotoSummary

_lock = threading.RLock()

PEOPLE_STAMP = "2026-12-01T12:00:00Z"     # when the sample people were added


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
    owner_id: int = 1                       # People.person_id (CC-004)
    title: str | None = None
    caption: str | None = None
    date_unknown: str | None = None         # a person decided the date is not known (CC-082)
    stack_id: int | None = None             # its open similar group (the similar stand-in's groups 1 and 3)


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
    people: dict[int, dict[str, Any]]       # person_id -> {person_id, name, is_operator, created}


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
            colour_label="Green" if i % 7 == 0 else None, favourite=i in (3, 9), stack_id=1 if i in (0, 1, 2) else None)
    for i in range(14):   # Venice, May 2022
        add(file_name=f"2022-05-0{2 + i // 7}-09{i:02d}00.heic", taken=f"2022-05-0{2 + i // 7}T09:{i:02d}:00",
            precision="time", place=("Italy", "Veneto", "Venice"), latlon=(45.43, 12.33), camera="iPhone 13",
            folder="Phone/DCIM/100APPLE", date_level=1, date_score=92, tags={"Trips|Italy|Venice"},
            red_x=i in (5, 6), owner_id=2, stack_id=3 if i in (0, 1, 2) else None)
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

    def rules(rule: dict[str, Any]) -> dict[str, Any]:
        """A smart album's own rules (CC-018): one rule."""
        return {"version": 1, "include_in_review": False,
                "root": {"type": "group", "negate": False, "items": [{"join": "and", "node": rule}]}}

    albums = {    # album 1 holds albums only: a hand-picked album with no photos of its own (CC-018)
        1: {"album_id": 1, "name": "Trips", "parent_id": None, "membership": "hand_picked"},
        2: {"album_id": 2, "name": "Tuscany 2019", "parent_id": 1, "membership": "hand_picked"},
        3: {"album_id": 3, "name": "Venice 2022", "parent_id": 1, "membership": "filter",
            "rules": rules({"type": "rule", "kind": "gps_area",
                            "area": {"shape": "place", "place_level": "city", "place_name": "Venice"}})},
        4: {"album_id": 4, "name": "Best of", "parent_id": None, "membership": "filter",
            "rules": rules({"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]})},
    }
    saved = {     # the operator's own saved filters are smart albums now (CC-020): only a system filter
        1: {"filter_id": 1, "name": "Needs a date", "is_system": True, "query": {"version": 1}},
    }
    photos[1].title, photos[1].caption = "Siena from the tower", "The Piazza del Campo at ten in the morning"
    people = {1: {"person_id": 1, "name": "Me", "is_operator": True, "created": PEOPLE_STAMP},
              2: {"person_id": 2, "name": "Anna", "is_operator": False, "created": PEOPLE_STAMP}}
    return FakeLibrary(photos=photos, albums=albums, album_members={2: [1, 2, 3, 4, 5, 6]},
                       saved_filters=saved, colour_label_names={}, applies=[], vault={},
                       next_ids={"photo": n + 1, "album": 5, "filter": 4, "job": 1, "person": 3}, people=people)


_library: FakeLibrary = _build()
_pristine: FakeLibrary = copy.deepcopy(_library)


def library() -> FakeLibrary:
    return _library


waiting: dict[int, dict[str, Any]] = {}
"""Photos waiting for approval: photo_id -> {"photo": FakePhoto, "session_id", "reason", "similar"}. The archive
stand-in fills it; review gives them dates, and the delete vault brings rejected ones back here (CC-088)."""
rejected: dict[int, dict[str, Any]] = {}
"""Photos rejected while waiting, as they waited, until they are brought back or erased."""


def back_to_waiting(photo_id: int) -> dict[str, bool]:
    """A rejected photo waits again as it did (CC-088): {waiting, red_x}."""
    w = rejected.pop(photo_id, None)
    if w is None:
        return {"waiting": False, "red_x": False}
    red_x = bool(w.pop("red_x"))
    w["photo"].stage, w["photo"].red_x = "queued", red_x
    waiting[photo_id] = w
    return {"waiting": True, "red_x": red_x}


def lock() -> threading.RLock:
    return _lock


_reset_hooks: list = []


def on_reset(fn) -> None:  # type: ignore[no-untyped-def]
    """Register a stand-in's own reset function (for sample data it keeps itself)."""
    if fn not in _reset_hooks:
        _reset_hooks.append(fn)


def _load_standins() -> None:
    """Import every module's stand-in, so each has registered its reset (on_reset). A stand-in registers when
    it is first imported, and some put their sample data into the shared library then (the delete vault's
    photos 9001-9003): before, a test that read that data first in a fresh process (one pytest-xdist worker)
    found none, depending only on which tests that worker had run before it."""
    import importlib
    from core import MODULES
    for name in MODULES:
        try:
            importlib.import_module(f"core.{name}.standin")
        except ModuleNotFoundError as exc:
            if exc.name != f"core.{name}.standin":
                raise


def reset() -> None:
    """Put the sample library, and every stand-in's own sample data, back to its starting state."""
    global _library
    _load_standins()
    with _lock:
        _library = copy.deepcopy(_pristine)
        for fn in list(_reset_hooks):
            fn()


def issues(p: FakePhoto) -> list[IssueKind]:
    """The sample issues of a photo: no date, a partial date, the phone's red-X copies as likely duplicates,
    and a similar stack."""
    out: list[IssueKind] = []
    if p.stack_id is not None:
        out.append("similar_stack")
    if not p.taken:
        out.append("no_date")
    elif p.precision in ("year", "month"):
        out.append("partial_date")
    if p.red_x and p.media_kind == "photo" and p.folder.startswith("Phone"):
        out.append("likely_duplicate")
    return out


def summary(p: FakePhoto) -> PhotoSummary:
    taken = None
    if p.taken:
        taken = {"value": p.taken, "precision": p.precision or "day", "source": "camera" if p.camera else "folder"}
    return {
        "photo_id": p.photo_id, "file_name": p.file_name, "media_kind": p.media_kind,  # type: ignore[typeddict-item]
        "taken": taken, "rating": p.rating, "colour_label": p.colour_label,  # type: ignore[typeddict-item]
        "favourite": p.favourite, "red_x": p.red_x, "review_status": p.review_status,  # type: ignore[typeddict-item]
        "date_level": p.date_level, "stage": p.stage, "thumbnail_version": p.thumbnail_version,  # type: ignore[typeddict-item]
        "file_hash": p.file_hash, "has_issue": bool(issues(p)), "is_edited": bool(p.edits),
        "stack_id": p.stack_id, "title": p.title, "caption": p.caption, "date_unknown": p.date_unknown,  # type: ignore[typeddict-item]
    }


def album_shape(a: dict[str, Any]) -> Album:
    members = _library.album_members.get(a["album_id"], [])
    return {
        "album_id": a["album_id"], "name": a["name"], "parent_id": a.get("parent_id"),
        "membership": a.get("membership", "hand_picked"),
        "group_by": a.get("group_by", []), "write_tags": a.get("write_tags", a.get("membership") == "hand_picked"),
        "is_protected": a.get("is_protected", False), "is_pinned": a.get("is_pinned", False),
        "export_enabled": a.get("export_enabled", False), "export_shape": a.get("export_shape", "one_folder"),
        "target_type": a.get("target_type"), "owner_id": 1, "photo_count": len(members),
        "shared_with": list(a.get("shared_with", [])),
    }


def get_photo(photo_id: int) -> FakePhoto:
    from core.contracts.errors import not_found
    p = _library.photos.get(photo_id)
    if p is None:
        raise not_found("photo", photo_id)
    return p


def get_person(person_id: int) -> dict[str, Any]:
    from core.contracts.errors import not_found
    person = _library.people.get(person_id)
    if person is None:
        raise not_found("person", person_id)
    return person


def next_id(kind: str) -> int:
    with _lock:
        value = _library.next_ids[kind]
        _library.next_ids[kind] = value + 1
        return value
