"""C1 import sessions, their files, and the evidence read at import.

What: the ImportSession rows (one per source of an import) with their state
and totals, the file list of Import history, and the evidence panel lists
(MetadataEvidence, Sidecars, EventClues) for a photo or an import.
Why: Running, Import history and the evidence panel read the same rows the
import job writes.
Outcome: a session's state joins its own status with its job's state
(paused, interrupted) and its waiting photos; totals are counted from its
ImportStaging rows, so they are right at every moment of the import. A
photo's evidence is found through the files (ImportStaging.photo_id) that
became that photo.
"""
from __future__ import annotations

import json
import ntpath
import posixpath
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page
from core.db.connection import utc_now
from core.imports.service import (EventClue, EvidenceLine, ImportFile, ImportSession, ImportTotals, LeftOutFile,
                                  SidecarInfo)
from core.shared import date_queue, live, runtime, sidecars as sidecar_rules, storage

STATUSES = ("Unpaired", "Skipped", "Filtered", "Staged", "NotKept", "Queued", "Approved", "Archived", "Rejected")
STATES = ("running", "paused", "waiting_for_approval", "finished", "failed", "cancelled", "interrupted")
ORIGINS = ("file", "sidecar", "filename", "folder", "os")
CLUE_TYPES = ("folder_word", "keyword", "xmp_event", "album", "picasa_event")
FAVOURITE_TAGS = {"star": ("yes", "true", "1"), "Favorited": ("true", "1", "yes"), "Favorite": ("true", "1", "yes"),
                  "Favourite": ("true", "1", "yes"), "Pick": ("1", "true", "yes")}
RECENT = 12
LEFT_OUT_NAMES = 5

# A NotKept copy whose photo has no kept copy in the same import is a copy of an archived photo.
_KEPT_HERE = ("EXISTS (SELECT 1 FROM ImportStaging k WHERE k.session_id = s.session_id AND k.photo_id = s.photo_id "
              "AND k.is_kept = 1)")


# -- sessions -----------------------------------------------------------------------


def create_session(ctx: RequestContext, session_id: str, root_id: int, job_id: int, started: str, *, review: bool,
                   originals: str, speed: str, skip_videos: bool, notes: dict[str, Any]) -> None:
    def write(conn: sqlite3.Connection) -> None:
        name = conn.execute("SELECT name FROM StorageRoots WHERE id = ?", (root_id,)).fetchone()[0]
        conn.execute(
            "INSERT INTO ImportSession (session_id, start_timestamp, status, source_directories, operation_mode, "
            "notes, source_device, review_before_archive, originals_mode, import_speed, skip_videos, job_id) "
            "VALUES (?, ?, 'running', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, started, json.dumps([root_id]), originals, json.dumps(notes), name,
             int(review), originals, speed, int(skip_videos), job_id))
    runtime.db().write(write)
    # SourceDirectories.last_scanned ("Last imported") is set when the session finishes, never here: an
    # import stopped before it read a source must not make that source look imported.


def session_row(session_id: str) -> sqlite3.Row:
    row = runtime.db().query_one("SELECT * FROM ImportSession WHERE session_id = ?", (session_id,))
    if row is None:
        raise not_found("import session", session_id)
    return row


def session_root(session_id: str) -> int:
    root_id = _root_of(session_row(session_id))
    if root_id is None:
        raise not_found("import source of session", session_id)
    return root_id


def _root_of(row: sqlite3.Row) -> int | None:
    """source_directories holds [root_id] (the schema has no source root column)."""
    roots = json.loads(row["source_directories"] or "[]")
    return int(roots[0]) if roots else None


def session_name(session_id: str) -> str:
    return str(session_row(session_id)["source_device"])


def set_session_status(session_id: str, status: str, *, job_id: int | None = None,
                       only_from: tuple[str, ...] | None = None) -> None:
    """Move a session to running, finished, failed or cancelled (C1's own row)."""
    def write(conn: sqlite3.Connection) -> None:
        row = conn.execute("SELECT status FROM ImportSession WHERE session_id = ?", (session_id,)).fetchone()
        if row is None or (only_from is not None and row[0] not in only_from):
            return
        found = conn.execute("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ?", (session_id,)).fetchone()[0]
        ended = None if status == "running" else utc_now()
        conn.execute("UPDATE ImportSession SET status = ?, job_id = COALESCE(?, job_id), total_files_scanned = ?, "
                     "end_timestamp = ? WHERE session_id = ?", (status, job_id, found, ended, session_id))
        if status == "finished":      # the source was read to the end: it is "Last imported" as of this import
            start, roots = conn.execute("SELECT start_timestamp, source_directories FROM ImportSession "
                                        "WHERE session_id = ?", (session_id,)).fetchone()
            for root_id in json.loads(roots or "[]")[:1]:
                conn.execute("UPDATE SourceDirectories SET last_scanned = ? WHERE root_id = ? "
                             "AND (last_scanned IS NULL OR last_scanned < ?)", (start, root_id, start))
    runtime.db().write(write)


PROBLEM = "(s.problem IS NOT NULL OR s.step = 'failed' OR s.read_error IS NOT NULL)"
"""A file that could not be read, opened or decoded to the end, or a folder that could not be opened (CC-089). One
that is damaged but was imported (read_error) is a problem too: its original is not safe to delete unseen."""
_LEFT_OUT = f"(s.status IN ('Filtered', 'Skipped', 'Unpaired') AND NOT {PROBLEM})"
# Every file of the import's folders that has no copy in the archive (CC-091): what was left out, and the files read
# beside a photo that were not kept whole (Apple's edited copy of a picture, a very large notes file). ?1: the session.
_NO_COPY = f"""
    SELECT 0 AS part, s.id AS id, s.source_path AS path, s.original_filename AS name,
           CASE WHEN s.original_filename LIKE '%/' THEN 'folder' WHEN s.status = 'Filtered' THEN 'filtered'
                WHEN s.status = 'Unpaired' THEN 'notes' WHEN s.media_kind = 'video' THEN 'video'
                ELSE 'not_photo' END AS why
    FROM ImportStaging s WHERE s.session_id = ?1 AND {_LEFT_OUT}
    UNION ALL
    SELECT 1, MIN(c.id), c.source_path, NULL, CASE WHEN c.kind = 'iphone_render' THEN 'edited_copy' ELSE 'big_notes' END
    FROM Sidecars c WHERE c.session_id = ?1 AND c.dropped IS NOT NULL
      AND c.source_path NOT IN (SELECT s.source_path FROM ImportStaging s WHERE s.session_id = ?1)
      AND NOT (c.kind = 'iphone_render' AND EXISTS (SELECT 1 FROM UniquePhotos u WHERE u.file_hash = c.sha256))
    GROUP BY c.source_path"""
_FILE = "s.original_filename NOT LIKE '%/'"       # not a folder that was passed over (_scan.FOLDER_MARK)

# A Live Photo is one photo: its clip is a file of the import, never a photo of its own in a count (CC-075).
_ONE = f"(s.photo_id IS NULL OR {live.not_paired_clip('s.photo_id')})"


# In the archive and waiting for a date decision: what Needs review lists, counted the same way (F7, CC-088).
_IN_VAULT = ("SELECT d.photo_id FROM DeletedFiles d WHERE d.photo_id IS NOT NULL AND COALESCE(d.is_restored, 0) = 0")
_TO_CHECK = (f"photo_id IN ({date_queue.WAITING_IDS}) AND photo_id NOT IN ({_IN_VAULT}) "
             "AND photo_id IN (SELECT u.photo_id FROM UniquePhotos u)")


def problem_count(session_id: str) -> int:
    """The import's Problems, as its totals count them (failed) (CC-103: "Last time: 5 problems")."""
    return int(runtime.db().query_one(f"SELECT COUNT(*) FROM ImportStaging s WHERE s.session_id = ? AND {PROBLEM}",
                                      (session_id,))[0])


def totals(session_id: str) -> ImportTotals:
    """Files (found, filtered, skipped, unpaired, failed) are counted as files; photos (added, waiting,
    already in the archive, copies, rejected, dates to check) as the grid shows them, a Live Photo once."""
    db = runtime.db()
    r = db.query_one(
        f"SELECT SUM({_FILE}) AS found, "
        f"SUM(status NOT IN ('Filtered', 'Skipped', 'Unpaired') AND NOT {_ONE}) AS clips, "
        f"SUM(status IN ('Approved', 'Archived') AND {_ONE}) AS added, SUM(status = 'Queued' AND {_ONE}) AS waiting, "
        f"SUM(status = 'NotKept' AND photo_id IS NOT NULL AND {_ONE} AND NOT {_KEPT_HERE}) AS already, "
        f"SUM(status = 'NotKept' AND photo_id IS NOT NULL AND {_ONE} AND {_KEPT_HERE}) AS copies, "
        f"SUM(status = 'Filtered' AND {_LEFT_OUT}) AS filtered, "
        f"SUM(status = 'Skipped' AND {_LEFT_OUT} AND {_FILE}) AS skipped, "
        f"SUM(status = 'Unpaired' AND {_LEFT_OUT}) AS unpaired, SUM({PROBLEM}) AS failed, "
        f"SUM(status = 'Rejected' AND {_ONE}) AS rejected, "
        f"SUM(is_kept = 1 AND {_ONE} AND {_TO_CHECK}) AS to_check, "
        f"SUM(is_kept = 1 AND {_ONE} AND status IN ('Staged', 'Queued') AND date_level >= 2) AS doubtful_waiting "
        f"FROM ImportStaging s WHERE s.session_id = ?", (session_id,))
    groups = {g["kind"]: g["n"] for g in db.query(
        "SELECT kind, COUNT(*) AS n FROM SimilarGroups WHERE session_id = ? GROUP BY kind", (session_id,))}
    return {"found": r["found"] or 0, "added": r["added"] or 0, "waiting": r["waiting"] or 0,
            "already_in_archive": r["already"] or 0, "copies_in_import": r["copies"] or 0,
            "similar_shots": groups.get("similar", 0), "looks_like_archived": groups.get("duplicate", 0),
            "filtered": r["filtered"] or 0, "skipped": r["skipped"] or 0, "unpaired": r["unpaired"] or 0,
            "failed": r["failed"] or 0, "live_clips": r["clips"] or 0, "rejected": r["rejected"] or 0,
            "favourites_found": _favourites(session_id), "dates_to_check": r["to_check"] or 0,
            "dates_to_check_waiting": r["doubtful_waiting"] or 0, **_iphone(session_id)}


def _iphone(session_id: str) -> dict[str, int]:
    """The import's iPhone counts (CC-058): edited copies used for the edits (IMG_E1234.* files, and the
    edited copies counted in a .myb's dropped note), photos already in the archive whose iPhone edits it
    updated, and photos whose iPhone edits wait for a question."""
    db = runtime.db()
    copies = db.query_one(
        "SELECT COUNT(DISTINCT source_path) FROM Sidecars WHERE session_id = ? AND (kind = 'iphone_render' "
        "OR (kind = 'myb' AND dropped LIKE ?))", (session_id, f"%{sidecar_rules.EDITED_NOTE}%"))[0]
    r = db.query_one(
        f"SELECT SUM(e.waiting IS NULL AND EXISTS (SELECT 1 FROM ImportStaging s WHERE s.session_id = e.session_id "
        f"AND s.photo_id = e.photo_id AND s.status = 'NotKept' AND NOT {_KEPT_HERE})) AS updated, "
        f"SUM(e.waiting IS NOT NULL) AS asked FROM IPhoneEdits e WHERE e.session_id = ?", (session_id,))
    kept = db.query_one(
        f"SELECT COUNT(DISTINCT c.source_path) FROM Sidecars c WHERE c.session_id = ? AND ({_KEPT_AS_VERSION})",
        (session_id, f"%{sidecar_rules.EDITED_NOTE}%"))[0]
    return {"iphone_edited_copies": copies or 0, "iphone_edits_updated": r["updated"] or 0,
            "iphone_edits_to_check": r["asked"] or 0, "iphone_edited_kept": kept or 0}


_KEPT_AS_VERSION = (
    "(c.kind = 'iphone_render' AND EXISTS (SELECT 1 FROM UniquePhotos u WHERE u.file_hash = c.sha256)) "
    "OR (c.kind = 'myb' AND c.dropped LIKE ? AND EXISTS (SELECT 1 FROM UniquePhotos u WHERE "
    "u.revision_reason = 'edited_version' AND u.photo_id = COALESCE(c.photo_id, "
    "(SELECT s.photo_id FROM ImportStaging s WHERE s.id = c.staging_id))))")
"""The Sidecars row (c) is an edited picture the import's last step kept as its photo's edited version (CC-093): an
IMG_E1234 copy by its own SHA-256; Mylio's edited picture inside a .myb when its photo has an edited version. ?:
the EDITED_NOTE pattern."""


def _favourites(session_id: str) -> int:
    """Photos with a favourite marking found at import (Picasa star, Takeout favorited, an XMP pick)."""
    rows = runtime.db().query(
        f"SELECT DISTINCT COALESCE(s.photo_id, -s.id) AS who, e.tag_name, lower(e.value) AS value "
        f"FROM MetadataEvidence e JOIN ImportStaging s ON s.id = e.staging_id "
        f"WHERE e.session_id = ? AND e.tag_name IN ({','.join('?' * len(FAVOURITE_TAGS))})",
        (session_id, *FAVOURITE_TAGS))
    return len({r["who"] for r in rows if r["value"] in FAVOURITE_TAGS[r["tag_name"]]})


def _state(row: sqlite3.Row, waiting: int) -> str:
    status = row["status"]
    if status == "running" and row["job_id"] is not None:
        job = runtime.db().query_one("SELECT state FROM Jobs WHERE id = ?", (row["job_id"],))
        job_state = job[0] if job else "running"
        status = {"paused": "paused", "interrupted": "interrupted", "failed": "failed",
                  "cancelled": "cancelled"}.get(job_state, "running")
    if status == "finished" and waiting:
        return "waiting_for_approval"
    return status if status in STATES else "finished"


def _waiting(session_id: str) -> int:
    return runtime.db().query_one(f"SELECT COUNT(*) FROM ImportStaging s WHERE session_id = ? AND status = 'Queued' "
                                  f"AND {_ONE}", (session_id,))[0]


def _just_removed(sid: str) -> sqlite3.Row | None:
    """The one original a cut-off Move removed without noting it yet: originals go one by one, in the order of their
    rows, each noted after it is gone (archive/_filing.py), so it can only be the first one after the last noted."""
    due = runtime.db().query_one(
        f"SELECT s.source_root_id, s.source_relative_path, {PROBLEM} AS damaged FROM ImportStaging s "
        "WHERE session_id = ?1 AND status = 'Archived' AND move_verified = 1 AND original_deleted = 0 AND id > "
        "(SELECT COALESCE(MAX(id), 0) FROM ImportStaging WHERE session_id = ?1 AND original_deleted = 1) "
        "ORDER BY id LIMIT 1", (sid,))
    if due is None or due["source_root_id"] is None or not due["source_relative_path"]:
        return None
    try:
        original = storage.resolve(runtime.db(), due["source_root_id"], due["source_relative_path"])
        return due if original.parent.is_dir() and not original.exists() else None
    except (ServiceError, OSError):                       # the card or disk is not connected: nothing to look at
        return None


def _shape(row: sqlite3.Row) -> ImportSession:
    sid = row["session_id"]
    t = totals(sid)
    state = _state(row, t["waiting"])
    # Photos the archive does not hold: still being imported, waiting for approval, rejected or deleted since
    # (CC-088). Files that were left out (Filtered, Skipped, Unpaired) are in left_out, not here.
    not_held = runtime.db().query_one(
        "SELECT COUNT(*) FROM ImportStaging s WHERE session_id = ? AND status NOT IN ('Filtered', 'Skipped', 'Unpaired') "
        "AND (status IN ('Staged', 'Queued', 'Rejected') OR photo_id IS NULL "
        f"OR photo_id NOT IN (SELECT u.photo_id FROM UniquePhotos u) OR photo_id IN ({_IN_VAULT}))", (sid,))[0]
    root_id = _root_of(row)
    album = runtime.db().query_one("SELECT album_id FROM SourceDirectories WHERE root_id = ?", (root_id,))
    recent = [r[0] for r in runtime.db().query(
        f"SELECT photo_id FROM ImportStaging s WHERE session_id = ? AND is_kept = 1 AND photo_id IS NOT NULL AND {_ONE} "
        "AND status IN ('Queued', 'Approved', 'Archived') ORDER BY status_timestamp DESC, id DESC LIMIT ?",
        (sid, RECENT))]
    left_out = runtime.db().query(f"SELECT name, path, COUNT(*) OVER () FROM ({_NO_COPY}) ORDER BY part, id LIMIT ?2",
                                  (sid, LEFT_OUT_NAMES))
    # counted from the files, so it is right after an interrupted Move too (the session's own count is only at the end)
    moved = runtime.db().query_one(
        f"SELECT SUM(original_deleted) AS deleted, SUM(original_deleted = 1 AND {PROBLEM}) AS damaged, "
        f"SUM(original_deleted = 0 AND {_FILE}) AS remaining FROM ImportStaging s WHERE session_id = ?", (sid,))
    move = row["originals_mode"] == "move"
    unnoted = _just_removed(sid) if move and state in ("interrupted", "failed", "cancelled", "paused") else None
    all_copied = t["failed"] == 0 and not_held == 0 and state == "finished"
    return {"session_id": sid, "job_id": row["job_id"], "source_root_id": root_id,
            "source_name": row["source_device"] or "", "started": row["start_timestamp"],
            "finished": row["end_timestamp"], "state": state,  # type: ignore[typeddict-item]
            "originals": row["originals_mode"] or "copy", "review_before_archive": bool(row["review_before_archive"]),
            "speed": row["import_speed"] or "normal", "skip_videos": bool(row["skip_videos"]), "totals": t,
            "photos_all_copied": all_copied,
            "safe_to_delete_originals": all_copied and not move and not left_out,
            "left_out": {"count": left_out[0][2] if left_out else 0, "names": [_left_out_name(r) for r in left_out]},
            "originals_deleted": (moved["deleted"] or 0) + (unnoted is not None),
            "originals_deleted_damaged": (moved["damaged"] or 0) + (1 if unnoted and unnoted["damaged"] else 0),
            "originals_left": (moved["remaining"] or 0) - (unnoted is not None) if move else 0,
            "album_id": album[0] if album else None,
            "recent_photo_ids": recent}


def _left_out_name(r: sqlite3.Row) -> str:
    return r["name"] or ntpath.basename(r["path"])       # basename of either kind of path: \\ or /


def list_left_out(ctx: RequestContext, session_id: str, cursor: str | None, page_size: int | None) -> Page[LeftOutFile]:
    session_row(session_id)
    size = check_page_size(page_size)
    pos = decode_cursor(cursor) or {"p": 0, "i": 0}
    rows = runtime.db().query(f"SELECT * FROM ({_NO_COPY}) WHERE (part, id) > (?2, ?3) ORDER BY part, id LIMIT ?4",
                              (session_id, int(pos["p"]), int(pos["i"]), size + 1))
    total = runtime.db().query_one(f"SELECT COUNT(*) FROM ({_NO_COPY})", (session_id,))[0]
    items: list[LeftOutFile] = []
    for r in rows[:size]:
        name = _left_out_name(r)
        items.append({"file_name": name, "original_folder": ntpath.dirname(r["path"].rstrip("/\\")), "why": r["why"]})
    nxt = encode_cursor({"p": rows[size - 1]["part"], "i": rows[size - 1]["id"]}) if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt, "total": total}


def get_session(ctx: RequestContext, session_id: str) -> ImportSession:
    return _shape(session_row(session_id))


def list_sessions(ctx: RequestContext, state: str | None, source_root_id: int | None, cursor: str | None,
                  page_size: int | None) -> Page[ImportSession]:
    size = check_page_size(page_size)
    if state is not None and state not in STATES:
        raise invalid("state", f"unknown state {state}")
    pos = decode_cursor(cursor)
    sql, args = "SELECT * FROM ImportSession WHERE 1 = 1", []
    if source_root_id is not None:
        sql += " AND json_extract(source_directories, '$[0]') = ?"
        args.append(source_root_id)
    if pos:
        sql += " AND (start_timestamp, session_id) < (?, ?)"
        args += [pos["t"], pos["s"]]
    sql += " ORDER BY start_timestamp DESC, session_id DESC"
    items: list[ImportSession] = []
    last: sqlite3.Row | None = None
    more = False
    for row in runtime.db().query(sql, args):
        if state is not None and _state(row, _waiting(row["session_id"])) != state:
            continue
        if len(items) == size:
            more = True
            break
        items.append(_shape(row))
        last = row
    nxt = encode_cursor({"t": last["start_timestamp"], "s": last["session_id"]}) if more and last else ""
    return {"items": items, "next_cursor": nxt}


# -- files ------------------------------------------------------------------------------


def list_files(ctx: RequestContext, session_id: str, status: str | None, text: str | None, failed_only: bool,
               cursor: str | None, page_size: int | None) -> Page[ImportFile]:
    session_row(session_id)
    if status is not None and status not in STATUSES:
        raise invalid("status", f"unknown status {status}")
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    sql = (f"SELECT s.*, NOT {_KEPT_HERE} AS elsewhere, "
           f"(SELECT u.relative_path FROM UniquePhotos u WHERE u.photo_id = s.photo_id AND s.is_kept = 1 "
           f"AND s.status IN ('Approved', 'Archived') ORDER BY u.rowid DESC LIMIT 1) AS filed_at, "
           f"(SELECT l.filter_reason FROM FileProcessingLog l WHERE l.session_id = s.session_id "
           f"AND l.source_path = s.source_path AND l.filter_reason IS NOT NULL ORDER BY l.id DESC LIMIT 1) "
           f"AS filter_reason FROM ImportStaging s WHERE s.session_id = ?")
    args: list[Any] = [session_id]
    if status is not None:
        sql += f" AND s.status = ? AND {_ONE}"      # one line per photo, as the import's totals count them
        if status in ("Filtered", "Skipped", "Unpaired"):      # the files counted under that word
            sql += f" AND {_LEFT_OUT}"
        args.append(status)
    if failed_only:
        sql += f" AND {PROBLEM}"
    t = (text or "").strip().casefold()
    if t:
        sql += " AND instr(casefold(s.source_path), ?) > 0"
        args.append(t)
    count = runtime.db().query_one(f"SELECT COUNT(*) FROM ({sql})", args)[0]
    if pos:
        sql += " AND s.id > ?"
        args.append(int(pos["after"]))
    rows = runtime.db().query(sql + " ORDER BY s.id LIMIT ?", (*args, size + 1))
    items: list[ImportFile] = [{
        "file_id": r["id"], "session_id": r["session_id"], "file_name": r["original_filename"],
        "original_folder": r["source_path"][:-len(r["original_filename"])].rstrip("/\\") or r["source_path"],
        "media_kind": r["media_kind"] if r["status"] != "Unpaired" else None, "file_size": r["file_size"],
        "status": r["status"], "status_time": r["status_timestamp"], "photo_id": r["photo_id"],
        "is_kept": bool(r["is_kept"]), "keep_reason": r["keep_reason"], "own_date_score": r["own_date_score"],
        "already_in_archive": bool(r["status"] == "NotKept" and r["photo_id"] is not None and r["elsewhere"]),
        "filter_reason": r["filter_reason"], "problem": r["problem"] or r["read_error"], "can_try_again": bool(r["problem"] or r["step"] == "failed"),
        "went_to": _went_to(r),
        "exported": None} for r in rows[:size]]
    found = _exported(ctx, [i["file_id"] for i in items if i["status"] == "NotKept"])
    for i in items:
        i["exported"] = found.get(i["file_id"])
    nxt = encode_cursor({"after": rows[size - 1]["id"]}) if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt, "total": count}


def _exported(ctx: RequestContext, file_ids: list[int]) -> dict[int, Any]:
    """Which files are copies this library exported (CC-080), through C2."""
    if not file_ids:
        return {}
    import core.copies.service as copies
    return {e["file_id"]: e["kind"] for e in copies.run_find_exported_copies(ctx, file_ids)}


def _went_to(r: sqlite3.Row) -> str | None:
    """The folder the file's photo is in now: in the archive once filed, in staging while it waits."""
    if r["filed_at"]:
        return posixpath.dirname(r["filed_at"].replace("\\", "/")) or None
    if r["status"] == "Queued" and r["is_kept"] and r["staging_relative_path"]:
        return posixpath.dirname(r["staging_relative_path"].replace("\\", "/")) or None
    return None


# -- evidence ---------------------------------------------------------------------------


def _check_photo(photo_id: int) -> None:
    if runtime.db().query_one("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (photo_id,)) is None:
        raise not_found("photo", photo_id)


_PHOTO_FILES = "(SELECT id FROM ImportStaging WHERE photo_id = ?)"


def list_evidence(ctx: RequestContext, photo_id: int, origin: str | None, sidecar_id: int | None,
                  text: str | None, cursor: str | None, page_size: int | None) -> Page[EvidenceLine]:
    _check_photo(photo_id)
    size = check_page_size(page_size)
    if origin is not None and origin not in ORIGINS:
        raise invalid("origin", f"unknown origin {origin}")
    if sidecar_id is not None and runtime.db().query_one(
            f"SELECT 1 FROM Sidecars WHERE id = ? AND (photo_id = ? OR staging_id IN {_PHOTO_FILES})",
            (sidecar_id, photo_id, photo_id)) is None:
        raise not_found("sidecar", sidecar_id)
    pos = decode_cursor(cursor)
    sql = (f"SELECT e.*, s.original_filename FROM MetadataEvidence e LEFT JOIN ImportStaging s ON s.id = e.staging_id "
           f"WHERE (e.photo_id = ? OR e.staging_id IN {_PHOTO_FILES})")
    args: list[Any] = [photo_id, photo_id]
    for column, value in (("e.origin", origin), ("e.sidecar_id", sidecar_id)):
        if value is not None:
            sql += f" AND {column} = ?"
            args.append(value)
    t = (text or "").strip().casefold()
    if t:
        sql += " AND (instr(casefold(e.tag_name), ?) > 0 OR instr(casefold(COALESCE(e.value, '')), ?) > 0)"
        args += [t, t]
    if pos:
        sql += " AND (COALESCE(e.tag_group, ''), e.tag_name, e.id) > (?, ?, ?)"
        args += [pos["g"], pos["n"], pos["i"]]
    rows = runtime.db().query(sql + " ORDER BY COALESCE(e.tag_group, ''), e.tag_name, e.id LIMIT ?", (*args, size + 1))
    items: list[EvidenceLine] = [{
        "evidence_id": r["id"], "origin": r["origin"], "tag_group": r["tag_group"], "tag_name": r["tag_name"],
        "value": r["value"], "binary_length": r["binary_length"], "binary_sha256": r["binary_sha256"],
        "sidecar_id": r["sidecar_id"], "file_id": r["staging_id"],
        "file_name": r["original_filename"] or r["source_path"].replace("\\", "/").rsplit("/", 1)[-1],
        "session_id": r["session_id"], "read": r["read_timestamp"]} for r in rows[:size]]
    last = rows[size - 1] if len(rows) > size else None
    nxt = encode_cursor({"g": last["tag_group"] or "", "n": last["tag_name"], "i": last["id"]}) if last else ""
    return {"items": items, "next_cursor": nxt}


def list_sidecars(ctx: RequestContext, photo_id: int) -> list[SidecarInfo]:
    _check_photo(photo_id)
    rows = runtime.db().query(
        f"SELECT id, kind, source_path, link_strength, is_stale, version_kind, size, sha256, session_id, "
        f"read_timestamp, dropped, ({_KEPT_AS_VERSION}) AS kept FROM Sidecars c "
        f"WHERE photo_id = ? OR staging_id IN {_PHOTO_FILES} ORDER BY id",
        (f"%{sidecar_rules.EDITED_NOTE}%", photo_id, photo_id))
    return [{"sidecar_id": r["id"], "kind": r["kind"],
             "file_name": r["source_path"].replace("\\", "/").rsplit("/", 1)[-1],
             "link_strength": r["link_strength"], "is_stale": bool(r["is_stale"]), "version_kind": r["version_kind"],
             "size": r["size"], "sha256": r["sha256"], "session_id": r["session_id"], "read": r["read_timestamp"],
             "not_kept": None if r["kept"] and r["kind"] == "iphone_render" else r["dropped"],
             "kept_as_version": bool(r["kept"])}
            for r in rows]


def list_clues(ctx: RequestContext, photo_id: int | None, session_id: str | None, clue_type: str | None,
               cursor: str | None, page_size: int | None) -> Page[EventClue]:
    if (photo_id is None) == (session_id is None):
        raise invalid("photo_id", "give exactly one of photo_id and session_id")
    if clue_type is not None and clue_type not in CLUE_TYPES:
        raise invalid("clue_type", f"unknown clue type {clue_type}")
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    sql = ("SELECT c.id, c.clue_type, c.value, c.origin, COALESCE(c.photo_id, s.photo_id) AS photo_id, c.staging_id "
           "FROM EventClues c LEFT JOIN ImportStaging s ON s.id = c.staging_id WHERE ")
    args: list[Any]
    if photo_id is not None:
        _check_photo(photo_id)
        sql += f"(c.photo_id = ? OR c.staging_id IN {_PHOTO_FILES})"
        args = [photo_id, photo_id]
    else:
        session_row(session_id)  # type: ignore[arg-type]
        sql += "s.session_id = ?"
        args = [session_id]
    if clue_type is not None:
        sql += " AND c.clue_type = ?"
        args.append(clue_type)
    if pos:
        sql += " AND c.id > ?"
        args.append(int(pos["after"]))
    rows = runtime.db().query(sql + " ORDER BY c.id LIMIT ?", (*args, size + 1))
    items: list[EventClue] = [{"clue_type": r["clue_type"], "value": r["value"], "origin": r["origin"],
                               "photo_id": r["photo_id"], "file_id": r["staging_id"]} for r in rows[:size]]
    nxt = encode_cursor({"after": rows[size - 1]["id"]}) if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt}
