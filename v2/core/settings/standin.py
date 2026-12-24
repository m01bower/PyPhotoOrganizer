"""L8 stand-in: features and archive settings kept in the test database's
DatabaseMetadata row, so every other module's feature check
(core.shared.features) sees the switches; people kept in the shared sample
library (fakes: 1 Me, the operator, and 2 Anna). Writes no audit rows.
"""
from __future__ import annotations

import json
import re
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import Feature, Person, PersonId
from core.db.connection import utc_now
from core.settings.service import ArchiveSettings, ArchiveSettingsChange, FeatureInfo
from core.shared import fakes, runtime
from core.shared.features import ALL_FEATURES

NAMES: dict[str, tuple[str, str | None]] = {
    "review_before_archive": ("Wait for my approval", None),
    "date_names": ("Date-based file names", None),
    "similar_photos": ("Similar photos", None),
    "map_places": ("Map and places", None),
    "holidays": ("Holidays", None),
    "ratings_labels": ("Ratings and colour labels", None),
    "tags": ("Tags", None),
    "underwater_fix": ("Underwater fix", "Downloads a 100 MB depth model the first time it is used"),
    "write_into_files": ("Write changes into files", None),
    "google_photos_export": ("Google Photos export", "Needs a Google account under Accounts"),
}
CORE_PARTS = {"import", "duplicate_detection", "date_review", "archive", "albums", "delete_vault",
              "sidecar_conflict_check", "metadata_merge"}
BOOLS = ("map_download_detail", "map_online_detail", "rotate_pixels", "new_album_export_default")
INTS = {"neighbour_window_minutes": (60, 1440), "neighbour_distance_m": (20, 1000)}
PLACEHOLDERS = {"YYYY", "MM", "DD", "year", "month", "day", "month_name", "month_sname", "day_name", "day_sname"}


def _enabled() -> list[str]:
    row = runtime.db().query_one("SELECT enabled_features FROM DatabaseMetadata WHERE id = 1")
    return json.loads(row[0])


def get_features(ctx: RequestContext) -> list[FeatureInfo]:
    on = set(_enabled())
    return [{"feature": f, "on": f in on, "name": NAMES[f][0], "note": NAMES[f][1]}  # type: ignore[typeddict-item]
            for f in ALL_FEATURES]


def set_feature(ctx: RequestContext, feature: Feature, on: bool) -> list[FeatureInfo]:
    if feature in CORE_PARTS:
        raise invalid("feature", f"{feature} is a core part and is always on")
    if feature not in ALL_FEATURES:
        raise invalid("feature", f"unknown feature {feature}")
    if not isinstance(on, bool):
        raise invalid("on", "must be true or false")
    enabled = _enabled()
    if (feature in enabled) != on:
        enabled = [f for f in ALL_FEATURES if (f in enabled and f != feature) or (f == feature and on)]
        sets, args = "enabled_features = ?", [json.dumps(enabled)]
        if feature == "review_before_archive":
            sets += ", auto_approve_level = ?"
            args.append(0 if on else 5)
        runtime.db().write(lambda c: c.execute(f"UPDATE DatabaseMetadata SET {sets} WHERE id = 1", args))
    return get_features(ctx)


def get_archive_settings(ctx: RequestContext) -> ArchiveSettings:
    row = runtime.db().query_one(
        "SELECT organization_template, map_download_detail, map_online_detail, neighbour_window_minutes, "
        "neighbour_distance_m, rotate_pixels, new_album_export_default, album_copies_mode "
        "FROM DatabaseMetadata WHERE id = 1")
    out: dict[str, Any] = dict(row)
    for k in BOOLS:
        out[k] = bool(out[k])
    return out  # type: ignore[return-value]


def _check_template(t: Any) -> None:
    if not isinstance(t, str) or not t.strip():
        raise invalid("organization_template", "a template is needed")
    names = set(re.findall(r"\{([^}]*)\}", t))
    if not names <= PLACEHOLDERS:
        raise invalid("organization_template", f"unknown placeholder {sorted(names - PLACEHOLDERS)[0]}")
    if not names & {"YYYY", "year"}:
        raise invalid("organization_template", "the template must start from the year")
    if t.startswith("/") or re.match(r"^[A-Za-z]:", t) or ".." in t.split("/"):
        raise invalid("organization_template", "the template must be a relative folder pattern")


def update_archive_settings(ctx: RequestContext, changes: ArchiveSettingsChange) -> ArchiveSettings:
    if not isinstance(changes, dict):
        raise invalid("changes", "must be a dictionary")
    allowed = set(ArchiveSettings.__annotations__)
    for key, value in changes.items():
        if key not in allowed:
            raise invalid(key, "unknown setting")
        if key in BOOLS and not isinstance(value, bool):
            raise invalid(key, "must be true or false")
        if key in INTS:
            lo, hi = INTS[key]
            if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
                raise invalid(key, f"must be {lo} to {hi}")
        if key == "album_copies_mode" and value not in ("live", "snapshot"):
            raise invalid(key, "must be live or snapshot")
        if key == "organization_template":
            _check_template(value)
    current = get_archive_settings(ctx)
    diff = {k: v for k, v in changes.items() if current[k] != v}  # type: ignore[literal-required]
    if diff:
        sets = ", ".join(f"{k} = ?" for k in diff)
        args = [int(v) if isinstance(v, bool) else v for v in diff.values()]
        runtime.db().write(lambda c: c.execute(f"UPDATE DatabaseMetadata SET {sets} WHERE id = 1", args))
    return get_archive_settings(ctx)


def _person(p: dict[str, Any]) -> Person:
    return {"person_id": p["person_id"], "name": p["name"], "is_operator": p["is_operator"], "created": p["created"]}


def list_people(ctx: RequestContext) -> list[Person]:
    people = fakes.library().people.values()
    return [_person(p) for p in sorted(people, key=lambda p: (not p["is_operator"], p["name"].lower(), p["person_id"]))]


def _check_name(name: str, person_id: int | None) -> str:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "a person needs a name")
    if len(name.strip()) > 100:
        raise invalid("name", "at most 100 characters")
    for p in fakes.library().people.values():
        if p["name"].lower() == name.strip().lower() and p["person_id"] != person_id:
            raise ServiceError(ErrorCode.CONFLICT, "someone already has that name", {"person_id": p["person_id"]})
    return name.strip()


def add_person(ctx: RequestContext, name: str) -> Person:
    with fakes.lock():
        clean = _check_name(name, None)
        pid = fakes.next_id("person")
        fakes.library().people[pid] = {"person_id": pid, "name": clean, "is_operator": False, "created": utc_now()}
        return _person(fakes.library().people[pid])


def update_person(ctx: RequestContext, person_id: PersonId, name: str) -> Person:
    with fakes.lock():
        p = fakes.get_person(person_id)
        p["name"] = _check_name(name, person_id)
        return _person(p)


_removed: dict[int, dict[str, Any]] = {}       # person_id -> what remove_person moved (CC-097)
fakes.on_reset(_removed.clear)


def _sources() -> dict[Any, dict[str, Any]]:
    """The stand-in keeps no import sources of its own; the real module moves them (modules meet only through service)."""
    return {}


def get_person_use(ctx: RequestContext, person_id: PersonId) -> dict[str, Any]:
    fakes.get_person(person_id)
    lib = fakes.library()
    return {"person_id": person_id, "photos": sum(1 for p in lib.photos.values() if p.owner_id == person_id),
            "sources": sum(1 for s in _sources().values() if s.get("owner_id") == person_id),
            "shared_albums": sum(1 for a in lib.albums.values() if person_id in a.get("shared_with", []))}


def remove_person(ctx: RequestContext, person_id: PersonId, photos_to: PersonId | None = None) -> dict[str, Any]:
    with fakes.lock():
        p = fakes.get_person(person_id)
        if p["is_operator"]:
            raise ServiceError(ErrorCode.CONFLICT, "the library owner cannot be removed", {"person_id": person_id})
        lib = fakes.library()
        to = photos_to if photos_to is not None else next(q["person_id"] for q in lib.people.values() if q["is_operator"])
        if to == person_id:
            raise invalid("photos_to", "choose someone else to have their photos")
        fakes.get_person(to)
        photos = [ph.photo_id for ph in lib.photos.values() if ph.owner_id == person_id]
        sources = [k for k, s in _sources().items() if s.get("owner_id") == person_id]
        for pid in photos:
            lib.photos[pid].owner_id = to
        for k in sources:
            _sources()[k]["owner_id"] = to
        del lib.people[person_id]
        _removed[person_id] = {"person": dict(p), "to": to, "photos": photos, "sources": sources}
        return {"person": _person(p), "photos_to": to, "photos_moved": len(photos), "sources_moved": len(sources),
                "change_id": len(_removed)}


def restore_person(ctx: RequestContext, person_id: PersonId) -> Person:
    with fakes.lock():
        lib = fakes.library()
        if person_id in lib.people:
            raise ServiceError(ErrorCode.CONFLICT, "that person is not removed", {"person_id": person_id})
        kept = _removed.pop(person_id, None)
        if kept is None:
            raise not_found("person", person_id)
        try:
            _check_name(kept["person"]["name"], None)
        except ServiceError:
            _removed[person_id] = kept
            raise
        lib.people[person_id] = kept["person"]
        for pid in kept["photos"]:
            if pid in lib.photos and lib.photos[pid].owner_id == kept["to"]:
                lib.photos[pid].owner_id = person_id
        for k in kept["sources"]:
            if k in _sources() and _sources()[k].get("owner_id") == kept["to"]:
                _sources()[k]["owner_id"] = person_id
        return _person(lib.people[person_id])


def get_key_bindings(ctx: RequestContext) -> dict[str, str]:
    from core.settings import _keys
    return _keys.read(runtime.db().connection())


def set_key_bindings(ctx: RequestContext, bindings: dict[str, str]) -> dict[str, str]:
    from core.settings import _keys
    new = _keys.check(bindings)
    row = runtime.db().query_one("SELECT photo_review_state FROM DatabaseMetadata WHERE id = 1")
    state = json.loads(row[0] or "{}")
    state[_keys.FIELD] = new
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET photo_review_state = ? WHERE id = 1",
                                           (json.dumps(state),)))
    return new


def get_screen_choices(ctx: RequestContext) -> dict[str, str]:
    from core.settings import _screens
    return _screens.get(ctx)


def update_screen_choices(ctx: RequestContext, changes: dict[str, str | None]) -> dict[str, str]:
    from core.settings import _screens
    return _screens.update(ctx, changes)
