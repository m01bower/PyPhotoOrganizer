"""Stars, colour label, tags and favourite already in a photo's files, kept as its own at import.

What: record() gives a photo the stars, colour label, tags and favourite its kept copy, its sidecars and
its other copies hold, as the merge settled them (origin "imported"); catch_up() does it at engine start for
photos imported before this was recorded; lost_marks() names the photos whose stars or label an earlier
version's write took out of their file.
Why: Spec 3 (ratings and keywords: "At import: ratings, labels and keywords already in files or sidecars
are read at step 2 and stored with origin imported"). Without these rows the Tags list, the panel and
every filter say None although the file holds them.
Outcome: PhotoTags, PhotoMarks and TriageActions rows, detail by detail (CC-089): what a person gave or took
off is never changed, and what nobody touched is filled in also when the photo has another mark. A value the
kept file itself holds is already in the file; one from a sidecar or another copy waits to be written into it
(written_to_file 0). A value an earlier write took out of the file is not put back on its own: lost_marks().
"""
from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from typing import Any

from core.contracts.errors import ServiceError
from core.db.connection import utc_now
from core.merge import _details, _fields
from core.shared import exiftool, file_values, storage

_log = logging.getLogger(__name__)

CATCH_UP_BATCH = 100
_WROTE_MARKS = ("rating", "colour_label", "tags", "albums")
"""Kinds of a file write that set stars, label or tags."""


def _label(details: dict[str, Any]) -> str | None:
    return file_values.label_of(details.get("other", {}).get("Label"))


def _marks(conn: sqlite3.Connection, pid: int, own: dict[str, Any], merged: dict[str, Any], now: str,
           in_file: dict[str, Any] | None) -> list[str]:
    """Stars and label, each on its own: given when the photo has none and nobody decided so.
    in_file: what the file holds now, when an earlier write touched its stars or label (None: as imported).
    Returns what was given."""
    row = conn.execute("SELECT rating, color_label, written_to_file FROM PhotoMarks WHERE photo_id = ?", (pid,)).fetchone()
    give: dict[str, Any] = {}
    for field, column, value, was in (
            ("rating", "rating", min(int(merged.get("rating") or 0), 5), own.get("rating")),
            ("colour_label", "color_label", _label(merged), _label(own))):
        if not value or (row is not None and row[column]) or file_values.decision(conn, pid, field) == "decided":
            continue
        if row is not None and file_values.history_purged(conn, pid):
            continue                                    # emptied by a person, as far as anyone can tell
        if in_file is not None and was and not in_file[field]:
            continue                                    # an earlier write took it out of the file: lost_marks()
        give[column] = value
    if not give:
        return []
    holds = in_file if in_file is not None else {"rating": own.get("rating"), "colour_label": _label(own)}
    same = all((holds["rating"] or 0) == v if c == "rating" else holds["colour_label"] == v for c, v in give.items())
    if row is None:
        conn.execute("INSERT INTO PhotoMarks (photo_id, rating, color_label, origin, changed_timestamp, "
                     "written_to_file) VALUES (?, ?, ?, 'imported', ?, ?)",
                     (pid, give.get("rating", 0), give.get("color_label"), now, int(same)))
    else:
        conn.execute(f"UPDATE PhotoMarks SET {', '.join(f'{c} = ?' for c in give)}, changed_timestamp = ?, "
                     "written_to_file = written_to_file AND ? WHERE photo_id = ?", (*give.values(), now, int(same), pid))
    return [{"rating": "stars", "color_label": "labels"}[c] for c in give]


def _tags(conn: sqlite3.Connection, pid: int, own: dict[str, Any], merged: dict[str, Any], now: str,
          in_file: dict[str, Any] | None, earlier: bool) -> list[str]:
    tags = merged.get("tags") or []
    if not tags or conn.execute("SELECT 1 FROM PhotoTags WHERE photo_id = ? AND origin = 'imported' LIMIT 1",
                                (pid,)).fetchone() is not None:
        return []
    there = {r[0].casefold() for r in conn.execute("SELECT tag_path FROM PhotoTags WHERE photo_id = ?", (pid,))}
    new = [p for p in tags if p.casefold() not in there]         # a tag a person took off leaves its row: it stays off
    had = {t.casefold() for t in own.get("tags") or []}
    if earlier:
        # A photo filed before: a tag its file holds is in the file, so no file is written again for it.
        holds = had if in_file is None else {t.casefold() for t in in_file["tags"]}
        new = [p for p in new if p.casefold() in holds or p.casefold() not in had]      # else lost to an earlier write
        flags = [int(p.casefold() in holds) for p in new]
    else:
        # already in the file as the app writes them: flat words the kept file holds (a nested tag is written
        # again, so its words are in every field other programs read)
        flags = [int(not there and sorted(tags) == sorted(own.get("tags") or []) and not any("|" in p for p in tags))
                 ] * len(new)
    conn.executemany("INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, added_timestamp, written_to_file) "
                     "VALUES (?, ?, ?, 'imported', ?, ?)",
                     [(pid, p.split("|")[-1], p, now, f) for p, f in zip(new, flags)])
    return ["tags"] if new else []


def record(conn: sqlite3.Connection, pid: int, own: dict[str, Any], merged: dict[str, Any], *,
           in_file: dict[str, Any] | None = None, earlier: bool = False) -> list[str]:
    """Write what the photo does not have yet. own: what the kept file itself held at import; merged: the settled
    values; earlier: the photo was filed before (catch_up); in_file: what its file holds now, when known.
    Returns what was given ("stars", "labels", "tags", "favourites")."""
    now = utc_now()
    given = _tags(conn, pid, own, merged, now, in_file, earlier) + _marks(conn, pid, own, merged, now, in_file)
    if merged.get("favourite") and conn.execute(
            "SELECT 1 FROM TriageActions WHERE photo_id = ? AND action_type = 'favorite' LIMIT 1",
            (pid,)).fetchone() is None:
        cur = _details.current_revision(conn, pid)     # None: filing gives the waiting mark its file (CC-004)
        conn.execute("INSERT INTO TriageActions (file_hash, action_type, marked_timestamp, photo_id, origin) "
                     "VALUES (?, 'favorite', ?, ?, 'imported')", (cur["file_hash"] if cur is not None else None, now, pid))
        given.append("favourites")
    return given


def candidates(conn: sqlite3.Connection) -> list[int]:
    """Photos whose files or sidecars held tags, stars, a label or a favourite at import that the library does
    not have: no tag of the file, an empty star or label, no favourite. Whether a person emptied it is asked
    photo by photo (record); photos an earlier catch-up has been through are left out."""
    out: set[int] = set()
    mark = "SELECT 1 FROM PhotoMarks m WHERE m.photo_id = s.photo_id AND "
    for names, missing in (
            (_fields._TAG_TAGS, "SELECT 1 FROM PhotoTags t WHERE t.photo_id = s.photo_id AND t.origin = 'imported'"),
            (("Rating",), mark + "m.rating > 0"), (("Label",), mark + "m.color_label IS NOT NULL"),
            (_fields._FAVOURITE_TAGS, "SELECT 1 FROM TriageActions a WHERE a.photo_id = s.photo_id "
                                      "AND a.action_type = 'favorite'")):
        out |= {r[0] for r in conn.execute(
            "SELECT DISTINCT s.photo_id FROM MetadataEvidence e JOIN ImportStaging s ON s.id = e.staging_id "
            f"WHERE e.tag_name IN ({','.join('?' * len(names))}) AND e.value IS NOT NULL AND e.value NOT IN ('', '0') "
            "AND s.photo_id IS NOT NULL AND s.status IN ('Archived', 'Queued', 'NotKept') "
            "AND EXISTS (SELECT 1 FROM PhotoFields f WHERE f.photo_id = s.photo_id) "
            f"AND NOT EXISTS ({missing})", names)}
    return sorted(out - _looked_at(conn))


def _looked_at(conn: sqlite3.Connection) -> set[int]:
    """Photos an earlier catch-up has been through (their answer does not change)."""
    out: set[int] = set()
    for r in conn.execute("SELECT checkpoint FROM Jobs WHERE type = 'prepare_library' AND checkpoint IS NOT NULL"):
        out.update(json.loads(r[0]).get("looked", []))
    return out


def _wrote(conn: sqlite3.Connection, pid: int, kinds: tuple[str, ...] = _WROTE_MARKS) -> str | None:
    """When a write into the photo's file last set any of these, or None."""
    when = None
    for r in conn.execute("SELECT new_value, changed_timestamp FROM ChangeLog WHERE target_type = 'photo' AND "
                          "target_id = ? AND field = 'written_to_file' ORDER BY id", (str(pid),)):
        if set(json.loads(r[0] or "{}").get("kinds", [])) & set(kinds):
            when = r[1]
    return when


def _files_now(pids: list[int]) -> dict[int, dict[str, Any]]:
    """What these photos' archive files hold now (read only). A file that cannot be read is left out."""
    from core.shared import runtime
    db = runtime.db()
    conn, paths = db.connection(), {}
    for pid in pids:
        cur = _details.current_revision(conn, pid)
        if cur is None or cur["relative_path"] is None:
            continue
        try:
            path = storage.resolve(db, cur["root_id"], cur["relative_path"])
        except ServiceError:
            continue                                    # a disk not connected here: a later start asks again
        if path.is_file():
            paths[pid] = path
    out = {}
    for pid, tags in zip(paths, exiftool.read_tags(list(paths.values()))):
        if "Error" in tags:
            continue
        rows = []
        for key, value in tags.items():
            group, _, name = key.rpartition(":")
            rows.append((group, name, json.dumps(value) if isinstance(value, list) else str(value)))
        d = _fields.details_from_tags(rows)
        raw = {(g, n): v for g, n, v in rows}
        out[pid] = {"rating": d["rating"], "colour_label": _label(d), "tags": d["tags"],
                    "raw_rating": file_values.first(raw, "Rating"), "raw_colour_label": file_values.first(raw, "Label")}
    return out


def _settled(conn: sqlite3.Connection, pid: int) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(what the kept file held at import, what the import settled on)."""
    kept = _details.kept_copy(conn, pid)
    if kept is None:
        return None
    own, merged = _details.copy_details(conn, kept["id"]), _details.copy_details(conn, kept["id"])
    latest = _details.latest_resolutions(conn, pid)
    merged.update({k: latest[k] for k in ("tags", "rating", "favourite") if k in latest})
    if "other:Label" in latest:
        merged["other"]["Label"] = latest["other:Label"]
    return own, merged


def catch_up(ids: list[int] | None = None, step: Callable[[int, int, dict[str, Any]], bool] | None = None,
             so_far: dict[str, Any] | None = None) -> dict[str, Any]:
    """At engine start: photos imported before this was recorded get their own stars, label, tags and favourite
    from what the import read. Only a photo whose stars, label or tags an earlier write set has its file read.

    step(done, total, result) is called after each batch and stops the work when it returns False; what is
    done is kept, so the next call goes on. Returns the photos given something, how many got what, and
    "looked": the photos that need not be looked at again."""
    from core.shared import runtime
    db = runtime.db()
    ids = candidates(db.connection()) if ids is None else ids
    out: dict[str, Any] = {"photos": 0, "stars": 0, "labels": 0, "tags": 0, "favourites": 0, "looked": [],
                           **(so_far or {})}
    for start in range(0, len(ids), CATCH_UP_BATCH):
        batch = ids[start:start + CATCH_UP_BATCH]
        look = [p for p in batch if _wrote(db.connection(), p)]
        now = _files_now(look)

        def write(conn: sqlite3.Connection) -> tuple[list[list[str]], list[int]]:
            given, looked = [], []
            for pid in batch:
                if pid in look and pid not in now:
                    continue                            # its file could not be read: asked again next time
                found = _settled(conn, pid)
                got = record(conn, pid, *found, in_file=now.get(pid), earlier=True) if found else []
                looked.append(pid)
                if got:
                    given.append(got)
            return given, looked
        given, looked = db.write(write)
        out["photos"] += len(given)
        for got in given:
            for what in got:
                out[what] += 1
        out["looked"] = [*out["looked"], *looked]
        if step is not None and not step(min(start + len(batch), len(ids)), len(ids), out):
            break
    if out["photos"]:
        _log.info("%d photos imported earlier were given the stars, labels and tags of their files", out["photos"])
    return out


def lost_marks() -> list[dict[str, Any]]:
    """Photos whose file had stars or a label at import, that nobody took off, and that an earlier version's
    write took out of the file. Nothing is changed: each names what the file had, so it can be given back."""
    from core.shared import runtime
    db = runtime.db()
    conn = db.connection()
    found: dict[int, dict[str, Any]] = {}
    for r in conn.execute(
            "SELECT DISTINCT s.photo_id FROM MetadataEvidence e JOIN ImportStaging s ON s.id = e.staging_id AND s.is_kept = 1 "
            "JOIN PhotoMarks m ON m.photo_id = s.photo_id WHERE e.origin = 'file' AND e.tag_name IN ('Rating', 'Label') "
            "AND e.value NOT IN ('', '0') AND (m.rating = 0 OR m.color_label IS NULL) ORDER BY 1").fetchall():
        pid, tags = r[0], file_values.as_read(conn, r[0])
        mark = conn.execute("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (pid,)).fetchone()
        when = _wrote(conn, pid, ("rating", "colour_label"))
        if when is None or file_values.history_purged(conn, pid):
            continue
        had = {}
        for field, name, value in (("rating", "Rating", mark["rating"]), ("colour_label", "Label", mark["color_label"])):
            own = file_values.first(tags, name)
            if own and own != "0" and not value and file_values.decision(conn, pid, field) != "decided":
                had[field] = own
        if had:
            found[pid] = {"had": had, "written": when}
    ids, out = list(found), []
    for start in range(0, len(ids), CATCH_UP_BATCH):
        batch = ids[start:start + CATCH_UP_BATCH]
        for pid, now in _files_now(batch).items():
            had = {f: v for f, v in found[pid]["had"].items() if not now[f"raw_{f}"]}
            if had:
                out.append({"photo_id": pid, "file_name": _details.summary(conn, pid)["file_name"],
                            "rating": had.get("rating"), "colour_label": had.get("colour_label"),
                            "written": found[pid]["written"]})
    return out
