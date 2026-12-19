"""Evidence offered, never applied: the same fix for related photos, and date clues on demand
(Spec 3, Step 9: Same fix for related photos; On-demand analysis).

What: after a date decision, the photos that clearly belong with it (other undated
photos of the same original folder, photos of the same camera on the same day);
and clues looked for when asked (same tag or album, nearby by GPS, the same
original folder, other copies, earlier versions of the file).
Why: one person's correction usually applies to a whole batch, and a photo with
nothing of its own often has neighbours that know.
Outcome: groups and clues to show; nothing here changes anything.
"""
from __future__ import annotations

import json
import math
from collections import Counter
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import Page, PhotoId
from core.review import _common as c
from core.review import _query, _state
from core.shared import date_unknown, features, runtime

NEARBY_M = 1_000
"""Photos within this distance are "taken nearby"."""

_NOT_PERSON = date_unknown.person_set("COALESCE(d.date_source, '')")
"""SQL (over _DATED as d): the date is not one a person set or decided."""
_DATED = (f"SELECT f.photo_id, f.taken_local, u.date_precision, u.date_source, u.relative_path, u.file_name "
          f"FROM PhotoFields f JOIN UniquePhotos u ON u.file_hash = ({_state.CURRENT_REVISION.format(pid='f.photo_id')}) "
          f"WHERE f.taken_local IS NOT NULL AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = f.photo_id "
          f"AND COALESCE(d.is_restored, 0) = 0)")


def _exists(photo_id: Any) -> None:
    if not isinstance(photo_id, int) or isinstance(photo_id, bool):
        raise invalid("photo_id", "a photo ID is a whole number")
    if runtime.db().query_one("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (photo_id,)) is None:
        raise not_found("photo", photo_id)


def _original_folder(photo_id: int) -> str | None:
    r = runtime.db().query_one("SELECT folder_path FROM PhotoFolders WHERE photo_id = ? AND is_original = 1",
                               (photo_id,))
    return r[0] if r else None


def _date(r: Any) -> dict[str, Any] | None:
    return c.taken(r["taken_local"], r["date_precision"], r["date_source"])


def _name(r: Any) -> str:
    return (r["relative_path"] or r["file_name"] or "").rsplit("/", 1)[-1]


# -- related photos -------------------------------------------------------------------


def find_related(ctx: RequestContext, photo_id: PhotoId, cursor: str | None, page_size: int | None) -> Page[Any]:
    _exists(photo_id)
    dec = _query.last_decision(photo_id)
    new = json.loads(dec["new_value"]) if dec is not None else {}
    if new.get("kind") not in ("date", "suggestion", "evidence", "time_shift"):
        raise ServiceError(ErrorCode.CONFLICT, "the photo has no date decision yet", {"photo_id": photo_id})
    db = runtime.db()
    groups: list[dict[str, Any]] = []
    if new["kind"] == "time_shift":
        old = json.loads(dec["old_value"])
        cam = db.query_one("SELECT camera_make, camera_model FROM PhotoFields WHERE photo_id = ?", (photo_id,))
        day = (old.get("taken") or "")[:10]
        if cam is not None and cam["camera_model"] and len(day) == 10:
            ids = [r[0] for r in db.query(
                f"SELECT d.photo_id FROM ({_DATED}) d JOIN PhotoFields f ON f.photo_id = d.photo_id "
                f"WHERE d.photo_id != ? AND f.camera_model = ? AND COALESCE(f.camera_make, '') = ? "
                f"AND substr(d.taken_local, 1, 10) = ? AND NOT {_NOT_PERSON} "
                f"ORDER BY d.photo_id LIMIT ?",
                (photo_id, cam["camera_model"], cam["camera_make"] or "", day, c.MAX_RELATED))]
            if ids:
                groups.append({"kind": "same_camera_same_day", "photo_ids": ids, "date": None,
                               "shift": new.get("shift"),
                               "heading": f"{len(ids)} other photos from the {cam['camera_model']} that day"})
    else:
        folder = _original_folder(photo_id)
        if folder is not None:
            ids = [r[0] for r in db.query(
                "SELECT p.photo_id FROM PhotoFolders p LEFT JOIN PhotoFields f ON f.photo_id = p.photo_id "
                "WHERE p.folder_path = ? AND p.is_original = 1 AND p.photo_id != ? "
                "AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = p.photo_id "
                "AND COALESCE(d.is_restored, 0) = 0) "
                "AND (f.taken_local IS NULL OR (SELECT d.review_status FROM UnreliableDates d WHERE "
                "d.photo_id = p.photo_id ORDER BY d.id DESC LIMIT 1) = 'Pending') "
                "ORDER BY p.photo_id LIMIT ?", (folder, photo_id, c.MAX_RELATED))]
            if ids:
                value, precision = new["taken"], c.precision_of(new["taken"], new["precision"])
                answer = {"value": value[:10], "precision": "day"} if precision == "time" else \
                    {"value": value, "precision": precision}
                groups.append({"kind": "same_original_folder", "photo_ids": ids, "date": answer, "shift": None,
                               "heading": f"{len(ids)} other undated photos from {c.folder_name(folder)}"})
    return c.page(groups, cursor, page_size)


# -- date clues ---------------------------------------------------------------------


def find_clues(ctx: RequestContext, photo_id: PhotoId, kind: Any, cursor: str | None,
               page_size: int | None) -> Page[Any]:
    if kind not in c.CLUE_KINDS:
        raise invalid("kind", "unknown kind of clue")
    _exists(photo_id)
    if kind == "gps_nearby":
        features.require_feature(runtime.db(), "map_places")
    clues = {"tag_or_album": _by_tag_or_album, "gps_nearby": _nearby, "folder": _same_folder,
             "copies": _copies, "prior_revision": _prior}[kind](photo_id)
    return c.page(clues, cursor, page_size)


def _clue(kind: str, label: str, date: dict[str, Any] | None, photo_id: int | None,
          warning: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "label": label, "date": date, "photo_id": photo_id, "warning": warning}


def _common_date(kind: str, label: str, rows: list[Any], what: str) -> dict[str, Any] | None:
    """One clue for a tag or album: the date most of its other photos have, warned when it spans years."""
    if not rows:
        return None
    (value, precision), _ = Counter((r["taken_local"], r["date_precision"]) for r in rows).most_common(1)[0]
    first = min((r for r in rows if r["taken_local"] == value), key=lambda r: r["photo_id"])
    years = {r["taken_local"][:4] for r in rows}
    warning = f"This {what} is on photos from {len(years)} different years" if len(years) > 1 else None
    return _clue(kind, label, _date(first), first["photo_id"], warning)


def _by_tag_or_album(photo_id: int) -> list[dict[str, Any]]:
    db = runtime.db()
    out = []
    for (path,) in db.query("SELECT DISTINCT tag_path FROM PhotoTags WHERE photo_id = ? AND removed_timestamp IS NULL "
                            "ORDER BY tag_path", (photo_id,)):
        rows = db.query(f"SELECT d.* FROM ({_DATED}) d WHERE d.photo_id != ? AND d.photo_id IN (SELECT photo_id "
                        f"FROM PhotoTags WHERE tag_path = ? AND removed_timestamp IS NULL)", (photo_id, path))
        clue = _common_date("tag_or_album", f"Tagged {path.replace('|', ' › ')}", rows, "tag")
        if clue:
            out.append(clue)
    albums = db.query("SELECT id, album_name FROM Albums WHERE id IN (SELECT album_id FROM AlbumMembers WHERE "
                      "photo_id = ? UNION SELECT album_id FROM AlbumPhotos WHERE photo_id = ?) ORDER BY album_name",
                      (photo_id, photo_id))
    for album_id, name in albums:
        rows = db.query(f"SELECT d.* FROM ({_DATED}) d WHERE d.photo_id != ? AND d.photo_id IN (SELECT photo_id "
                        f"FROM AlbumMembers WHERE album_id = ? UNION SELECT photo_id FROM AlbumPhotos "
                        f"WHERE album_id = ?)", (photo_id, album_id, album_id))
        clue = _common_date("tag_or_album", f"In the album {name}", rows, "album")
        if clue:
            out.append(clue)
    return out


def _distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def _nearby(photo_id: int) -> list[dict[str, Any]]:
    db = runtime.db()
    here = db.query_one("SELECT latitude, longitude FROM PhotoGPS WHERE photo_id = ? AND status = 'approved' "
                        "AND latitude IS NOT NULL AND longitude IS NOT NULL ORDER BY id DESC LIMIT 1", (photo_id,))
    if here is None:
        return []
    lat, lon = here
    dlat = NEARBY_M / 111_000
    dlon = dlat / max(math.cos(math.radians(lat)), 0.01)
    rows = db.query(f"SELECT d.*, g.latitude, g.longitude FROM ({_DATED}) d JOIN PhotoGPS g ON g.photo_id = d.photo_id "
                    f"AND g.status = 'approved' WHERE d.photo_id != ? AND g.latitude BETWEEN ? AND ? "
                    f"AND g.longitude BETWEEN ? AND ?", (photo_id, lat - dlat, lat + dlat, lon - dlon, lon + dlon))
    found = sorted(((_distance_m((lat, lon), (r["latitude"], r["longitude"])), r) for r in rows),
                   key=lambda x: (x[0], x[1]["photo_id"]))
    return [_clue("gps_nearby", f"Same place, {round(d)} m away", _date(r), r["photo_id"])
            for d, r in found if d <= NEARBY_M]


def _same_folder(photo_id: int) -> list[dict[str, Any]]:
    folder = _original_folder(photo_id)
    if folder is None:
        return []
    rows = runtime.db().query(f"SELECT d.* FROM ({_DATED}) d JOIN PhotoFolders p ON p.photo_id = d.photo_id "
                              f"AND p.is_original = 1 WHERE p.folder_path = ? AND d.photo_id != ? "
                              f"ORDER BY d.taken_local, d.photo_id", (folder, photo_id))
    return [_clue("folder", f"Same folder: {_name(r)}", _date(r), r["photo_id"]) for r in rows]


def _copies(photo_id: int) -> list[dict[str, Any]]:
    db = runtime.db()
    out = [_clue("copies", f"Another copy: {r['source_label'] or r['family']}",
                 c.taken(r["date_value"], r["precision"], r["family"]), None)
           for r in db.query("SELECT * FROM DateEvidence WHERE photo_id = ? AND from_copy = 1 AND role = 'candidate' "
                             "ORDER BY id", (photo_id,))]
    rows = db.query(f"SELECT d.* FROM ({_DATED}) d WHERE d.photo_id != ? AND d.photo_id IN (SELECT m2.photo_id "
                    f"FROM SimilarGroupMembers m JOIN SimilarGroups g ON g.id = m.group_id AND g.kind = 'duplicate' "
                    f"JOIN SimilarGroupMembers m2 ON m2.group_id = g.id WHERE m.photo_id = ?) ORDER BY d.photo_id",
                    (photo_id, photo_id))
    out += [_clue("copies", f"Same picture: {_name(r)}", _date(r), r["photo_id"]) for r in rows]
    return out


def _prior(photo_id: int) -> list[dict[str, Any]]:
    """Earlier versions of the file, oldest first, as the archive recorded their dates."""
    rows = runtime.db().query(
        "SELECT u.create_datetime, u.date_precision, u.date_source, u.revision_timestamp, "
        "(SELECT n.revision_reason FROM UniquePhotos n WHERE n.revised_photo = u.file_hash LIMIT 1) AS replaced_by "
        "FROM UniquePhotos u WHERE u.photo_id = ? AND EXISTS (SELECT 1 FROM UniquePhotos n "
        "WHERE n.revised_photo = u.file_hash) ORDER BY u.rowid", (photo_id,))
    return [_clue("prior_revision", f"Earlier version (before {(r['replaced_by'] or 'a change').replace('_', ' ')})",
                  c.taken(r["create_datetime"], r["date_precision"], r["date_source"]), photo_id)
            for r in rows]
