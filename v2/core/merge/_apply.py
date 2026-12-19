"""Writing what a merge decided, and undoing it.

What: one writer per detail (caption, stars, tags, place, folders, the delete vault, the
group's state, flags), each recorded through the audit route, plus the merge record
(MetadataResolutions) and undo of a whole merge.
Why: a merge is one action with one Undo (D-36). Every change it makes is a ChangeLog row
under the request; the merge's first row (field 'merge') is its merge_id, and undo reverses
every row from there to the request's next merge.
Outcome: approve, settle and the import step all change photos the same way.

Ownership note: the kept photo's details live in tables other modules own (PhotoFields,
PhotoFolders, PhotoLinks: C5; PhotoMarks, PhotoTags, TriageActions: C10; AlbumMembers,
AlbumPhotos: C9; PhotoGPS: L3). None of them offers a call that sets these for a merge, so the
writers below set them directly, each in one place; see the builder's request to the architect to
swap each writer for an owner's engine-only call. The delete vault is reached only through its own
calls (vault.run_send_to_vault and restore_deleted_photos, CC-004 item 15).
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now
from core.merge import _details
from core.shared import audit_route, storage

FILE_WRITE_FIELDS = {"taken": "date", "tags": "tags", "rating": "rating", "favourite": "favourite", "place": "place",
                     "title": "title", "caption": "caption", "also_found_in": "original_folder"}
_FIELDS_COLUMNS = {"caption": "caption", "title": "title", "lens": "lens", "taken": "taken_local"}


# -- MetadataResolutions ---------------------------------------------------------------
def add_resolution(conn: sqlite3.Connection, photo_id: int, field: str, value: Any, rule: str, source: str | None,
                   ) -> int:
    """Record one merge decision. source: 'copy:<staging id>', 'photo:<id>', 'sidecar:<id>' or None (operator)."""
    kind, staging_id, file_hash, sidecar_id = "operator" if rule == "operator" else "file", None, None, None
    if source and source.startswith("sidecar:"):
        sidecar_id = int(source.split(":")[1])
        kind = "sidecar" if rule != "operator" else kind
    elif source and source.startswith("copy:"):
        staging_id = int(source.split(":")[1])
        file_hash = conn.execute("SELECT file_hash FROM ImportStaging WHERE id = ?", (staging_id,)).fetchone()[0]
    elif source and source.startswith("photo:"):
        pid = int(source.split(":")[1])
        cur = _details.current_revision(conn, pid)
        kept = _details.kept_copy(conn, pid)
        staging_id = kept["id"] if kept else None
        file_hash = cur["file_hash"] if cur is not None else (kept["file_hash"] if kept else None)
    return int(conn.execute(
        "INSERT INTO MetadataResolutions (photo_id, field, value_taken, source_kind, source_staging_id, "
        "source_file_hash, sidecar_id, rule, decided_timestamp) VALUES (?,?,?,?,?,?,?,?,?)",
        (photo_id, field, None if value is None else json.dumps(value, ensure_ascii=False), kind, staging_id,
         file_hash, sidecar_id, rule, utc_now())).lastrowid)


# -- writers: (conn, photo_id, old, new) -> None -----------------------------------------
def _ensure_fields_row(conn: sqlite3.Connection, pid: int) -> None:
    if conn.execute("SELECT 1 FROM PhotoFields WHERE photo_id = ?", (pid,)).fetchone() is None:
        kept = _details.kept_copy(conn, pid)
        conn.execute("INSERT INTO PhotoFields (photo_id, media_kind) VALUES (?, ?)",
                     (pid, (kept["media_kind"] if kept else None) or "photo"))


def _column_writer(column: str) -> Callable[..., None]:
    def write(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
        _ensure_fields_row(conn, pid)
        conn.execute(f"UPDATE PhotoFields SET {column} = ? WHERE photo_id = ?", (new, pid))
    return write


def _write_camera(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    _ensure_fields_row(conn, pid)
    make = new.split()[0] if new else None
    conn.execute("UPDATE PhotoFields SET camera_make = ?, camera_model = ? WHERE photo_id = ?", (make, new, pid))


def _write_rating(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    conn.execute("INSERT INTO PhotoMarks (photo_id, rating, origin, changed_timestamp, written_to_file) "
                 "VALUES (?, ?, 'imported', ?, 0) ON CONFLICT(photo_id) DO UPDATE SET rating = excluded.rating, "
                 "changed_timestamp = excluded.changed_timestamp, written_to_file = 0", (pid, new or 0, utc_now()))


def _write_favourite(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    now = utc_now()
    if new:
        cur = _details.current_revision(conn, pid)
        conn.execute("INSERT INTO TriageActions (file_hash, action_type, marked_timestamp, photo_id, origin) "
                     "VALUES (?, 'favorite', ?, ?, 'imported')", (cur["file_hash"], now, pid))
    else:
        conn.execute("UPDATE TriageActions SET unmarked_timestamp = ? WHERE photo_id = ? AND action_type = 'favorite' "
                     "AND unmarked_timestamp IS NULL", (now, pid))


def _write_tags(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    now = utc_now()
    old_set, new_set = set(old or []), set(new or [])
    for path in sorted(new_set - old_set):
        conn.execute("INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, added_timestamp) "
                     "VALUES (?, ?, ?, 'imported', ?)", (pid, path.split("|")[-1], path, now))
    for path in sorted(old_set - new_set):
        conn.execute("UPDATE PhotoTags SET removed_timestamp = ?, written_to_file = 0 WHERE photo_id = ? "
                     "AND tag_path = ? AND removed_timestamp IS NULL", (now, pid, path))


def _write_albums(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    now = utc_now()
    old_set, new_set = set(old or []), set(new or [])
    for album_id in sorted(new_set - old_set):
        exports = conn.execute("SELECT export_enabled FROM Albums WHERE id = ?", (album_id,)).fetchone()
        if exports and exports[0]:
            cur = _details.current_revision(conn, pid)
            conn.execute("INSERT OR IGNORE INTO AlbumPhotos (album_id, file_hash, added_timestamp, photo_id) "
                         "VALUES (?, ?, ?, ?)", (album_id, cur["file_hash"], now, pid))
        else:
            conn.execute("INSERT OR IGNORE INTO AlbumMembers (album_id, photo_id, added_timestamp) VALUES (?, ?, ?)",
                         (album_id, pid, now))
    for album_id in sorted(old_set - new_set):
        conn.execute("DELETE FROM AlbumMembers WHERE album_id = ? AND photo_id = ?", (album_id, pid))
        conn.execute("DELETE FROM AlbumPhotos WHERE album_id = ? AND photo_id = ?", (album_id, pid))


def _write_album_places(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    """The kept photo's places in folder-tree albums' folders (CC-067), {album_id: folder}: the places of the
    photos merged into it that it lacked (CC-083). Undo writes old back."""
    old_map, new_map = dict(old or {}), dict(new or {})
    for album_id in sorted(set(old_map) - set(new_map)):
        conn.execute("DELETE FROM AlbumFolderPlaces WHERE album_id = ? AND photo_id = ?", (int(album_id), pid))
    for album_id, folder in sorted(new_map.items()):
        if old_map.get(album_id) != folder:
            conn.execute("INSERT INTO AlbumFolderPlaces (album_id, photo_id, folder) VALUES (?, ?, ?) "
                         "ON CONFLICT (album_id, photo_id) DO UPDATE SET folder = excluded.folder",
                         (int(album_id), pid, folder))


def album_places(conn: sqlite3.Connection, pid: int) -> dict[str, str]:
    return {str(r[0]): r[1] for r in conn.execute(
        "SELECT album_id, folder FROM AlbumFolderPlaces WHERE photo_id = ? ORDER BY album_id", (pid,))}


def carried_album_places(ctx: RequestContext, conn: sqlite3.Connection, kept: int,
                         others: list[int]) -> tuple[dict[str, str], dict[str, str]] | None:
    """(old, new) places of the kept photo when the photos merged into it were put in a folder of a folder-tree
    album the kept photo is not in (CC-083): it takes that place, so the album still holds the photo, once and in
    that folder. An album the kept photo is in already (its own place, or its original folder) keeps it where it
    is; of two merged photos in one album, the first (lowest ID) gives the place. None: nothing to carry."""
    old = album_places(conn, kept)
    wanted: dict[str, str] = {}
    for o in sorted(others):
        for album_id, folder in album_places(conn, o).items():
            if album_id not in old:
                wanted.setdefault(album_id, folder)
    if not wanted:
        return None
    import core.albums.service as albums
    already = {str(a["album_id"]) for a in albums.list_photo_albums(ctx, kept)}
    new = {**old, **{a: f for a, f in wanted.items() if a not in already}}
    return (old, new) if new != old else None


def _write_place(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    conn.execute("UPDATE PhotoGPS SET status = 'rejected', reason = 'replaced by a metadata merge' "
                 "WHERE photo_id = ? AND status = 'approved'", (pid,))
    if new:
        conn.execute("INSERT INTO PhotoGPS (photo_id, latitude, longitude, precision, status, method, reliability, "
                     "city, region, country, created_timestamp) VALUES (?, ?, ?, 'exact', 'approved', 'camera', "
                     "'high', ?, ?, ?, ?)", (pid, new["lat"], new["lon"], new.get("city"), new.get("region"),
                                            new.get("country"), utc_now()))


def _write_folders(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    old_set, new_set = set(old or []), set(new or [])
    for folder in sorted(new_set - old_set):
        conn.execute("INSERT OR IGNORE INTO PhotoFolders (photo_id, folder_path, is_original, added_timestamp) "
                     "VALUES (?, ?, 0, ?)", (pid, folder, utc_now()))
    for folder in sorted(old_set - new_set):
        conn.execute("DELETE FROM PhotoFolders WHERE photo_id = ? AND folder_path = ? AND is_original = 0",
                     (pid, folder))


def _write_nothing(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    """Fields with no column of their own (copyright, photographer, tags the app does not know):
    the decision in MetadataResolutions is their record."""


def _write_resolutions(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    if old and not new:
        conn.execute(f"DELETE FROM MetadataResolutions WHERE id IN ({','.join('?' * len(old))})", old)


def _write_issue(issue: str) -> Callable[..., None]:
    def write(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
        if new is None:
            conn.execute("DELETE FROM PhotoIssues WHERE photo_id = ? AND issue = ?", (pid, issue))
        else:
            conn.execute("INSERT OR REPLACE INTO PhotoIssues (photo_id, issue, detail, created_timestamp) "
                         "VALUES (?, ?, ?, ?)", (pid, issue, json.dumps(new), utc_now()))
        if issue == "sidecar_conflict":
            conn.execute("UPDATE ImportStaging SET sidecar_conflict = ? WHERE photo_id = ? AND is_kept = 1",
                         (0 if new is None else 1, pid))
    return write


def _write_link(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    if new is None:
        conn.execute("DELETE FROM PhotoLinks WHERE photo_id = ? AND linked_photo_id = ?", (pid, old))
    else:
        conn.execute("INSERT INTO PhotoLinks (photo_id, linked_photo_id, kind, created_timestamp) "
                     "VALUES (?, ?, 'edited_version', ?)", (pid, new, utc_now()))


def _write_group(conn: sqlite3.Connection, pid: int, old: Any, new: Any) -> None:
    conn.execute("UPDATE SimilarGroups SET status = ?, settled_timestamp = ? WHERE id = ?",
                 (new["status"], new.get("settled"), new["group_id"]))
    for member, decision in new["decisions"].items():
        conn.execute("UPDATE SimilarGroupMembers SET decision = ? WHERE group_id = ? AND photo_id = ?",
                     (decision, new["group_id"], int(member)))


WRITERS: dict[str, Callable[..., None]] = {
    **{f: _column_writer(c) for f, c in _FIELDS_COLUMNS.items()},
    "camera": _write_camera, "rating": _write_rating, "favourite": _write_favourite, "tags": _write_tags,
    "albums": _write_albums, "album_places": _write_album_places, "place": _write_place, "also_found_in": _write_folders,
    "copyright": _write_nothing, "artist": _write_nothing,
    "metadata_resolutions": _write_resolutions, "sidecar_conflict": _write_issue("sidecar_conflict"),
    "metadata_conflict": _write_issue("metadata_conflict"), "linked_edit": _write_link, "group": _write_group,
}


def set_detail(ctx: RequestContext, conn: sqlite3.Connection, pid: int, field: str, old: Any, new: Any) -> bool:
    """Change one detail of an archived photo and record it. Returns False when nothing changed."""
    if field.startswith("other:"):
        return False             # tags the app does not know have no column: their record is the resolution
    if audit_route.record_change(ctx, conn, "photo", pid, field, old, new) is None:
        return False
    WRITERS[field](conn, pid, old, new)
    return True


# -- the delete vault ---------------------------------------------------------------------
class FileMoves:
    """Moves made inside a transaction, put back if the transaction fails."""

    def __init__(self) -> None:
        self.done: list[tuple[Path, Path]] = []

    def move(self, src: Path, dst: Path) -> None:
        if not src.exists():
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"{src.name} could not be found on disk")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        self.done.append((src, dst))

    def put_back(self) -> None:
        for src, dst in reversed(self.done):
            if dst.exists():
                shutil.move(str(dst), str(src))
        self.done.clear()


def _refused(result: dict[str, Any], pid: int) -> None:
    """Raise the first per-photo failure of a vault call, so the whole merge is rolled back."""
    if result["failed"]:
        f = result["failed"][0]
        raise ServiceError(ErrorCode(f["code"]), f.get("reason") or "the delete vault refused the photo",
                           {"photo_id": pid})


def send_to_vault(ctx: RequestContext, conn: sqlite3.Connection, moves: FileMoves, pid: int) -> None:
    """Send a photo's archive file to the delete vault through vault.run_send_to_vault (reason 'duplicate',
    CC-004 item 15); its records all stay. The call joins this transaction; its file move is noted so a
    failed merge puts the file back."""
    import core.vault.service as vault
    from core.shared import runtime
    db = runtime.db()
    cur = _details.current_revision(conn, pid)
    if cur is None:
        raise ServiceError(ErrorCode.CONFLICT, "a photo waiting for approval is rejected on the approval screen",
                           {"photo_id": pid})
    result = vault.run_send_to_vault(ctx, [pid], "duplicate")
    _refused(result, pid)
    if result["changed"]:
        d = conn.execute("SELECT * FROM DeletedFiles WHERE photo_id = ? AND COALESCE(is_restored, 0) = 0 "
                         "ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
        moves.done.append((storage.resolve(db, cur["root_id"], cur["relative_path"]),
                           storage.resolve(db, d["vault_root_id"], d["relative_vault_path"])))


def _bring_back(ctx: RequestContext, conn: sqlite3.Connection, moves: FileMoves, pid: int, deleted_id: int) -> None:
    """Restore a photo the merge sent to the vault, through vault.restore_deleted_photos (which records it)."""
    import core.vault.service as vault
    from core.shared import runtime
    db = runtime.db()
    d = conn.execute("SELECT * FROM DeletedFiles WHERE id = ?", (deleted_id,)).fetchone()
    _refused(vault.restore_deleted_photos(ctx, [pid]), pid)
    moves.done.append((storage.resolve(db, d["vault_root_id"], d["relative_vault_path"]),
                       storage.resolve(db, d["archive_root_id"], d["relative_archive_path"])))


# -- the merge record and its undo ---------------------------------------------------------
def start_record(ctx: RequestContext, conn: sqlite3.Connection, pid: int, what: dict[str, Any]) -> int:
    """The merge's first ChangeLog row; its ID is the merge_id."""
    change_id = audit_route.record_change(ctx, conn, "photo", pid, "merge", None, what)
    assert change_id is not None
    return change_id


def merge_changes(conn: sqlite3.Connection, merge_id: int) -> list[sqlite3.Row]:
    """Every change a merge made: its request's rows from the merge record up to the request's next merge.
    NOT_FOUND for an unknown merge, CONFLICT when it was already undone."""
    head = conn.execute("SELECT * FROM ChangeLog WHERE id = ? AND field = 'merge' AND undoes_change_id IS NULL",
                        (merge_id,)).fetchone()
    if head is None:
        raise ServiceError(ErrorCode.NOT_FOUND, f"merge {merge_id} was not found", {"kind": "merge", "id": merge_id})
    if conn.execute("SELECT 1 FROM ChangeLog WHERE undoes_change_id = ?", (merge_id,)).fetchone():
        raise ServiceError(ErrorCode.CONFLICT, "the merge has already been undone")
    nxt = conn.execute("SELECT MIN(id) FROM ChangeLog WHERE request_id = ? AND id > ? AND field = 'merge' "
                       "AND undoes_change_id IS NULL", (head["request_id"], merge_id)).fetchone()[0]
    return conn.execute("SELECT * FROM ChangeLog WHERE request_id = ? AND id >= ? AND id < ? "
                        "AND undoes_change_id IS NULL ORDER BY id DESC",
                        (head["request_id"], merge_id, nxt or 2 ** 62)).fetchall()


def undo(ctx: RequestContext, conn: sqlite3.Connection, moves: FileMoves, merge_id: int) -> int:
    """Reverse every change of a merge, newest first. Returns how many photos came back or were restored."""
    rows = merge_changes(conn, merge_id)
    vaulted = [r for r in rows if r["field"] == "vault"]
    for r in vaulted:
        deleted_id = json.loads(r["new_value"])["deleted_id"]
        purged = conn.execute("SELECT purged_timestamp, is_restored FROM DeletedFiles WHERE id = ?",
                              (deleted_id,)).fetchone()
        if purged["purged_timestamp"] or purged["is_restored"]:
            raise ServiceError(ErrorCode.CONFLICT, "a photo has been purged from the vault or already restored",
                               {"photo_id": int(r["target_id"])})
    photos: set[int] = set()
    for r in rows:
        old = json.loads(r["old_value"]) if r["old_value"] is not None else None
        new = json.loads(r["new_value"]) if r["new_value"] is not None else None
        pid = int(r["target_id"])
        if r["field"] == "vault":
            _bring_back(ctx, conn, moves, pid, new["deleted_id"])
            photos.add(pid)
            continue                       # the vault recorded the restore itself
        elif r["field"] in WRITERS:
            WRITERS[r["field"]](conn, pid, new, old)
            if r["field"] not in ("metadata_resolutions", "group"):
                photos.add(pid)
        elif r["field"] != "merge":
            continue
        audit_route.record_change(ctx, conn, "photo", pid, r["field"], new, old, undoes_change_id=r["id"])
    return len(photos)
