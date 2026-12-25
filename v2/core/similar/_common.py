"""What every L4 function shares: the feature check, settings, paging, the library's
perceptual hashes and a photo's grid cell.

A photo's hash is that of its current revision (the UniquePhotos row no other row revises).
Photos in the delete vault are left out of every search and grouping.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, get_args

from core.contracts.errors import invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import DateSource, Page, PhotoId, PhotoSummary
from core.shared import live, runtime
from core.shared.features import require_feature

_DATE_SOURCES = set(get_args(DateSource))
_CLOSED_REVIEW = ("Approved", "Archived")       # no longer in Needs review

CURRENT = "NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash)"
# Left out of similar photos: in the delete vault, or a Live Photo's motion clip (its still stands for it, CC-075).
IN_VAULT = ("(EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = u.photo_id AND COALESCE(d.is_restored, 0) = 0) "
            f"OR u.photo_id IN ({live.PAIRED_CLIPS}))")
# A stack member (SimilarGroupMembers m) that is in the delete vault: not one of the stack's photos (CC-046).
MEMBER_VAULTED = ("EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = m.photo_id "
                  "AND COALESCE(d.is_restored, 0) = 0)")
# The photos the grid flags as stacked (PhotoIssues 'similar_stack'): the members still in the archive
# of the open similar groups that hold at least two of them (CC-046).
STACKED = ("SELECT m.photo_id FROM SimilarGroupMembers m WHERE NOT " + MEMBER_VAULTED + " AND m.group_id IN ("
           "SELECT g.id FROM SimilarGroups g JOIN SimilarGroupMembers m ON m.group_id = g.id "
           "WHERE g.kind = 'similar' AND g.status = 'open' AND NOT " + MEMBER_VAULTED + " "
           "GROUP BY g.id HAVING COUNT(*) >= 2)")


def on() -> None:
    require_feature(runtime.db(), "similar_photos")


def settings_row(conn: sqlite3.Connection | None = None) -> sqlite3.Row:
    sql = "SELECT similar_on_import, similar_time_window, similar_threshold FROM DatabaseMetadata WHERE id = 1"
    return conn.execute(sql).fetchone() if conn is not None else runtime.db().query_one(sql)


def when(text: object) -> datetime | None:
    """A taken time to the second ('2019-06-14T10:00:00', '2019-06-14 10:00:00', '2019:06:14 10:00:00');
    None for a date without a time, which no time window can hold."""
    s = str(text or "").strip()[:19]
    if len(s) < 19:
        return None
    try:
        return datetime.fromisoformat(s[:10].replace(":", "-") + "T" + s[11:])
    except ValueError:
        return None


# A photo with a date but no time of day is compared only with the photos of the same day, by look
# alone, and only as a near copy: at most this many bits apart, or the How alike setting when that
# is stricter (Spec 3, Similar photos; CC-100).
DATE_ONLY_BITS = 6


def date_only_bits(threshold: int) -> int:
    return min(int(threshold), DATE_ONLY_BITS)


def day_of(text: object) -> str | None:
    """The day ('2017-05-05') of a taken date that has a day, with or without a time; None otherwise."""
    s = str(text or "").strip()[:10].replace(":", "-")
    if len(s) < 10:
        return None
    try:
        return date.fromisoformat(s).isoformat()
    except ValueError:
        return None


@dataclass
class Shot:
    photo_id: int
    phash: int
    taken: datetime | None
    root_id: int | None
    relative_path: str | None
    day: str | None = None       # the day it was taken; set for timed and date-only shots alike

    @property
    def date_only(self) -> bool:
        return self.taken is None and self.day is not None


def library_shots(conn: sqlite3.Connection, where: str = "", params: tuple[Any, ...] = ()) -> list[Shot]:
    """Every live archived photo with a perceptual hash, one per photo (its current revision)."""
    rows = conn.execute(
        f"SELECT u.photo_id, u.perceptual_hash, u.create_datetime, u.root_id, u.relative_path FROM UniquePhotos u "
        f"WHERE u.perceptual_hash IS NOT NULL AND {CURRENT} AND NOT {IN_VAULT} {where} "
        f"ORDER BY u.photo_id, u.rowid DESC", params).fetchall()
    out: dict[int, Shot] = {}
    for r in rows:
        if r[0] not in out:
            out[r[0]] = Shot(r[0], r[1], when(r[2]), r[3], r[4], day_of(r[2]))
    return list(out.values())


def page(items: list[Any], key: Callable[[Any], list[Any]], cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    """One page of items already sorted by key; the cursor holds the last key sent (keyset paging)."""
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    start = 0
    if pos is not None:
        if not isinstance(pos.get("k"), list):
            raise invalid("cursor", "this cursor is not from this list")
        last = pos["k"]
        start = next((i for i, it in enumerate(items) if key(it) > last), len(items))
    chunk = items[start:start + size]
    more = start + size < len(items)
    return {"items": chunk, "next_cursor": encode_cursor({"k": key(chunk[-1])}) if more and chunk else "",
            "total": len(items)}


def summary(conn: sqlite3.Connection, pid: PhotoId) -> PhotoSummary:
    """A photo's grid cell: archived (its current revision), in the vault, or waiting in staging."""
    cur = conn.execute(f"SELECT * FROM UniquePhotos u WHERE u.photo_id = ? AND {CURRENT} "
                       f"ORDER BY u.rowid DESC LIMIT 1", (pid,)).fetchone()
    staged = None if cur is not None else conn.execute(
        "SELECT original_filename, media_kind, suggested_date, date_precision, date_level, file_hash, date_is_limit "
        "FROM ImportStaging WHERE photo_id = ? ORDER BY is_kept DESC, id DESC LIMIT 1", (pid,)).fetchone()
    f = conn.execute("SELECT media_kind, taken_local, taken_utc_offset FROM PhotoFields WHERE photo_id = ?",
                     (pid,)).fetchone()
    marks = conn.execute("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (pid,)).fetchone()
    flags = {r[0] for r in conn.execute("SELECT action_type FROM TriageActions WHERE photo_id = ? "
                                        "AND unmarked_timestamp IS NULL", (pid,))}
    review = conn.execute("SELECT review_status FROM UnreliableDates WHERE photo_id = ? ORDER BY id DESC LIMIT 1",
                          (pid,)).fetchone()
    vault = conn.execute("SELECT 1 FROM DeletedFiles WHERE photo_id = ? AND COALESCE(is_restored, 0) = 0",
                         (pid,)).fetchone()
    version = conn.execute("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,)).fetchone()
    taken: dict[str, Any] | None = None
    if f is not None and f["taken_local"]:
        value = f["taken_local"]
        precision = (cur["date_precision"] if cur is not None else None) or _precision(value)
        source = cur["date_source"] if cur is not None and cur["date_source"] in _DATE_SOURCES else "camera"
        taken = {"value": value, "precision": precision, "source": source}
        if f["taken_utc_offset"]:
            taken["utc_offset"] = f["taken_utc_offset"]
    elif staged is not None and staged["suggested_date"]:
        taken = {"value": staged["suggested_date"],
                 "precision": staged["date_precision"] or _precision(staged["suggested_date"]),
                 "source": "camera", "is_limit": bool(staged["date_is_limit"])}
    if cur is not None:
        name = (cur["relative_path"] or cur["file_name"] or "").replace("\\", "/").rsplit("/", 1)[-1]
    else:
        name = staged["original_filename"] if staged is not None else ""
    kind = (f["media_kind"] if f is not None else None) or (staged["media_kind"] if staged is not None else None)
    return {  # type: ignore[typeddict-item]
        "photo_id": pid, "file_name": name, "media_kind": kind or "photo", "taken": taken,
        "rating": marks["rating"] if marks else 0, "colour_label": marks["color_label"] if marks else None,
        "favourite": "favorite" in flags, "red_x": "delete" in flags,
        "review_status": review[0] if review and review[0] not in _CLOSED_REVIEW else None,
        "date_level": cur["date_level"] if cur is not None else (staged["date_level"] if staged is not None else None),
        "stage": "in_vault" if vault else "archived" if cur is not None else "queued",
        "thumbnail_version": version[0] if version else 1,
        "file_hash": (cur["file_hash"] if cur is not None else staged["file_hash"] if staged is not None else "") or "",
    }


def _precision(value: str) -> str:
    return "time" if "T" in value or " " in value else {4: "year", 7: "month"}.get(len(value), "day")


def facts(conn: sqlite3.Connection, pid: PhotoId) -> dict[str, Any]:
    """What the Similar photos window shows under a photo: a time of day or not, the camera, the approved place."""
    f = conn.execute("SELECT taken_local, camera_make, camera_model FROM PhotoFields WHERE photo_id = ?",
                     (pid,)).fetchone()
    g = conn.execute("SELECT city, region, country FROM PhotoGPS WHERE photo_id = ? AND status = 'approved'",
                     (pid,)).fetchone()
    taken = f["taken_local"] if f is not None else None
    if not taken:
        u = conn.execute(f"SELECT create_datetime FROM UniquePhotos u WHERE u.photo_id = ? AND {CURRENT} "
                         f"ORDER BY u.rowid DESC LIMIT 1", (pid,)).fetchone()
        taken = u[0] if u is not None else None
    make = ((f["camera_make"] if f is not None else None) or "").strip()
    model = ((f["camera_model"] if f is not None else None) or "").strip()
    camera = model if make and model.lower().startswith(make.lower()) else " ".join(v for v in (make, model) if v)
    place = ", ".join(dict.fromkeys(v.strip() for v in (g if g is not None else ()) if v and v.strip())) or None
    return {"has_time": when(taken) is not None, "camera": camera or None, "place": place}
