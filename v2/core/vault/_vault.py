"""The delete vault: sending photos in, listing them, bringing them back (Spec 3, Delete vault; Spec 7).

What: a photo in the vault has a DeletedFiles row with is_restored 0; its file
sits in the delete vault root at relative_vault_path, and every other record of
the photo (UniquePhotos, albums, tags, marks, history) stays as it was.
Why: deleting is one click with Undo, so nothing but the file's place changes.
Outcome: send() moves files in, restore() moves them back to their date folder;
each move is recorded through the audit route (field 'vault', as C4's merge does).

Files are moved inside the database transaction and moved back if it fails, so a
record and its file never disagree. Nothing here deletes a file.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args

import core.ratings.service as ratings
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, DateSource, Failure, Page, PhotoSummary
from core.db.connection import utc_now
from core.shared import audit_route, live, runtime, storage

if TYPE_CHECKING:
    from core.vault.service import DeletedPhoto, RestoreResult

MAX_IDS = 10_000
REASONS = ("deleted", "red_x", "rejected", "duplicate", "other")


def check_ids(photo_ids: Any) -> list[int]:
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    return list(dict.fromkeys(photo_ids))


def active_record(conn: Any, photo_id: Any) -> Any:
    """The photo's DeletedFiles row while it is in the vault (purged or not), else None."""
    return conn.execute("SELECT * FROM DeletedFiles WHERE photo_id = ? AND COALESCE(is_restored, 0) = 0 "
                        "ORDER BY id DESC LIMIT 1", (photo_id,)).fetchone()


def failure(pid: Any, code: ErrorCode, reason: str) -> Failure:
    return {"id": pid, "code": str(code), "reason": reason}


def _move(src: Path, dst: Path) -> None:
    if not src.is_file():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"{src.name} could not be found on disk")
    if dst.exists():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"a file named {dst.name} is already there")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))


def _moved(src: Path, dst: Path, write: Any) -> None:
    """Move src to dst, then run write(conn) in one transaction; move the file back if the write fails."""
    _move(src, dst)
    try:
        runtime.db().write(write)
    except BaseException:
        shutil.move(str(dst), str(src))
        raise


def _disk_error(exc: OSError) -> ServiceError:
    return ServiceError(ErrorCode.EXTERNAL_FAILED, f"the disk failed: {exc}")


# -- sending photos in --------------------------------------------------------------------
def _vault_root(ctx: RequestContext) -> int:
    """The delete vault in use, made beside the archive folder when there is none (CC-026).
    PRECONDITION_FAILED (needs choose_folder or locate) when it cannot be made or used."""
    import core.storage.service as storage_roots      # here: storage imports archive, which imports this module's callers
    return int(storage_roots.get_root_in_use(ctx, "delete_vault")["root"]["root_id"])


def _free_place(db: Any, root_id: int, rel: str) -> str:
    stem, dot, ext = rel.rpartition(".")
    candidate, n = rel, 0
    while storage.resolve(db, root_id, candidate).exists():
        n += 1
        candidate = f"{stem}-{n}.{ext}" if dot else f"{rel}-{n}"
    return candidate


def send(ctx: RequestContext, photo_ids: list[int], reason: str) -> BatchResult:
    """Move archived photos into the delete vault. A photo already there counts as neither."""
    ids = check_ids(photo_ids)
    if reason not in REASONS:
        raise invalid("reason", f"must be one of {', '.join(REASONS)}")
    db = runtime.db()
    vault_id = _vault_root(ctx)
    changed, failed = 0, []
    for pid in ids:
        cur = db.query_one("SELECT * FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS "
                           "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
                           "ORDER BY rowid DESC LIMIT 1", (pid,))
        if cur is None or cur["root_id"] is None or not cur["relative_path"]:
            failed.append(failure(pid, ErrorCode.NOT_FOUND, "the photo is not in the archive"))
            continue
        if active_record(db.connection(), pid) is not None:
            continue
        try:
            vault_rel = _free_place(db, vault_id, cur["relative_path"])
            src = storage.resolve(db, cur["root_id"], cur["relative_path"])
            dst = storage.resolve(db, vault_id, vault_rel)

            def write(conn: Any, cur: Any = cur, vault_rel: str = vault_rel) -> None:
                deleted_id = conn.execute(
                    "INSERT INTO DeletedFiles (file_hash, deletion_timestamp, deletion_reason, deleted_by_session, "
                    "file_size, creation_date, relative_archive_path, relative_vault_path, archive_storage_type, "
                    "photo_id, archive_root_id, vault_root_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (cur["file_hash"], utc_now(), reason, ctx.request_id, cur["file_size"], cur["create_datetime"],
                     cur["relative_path"], vault_rel, cur["storage_type"], pid, cur["root_id"], vault_id)).lastrowid
                audit_route.record_change(ctx, conn, "photo", pid, "vault", None, {"deleted_id": deleted_id})
            _moved(src, dst, write)
            changed += 1
        except ServiceError as exc:
            failed.append(failure(pid, ErrorCode.EXTERNAL_FAILED, exc.message))
        except OSError as exc:
            failed.append(failure(pid, ErrorCode.EXTERNAL_FAILED, _disk_error(exc).message))
    return {"changed": changed, "failed": failed}


# -- listing ------------------------------------------------------------------------------
def _summary(conn: Any, row: Any) -> PhotoSummary:
    pid = row["photo_id"]
    cur = conn.execute("SELECT * FROM UniquePhotos WHERE file_hash = ?", (row["file_hash"],)).fetchone()
    f = conn.execute("SELECT media_kind, taken_local FROM PhotoFields WHERE photo_id = ?", (pid,)).fetchone()
    marks = conn.execute("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (pid,)).fetchone()
    flags = {r[0] for r in conn.execute("SELECT action_type FROM TriageActions WHERE photo_id = ? "
                                        "AND unmarked_timestamp IS NULL", (pid,))}
    version = conn.execute("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,)).fetchone()
    taken_value = (f["taken_local"] if f else None) or (cur["create_datetime"] if cur else None)
    taken = None
    if taken_value:
        source = cur["date_source"] if cur and cur["date_source"] in get_args(DateSource) else "camera"
        precision = (cur["date_precision"] if cur else None) or \
            ("time" if "T" in taken_value or " " in taken_value else {4: "year", 7: "month"}.get(len(taken_value), "day"))
        taken = {"value": taken_value, "precision": precision, "source": source}
    name = (row["relative_archive_path"] or (cur["file_name"] if cur else "")).replace("\\", "/").rsplit("/", 1)[-1]
    kind = (f["media_kind"] if f else None) or ("video" if row["archive_storage_type"] == "video" else "photo")
    return {"photo_id": pid, "file_name": name, "media_kind": kind, "taken": taken,  # type: ignore[typeddict-item]
            "rating": marks["rating"] if marks else 0, "colour_label": marks["color_label"] if marks else None,
            "favourite": "favorite" in flags, "red_x": "delete" in flags, "review_status": None,
            "date_level": cur["date_level"] if cur else None, "stage": "in_vault",
            "thumbnail_version": version[0] if version else 1, "file_hash": row["file_hash"]}


def _deleted(conn: Any, row: Any) -> DeletedPhoto:
    reason = row["deletion_reason"] if row["deletion_reason"] in REASONS else "other"
    photo = _summary(conn, row)
    rejected = conn.execute("SELECT original_filename FROM ImportStaging WHERE photo_id = ? AND file_hash = ? "
                            "AND status = 'Rejected' AND is_kept = 1 ORDER BY id DESC LIMIT 1",
                            (row["photo_id"], row["file_hash"])).fetchone()
    if rejected is not None:          # rejected while it waited: say so, under the name the person knows (CC-089)
        reason = "rejected"
        photo["file_name"] = rejected[0] or photo["file_name"]
    return {"deleted_id": row["id"], "photo": photo, "deleted": row["deletion_timestamp"],
            "reason": reason, "file_size": row["file_size"] or 0, "purged": row["purged_timestamp"]}


def list_deleted(ctx: RequestContext, purged: bool | None, cursor: str | None,
                 page_size: int | None) -> Page[DeletedPhoto]:
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    if pos is not None and not {"t", "i"} <= pos.keys():
        raise invalid("cursor", "the page cursor is not valid")
    # One line a photo: its record in use (active_record), so a photo with an older record still open (two copies
    # deleted in 2.x became one photo) is listed and counted once, as Restore and Erase treat it.
    where = ["COALESCE(d.is_restored, 0) = 0", "d.photo_id IS NOT NULL",
             "d.id = (SELECT MAX(x.id) FROM DeletedFiles x WHERE x.photo_id = d.photo_id "
             "AND COALESCE(x.is_restored, 0) = 0)", live.not_paired_clip("d.photo_id")]   # a Live Photo is one line
    args: list[Any] = []
    if purged is not None:
        where.append("d.purged_timestamp IS NOT NULL" if purged else "d.purged_timestamp IS NULL")
    db = runtime.db()
    total = db.query_one(f"SELECT COUNT(*) FROM DeletedFiles d WHERE {' AND '.join(where)}", args)[0]
    if pos:
        where.append("(d.deletion_timestamp, d.id) < (?, ?)")
        args += [pos["t"], pos["i"]]
    rows = db.query(f"SELECT d.* FROM DeletedFiles d WHERE {' AND '.join(where)} "
                    "ORDER BY d.deletion_timestamp DESC, d.id DESC LIMIT ?", [*args, size + 1])
    conn = db.connection()
    last = rows[size - 1] if len(rows) > size else None
    return {"items": [_deleted(conn, r) for r in rows[:size]], "total": total,
            "next_cursor": encode_cursor({"t": last["deletion_timestamp"], "i": last["id"]}) if last else ""}


# -- bringing photos back -----------------------------------------------------------------
def _vault_change(conn: Any, pid: int, deleted_id: int) -> int | None:
    """The audit entry that sent this record to the vault, so the restore can name what it undoes."""
    row = conn.execute("SELECT id FROM ChangeLog WHERE target_type = 'photo' AND target_id = ? AND field = 'vault' "
                       "AND old_value IS NULL AND new_value = ? ORDER BY id DESC LIMIT 1",
                       (str(pid), json.dumps({"deleted_id": deleted_id}, separators=(",", ":")))).fetchone()
    return row[0] if row else None


def restore(ctx: RequestContext, photo_ids: list[int], keep_red_x: bool = False) -> RestoreResult:
    import core.archive.service as archive      # here: the archive imports ratings, which the vault imports too
    ids = check_ids(photo_ids)
    db = runtime.db()
    changed, failed, red_x, waiting = 0, [], [], []
    for pid in ids:
        rec = active_record(db.connection(), pid)
        if rec is None:
            failed.append(failure(pid, ErrorCode.NOT_FOUND, "the photo is not in the vault"))
            continue
        if rec["purged_timestamp"]:
            failed.append(failure(pid, ErrorCode.CONFLICT, "its file was erased and cannot come back"))
            continue
        try:
            src = storage.resolve(db, rec["vault_root_id"], rec["relative_vault_path"])
            dst = storage.resolve(db, rec["archive_root_id"], rec["relative_archive_path"])

            back: Any = {"waiting": False, "red_x": False}

            def write(conn: Any, rec: Any = rec, pid: int = pid) -> None:
                nonlocal back
                conn.execute("UPDATE DeletedFiles SET is_restored = 1, restore_timestamp = ? WHERE id = ?",
                             (utc_now(), rec["id"]))
                audit_route.record_change(ctx, conn, "photo", pid, "vault", {"deleted_id": rec["id"]}, None,
                                          undoes_change_id=_vault_change(conn, pid, rec["id"]))
                back = archive.run_back_to_waiting(ctx, pid)    # rejected from an import: it waits there again
            _moved(src, dst, write)
        except ServiceError as exc:
            failed.append(failure(pid, ErrorCode.EXTERNAL_FAILED, exc.message))
            continue
        except OSError as exc:
            failed.append(failure(pid, ErrorCode.EXTERNAL_FAILED, _disk_error(exc).message))
            continue
        changed += 1
        if back["waiting"]:
            waiting.append(pid)
            if back["red_x"]:                   # the operator had marked it before rejecting it: as it was
                continue
        if not keep_red_x and db.query_one(
                "SELECT 1 FROM TriageActions WHERE photo_id = ? AND action_type = 'delete' "
                "AND unmarked_timestamp IS NULL", (pid,)):
            red_x.append(pid)
    if red_x:
        ratings.run_set_red_x(ctx, red_x, False)
    clips = {r[0] for r in db.query(live.PAIRED_CLIPS)} if waiting else set()      # a Live Photo is one photo
    return {"changed": changed, "failed": failed, "waiting": sum(p not in clips for p in waiting)}


def preview_purge(ctx: RequestContext) -> dict[str, Any]:
    row = runtime.db().query_one(
        "SELECT COUNT(*), COALESCE(SUM(file_size), 0), MIN(deletion_timestamp) FROM DeletedFiles "
        "WHERE COALESCE(is_restored, 0) = 0 AND purged_timestamp IS NULL AND photo_id IS NOT NULL")
    return {"files": row[0], "total_bytes": row[1], "oldest_deleted": row[2]}
