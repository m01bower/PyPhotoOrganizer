"""Reading albums and their stored photos (C9's own tables).

What: album rows and the tree (parents, children, branches, paths), the names
rule, the photos stored for hand-picked albums (AlbumMembers, or AlbumPhotos
while the album exports), and the PhotoSummary and sort data of any photos.
Why: every other part of the module reads the tree and members the same way.
Outcome: plain dicts and lists; nothing here writes.

Where members live (Spec 3, How albums are stored): a hand-picked album's photos
are AlbumMembers rows, or AlbumPhotos rows while its export is on; both are
read together, so a photo is a member if either table has it. Photos in the
delete vault are never members.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import PhotoSummary
from core.shared import live, runtime

MAX_IDS = 10_000
MAX_NAME = 100
COLOURS = ("Red", "Yellow", "Green", "Blue", "Purple")
DATE_SOURCES = {"camera", "iptc", "xmp", "video", "gps", "sidecar", "filename", "folder", "neighbours", "os",
                "operator"}
CLOSED_REVIEW = (None, "Approved", "Archived")
"""Review statuses of photos no longer in Needs review: PhotoSummary.review_status is None for them."""
IN_VAULT = ("SELECT photo_id FROM DeletedFiles WHERE is_restored = 0 AND photo_id IS NOT NULL "
            f"UNION {live.PAIRED_CLIPS}")   # and a Live Photo's motion clip, which its still stands for (CC-075)


def conn() -> sqlite3.Connection:
    """This thread's connection: inside a write transaction it sees the transaction's own changes."""
    return runtime.db().connection()


def q(sql: str, args: Any = ()) -> list[sqlite3.Row]:
    return conn().execute(sql, args).fetchall()


def q1(sql: str, args: Any = ()) -> sqlite3.Row | None:
    return conn().execute(sql, args).fetchone()


def conflict(message: str, **details: Any) -> ServiceError:
    return ServiceError(ErrorCode.CONFLICT, message, details)


def chunks(ids: list[int], size: int = 900) -> list[list[int]]:
    return [ids[i:i + size] for i in range(0, len(ids), size)]


def marks(n: int) -> str:
    return ",".join("?" * n)


# --- Album rows and the tree -------------------------------------------------------------------

def row(album_id: int) -> dict[str, Any] | None:
    r = q1("SELECT * FROM Albums WHERE id = ?", (album_id,))
    return dict(r) if r is not None else None


def album(album_id: Any) -> dict[str, Any]:
    if not isinstance(album_id, int) or isinstance(album_id, bool):
        raise not_found("album", album_id)
    a = row(album_id)
    if a is None:
        raise not_found("album", album_id)
    return a


def children(parent_id: int | None) -> list[dict[str, Any]]:
    rows = q("SELECT * FROM Albums WHERE parent_id IS ? ORDER BY sort_order, id", (parent_id,))
    return [dict(r) for r in rows]


def has_children(album_id: int) -> bool:
    return q1("SELECT 1 FROM Albums WHERE parent_id = ? LIMIT 1", (album_id,)) is not None


def descendants(album_id: int) -> list[int]:
    """Every album below, parents before their children."""
    out, todo = [], [album_id]
    while todo:
        for r in q("SELECT id FROM Albums WHERE parent_id = ? ORDER BY sort_order, id", (todo.pop(0),)):
            out.append(r[0])
            todo.append(r[0])
    return out


def ancestors(album_id: int) -> list[int]:
    """The parent, its parent and so on up to the top."""
    out: list[int] = []
    r = q1("SELECT parent_id FROM Albums WHERE id = ?", (album_id,))
    while r is not None and r[0] is not None and r[0] not in out:
        out.append(r[0])
        r = q1("SELECT parent_id FROM Albums WHERE id = ?", (r[0],))
    return out


def top(album_id: int) -> int:
    chain = ancestors(album_id)
    return chain[-1] if chain else album_id


def path(album_id: int) -> list[str]:
    ids = [*reversed(ancestors(album_id)), album_id]
    names = {r[0]: r[1] for r in q(f"SELECT id, album_name FROM Albums WHERE id IN ({marks(len(ids))})", ids)}
    return [names[i] for i in ids]


def protected(album_id: int) -> bool:
    ids = [album_id, *ancestors(album_id)]
    return q1(f"SELECT 1 FROM Albums WHERE is_protected = 1 AND id IN ({marks(len(ids))})", ids) is not None


def check_not_protected(album_id: int) -> None:
    if protected(album_id):
        raise conflict("the album is protected; switch Protect off first", album_id=album_id)


def clean_name(name: Any) -> str:
    """Text, no '|', at most 100 characters (INVALID_INPUT otherwise)."""
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "an album needs a name")
    clean = name.strip()
    if "|" in clean or len(clean) > MAX_NAME:
        raise invalid("name", f"no '|' and at most {MAX_NAME} characters")
    return clean


def check_name(name: Any, other_than: int | None = None) -> str:
    """D-23: a good name that no other album has, ignoring case (CONFLICT)."""
    clean = clean_name(name)
    taken = q1("SELECT id FROM Albums WHERE casefold(album_name) = casefold(?) AND id IS NOT ?", (clean, other_than))
    if taken is not None:
        raise conflict(f"another album is already named {clean}", album_id=taken[0])
    return clean


def check_ids(photo_ids: Any) -> list[int]:
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    return list(dict.fromkeys(photo_ids))


def known_photos(ids: list[int], *, vault_too: bool = False) -> set[int]:
    out: set[int] = set()
    for part in chunks([i for i in ids if isinstance(i, int) and not isinstance(i, bool)]):
        sql = f"SELECT photo_id FROM PhotoIds WHERE photo_id IN ({marks(len(part))})"
        if not vault_too:
            sql += f" AND photo_id NOT IN ({IN_VAULT})"
        out |= {r[0] for r in q(sql, part)}
    return out


def saved_filter_exists(filter_id: Any) -> bool:
    if not isinstance(filter_id, int) or isinstance(filter_id, bool):
        return False
    return q1("SELECT 1 FROM SavedQueries WHERE id = ?", (filter_id,)) is not None


def rules(a: dict[str, Any]) -> dict[str, Any] | None:
    """A smart album's own rules (CC-018); None for a hand-picked album."""
    return json.loads(a["rules_json"]) if a.get("rules_json") else None


def shared_with(a: dict[str, Any]) -> list[int]:
    """Who can see it besides the operator (CC-019); people deleted since are left out."""
    ids = json.loads(a.get("shared_with") or "[]")
    if not ids:
        return []
    known = {r[0] for r in q(f"SELECT person_id FROM People WHERE person_id IN ({marks(len(ids))})", ids)}
    return [i for i in ids if i in known]


def group_by(a: dict[str, Any]) -> list[str]:
    return json.loads(a["group_by"]) if a.get("group_by") else []


def sort_keys(a: dict[str, Any]) -> list[dict[str, Any]]:
    return json.loads(a["sort_json"]) if a.get("sort_json") else []


# --- Stored members of hand-picked albums ----------------------------------------------------

def stored_members(album_id: int) -> list[int]:
    """A hand-picked album's photos in manual order (position, then when added)."""
    return [r[0] for r in stored_member_rows(album_id)]


def stored_member_rows(album_id: int) -> list[sqlite3.Row]:
    return q(
        "SELECT photo_id, MIN(pos) AS pos, MIN(added) AS added FROM ("
        " SELECT photo_id, position AS pos, added_timestamp AS added FROM AlbumMembers WHERE album_id = ?"
        " UNION ALL SELECT photo_id, display_order, added_timestamp FROM AlbumPhotos"
        "  WHERE album_id = ? AND photo_id IS NOT NULL)"
        f" WHERE photo_id NOT IN ({IN_VAULT}) GROUP BY photo_id ORDER BY pos IS NULL, pos, added, photo_id",
        (album_id, album_id))


def stored_count(album_id: int) -> int:
    return stored_count_of([album_id])


def stored_count_of(album_ids: list[int]) -> int:
    """Distinct photos put in these hand-picked albums, as their view shows them: not in the vault."""
    marks = ", ".join("?" for _ in album_ids)
    return q1("SELECT COUNT(DISTINCT photo_id) FROM ("
              f" SELECT photo_id FROM AlbumMembers WHERE album_id IN ({marks})"
              f" UNION ALL SELECT photo_id FROM AlbumPhotos WHERE album_id IN ({marks}) AND photo_id IS NOT NULL)"
              f" WHERE photo_id NOT IN ({IN_VAULT})", (*album_ids, *album_ids))[0]


def stored_counts(album_ids: list[int]) -> dict[int, int]:
    """stored_count of each album, in one query per 900 albums."""
    out: dict[int, int] = {}
    for chunk in chunks(album_ids):
        m = marks(len(chunk))
        out.update({r[0]: r[1] for r in q(
            "SELECT album_id, COUNT(DISTINCT photo_id) FROM ("
            f" SELECT album_id, photo_id FROM AlbumMembers WHERE album_id IN ({m})"
            f" UNION ALL SELECT album_id, photo_id FROM AlbumPhotos WHERE album_id IN ({m}) AND photo_id IS NOT NULL)"
            f" WHERE photo_id NOT IN ({IN_VAULT}) GROUP BY album_id", (*chunk, *chunk))})
    return out


def member_snapshot(album_id: int) -> list[dict[str, Any]]:
    """Every stored row of an album, as it is, so Undo can put it back."""
    out = [{"table": "AlbumMembers", **dict(r)} for r in
           q("SELECT photo_id, position, added_timestamp FROM AlbumMembers WHERE album_id = ?", (album_id,))]
    out += [{"table": "AlbumPhotos", **dict(r)} for r in
            q("SELECT photo_id, file_hash, added_timestamp, display_order, relative_album_path, copied_version "
              "FROM AlbumPhotos WHERE album_id = ?", (album_id,))]
    return out


def current_hash(photo_id: int) -> str | None:
    r = q1("SELECT file_hash FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS "
           "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) ORDER BY rowid DESC LIMIT 1",
           (photo_id,))
    return r[0] if r else None


# --- Photo summaries and sort data -------------------------------------------------------------

_PHOTO_SQL = """
SELECT i.photo_id, i.thumbnail_version, i.created_timestamp AS added,
       f.media_kind, f.taken_local,
       u.file_hash, u.relative_path, u.file_name, u.date_source, u.date_precision, u.date_level, u.date_score,
       u.file_size,
       m.rating, m.color_label,
       (SELECT folder_path FROM PhotoFolders pf WHERE pf.photo_id = i.photo_id AND pf.is_original = 1) AS folder,
       EXISTS (SELECT 1 FROM TriageActions t WHERE t.photo_id = i.photo_id AND t.action_type = 'favorite'
               AND t.unmarked_timestamp IS NULL) AS favourite,
       EXISTS (SELECT 1 FROM TriageActions t WHERE t.photo_id = i.photo_id AND t.action_type = 'delete'
               AND t.unmarked_timestamp IS NULL) AS red_x,
       (SELECT review_status FROM UnreliableDates r WHERE r.photo_id = i.photo_id ORDER BY r.id DESC LIMIT 1)
           AS review_status,
       EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = i.photo_id AND d.is_restored = 0) AS in_vault,
       s.original_filename, s.suggested_date, s.date_precision AS staged_precision, s.date_level AS staged_level,
       s.file_hash AS staged_hash, s.media_kind AS staged_kind, s.date_is_limit
FROM PhotoIds i
LEFT JOIN PhotoFields f ON f.photo_id = i.photo_id
LEFT JOIN UniquePhotos u ON u.file_hash = (
    SELECT c.file_hash FROM UniquePhotos c WHERE c.photo_id = i.photo_id AND NOT EXISTS
        (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = c.file_hash) ORDER BY c.rowid DESC LIMIT 1)
LEFT JOIN PhotoMarks m ON m.photo_id = i.photo_id
LEFT JOIN ImportStaging s ON s.id = (
    SELECT k.id FROM ImportStaging k WHERE k.photo_id = i.photo_id AND k.is_kept = 1 ORDER BY k.id DESC LIMIT 1)
"""


def photo_rows(ids: list[int]) -> dict[int, sqlite3.Row]:
    out: dict[int, sqlite3.Row] = {}
    for part in chunks(ids):
        for r in q(f"{_PHOTO_SQL} WHERE i.photo_id IN ({marks(len(part))})", part):
            out[r["photo_id"]] = r
    return out


def _precision(value: str) -> str:
    return "time" if "T" in value else {4: "year", 7: "month"}.get(len(value), "day")


def summary(r: sqlite3.Row) -> PhotoSummary:
    archived = r["file_hash"] is not None
    taken = None
    if r["taken_local"]:
        taken = {"value": r["taken_local"], "precision": r["date_precision"] or _precision(r["taken_local"]),
                 "source": r["date_source"] if r["date_source"] in DATE_SOURCES else "camera"}
    elif not archived and r["suggested_date"]:
        taken = {"value": r["suggested_date"], "precision": r["staged_precision"] or _precision(r["suggested_date"]),
                 "source": "camera", "is_limit": bool(r["date_is_limit"])}
    name = (r["relative_path"] or r["file_name"] or "").replace("\\", "/").rsplit("/", 1)[-1] if archived \
        else (r["original_filename"] or "")
    return {  # type: ignore[typeddict-item]
        "photo_id": r["photo_id"], "file_name": name,
        "media_kind": r["media_kind"] or r["staged_kind"] or "photo", "taken": taken,
        "rating": r["rating"] or 0, "colour_label": r["color_label"], "favourite": bool(r["favourite"]),
        "red_x": bool(r["red_x"]),
        "review_status": None if r["review_status"] in CLOSED_REVIEW else r["review_status"],
        "date_level": r["date_level"] if archived else r["staged_level"],
        "stage": "in_vault" if r["in_vault"] else "archived" if archived else "queued",
        "thumbnail_version": r["thumbnail_version"], "file_hash": r["file_hash"] or r["staged_hash"] or "",
    }


def summaries(ids: list[int]) -> list[PhotoSummary]:
    rows = photo_rows(ids)
    return live.decorate(runtime.db().connection(), [summary(rows[i]) for i in ids if i in rows])


_SORT_VALUE = {
    "date_taken": lambda r: r["taken_local"],
    "date_added": lambda r: r["added"],
    "file_name": lambda r: ((r["relative_path"] or r["file_name"] or r["original_filename"] or "")
                            .replace("\\", "/").rsplit("/", 1)[-1].lower()),
    "rating": lambda r: r["rating"] or 0,
    "colour_label": lambda r: COLOURS.index(r["color_label"]) if r["color_label"] in COLOURS else None,
    "date_score": lambda r: r["date_score"],
    "file_size": lambda r: r["file_size"],
    "original_folder": lambda r: (r["folder"] or "").lower() or None,
}


def sort_ids(ids: list[int], keys: list[dict[str, Any]]) -> list[int]:
    """Stable sort by the keys, each ascending or descending; a missing value goes last either way."""
    rows = photo_rows(ids)
    out = [i for i in ids if i in rows]
    for key in reversed(keys):
        get = _SORT_VALUE[key["field"]]
        have = [i for i in out if get(rows[i]) is not None]
        have.sort(key=lambda i: get(rows[i]), reverse=bool(key.get("descending")))
        out = have + [i for i in out if get(rows[i]) is None]
    return out
