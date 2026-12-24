"""Owners, new file revisions and pure folder moves (CC-004 items 3, 5 and 6).

What: set_photo_owner changes PhotoIds.owner_id; add_revision puts a new file in
place of an archived photo's file and moves the old one to the Prior Revision
Archive; move_files moves archive files to other folders on their disk.
Why: check-in (L5), Apply rotations (C12) and merge's replace-a-file (C4) all
change an archive file, and storage's undo of Move into standard layout (L7)
puts files back; only the archive writer moves archive files.
Outcome: each change is recorded through the audit route; a file on disk and
its record never disagree (a failed database write puts the files back).

Rules:
- The given file of a revision is only read; it is copied, read back and checked.
- The old file is copied to the Prior Revision Archive and checked before it is
  removed from the archive folder, so no moment exists without a checked copy.
- A folder move keeps the file's name and disk; a name already taken there is CONFLICT.
"""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import core.filewriter.service as filewriter
import core.images.service as images
from core.archive import _naming, _store
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import BatchResult, Failure
from core.db.connection import utc_now
from core.shared import audit_route, photo_files, runtime, storage

if TYPE_CHECKING:
    from core.archive.service import ArchiveMove

MAX_IDS = 10_000
REASONS = ("check_in", "apply_rotations", "replace_copy", "metadata_upgrade", "edited_version")

# The photo's current revision with a file (the one no newer revision points back to).
_CURRENT = ("SELECT * FROM UniquePhotos u WHERE u.photo_id = ? AND NOT EXISTS "
            "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
            "ORDER BY u.revision_timestamp DESC, u.rowid DESC LIMIT 1")


def _fail(pid: Any, code: ErrorCode, reason: str) -> Failure:
    return {"id": pid, "code": str(code), "reason": reason}


def _in_vault(db: Any, photo_id: int) -> bool:
    return db.query_one("SELECT 1 FROM DeletedFiles WHERE photo_id = ? AND COALESCE(is_restored, 0) = 0",
                        (photo_id,)) is not None


# -- owners ----------------------------------------------------------------------------------

def set_photo_owner(ctx: RequestContext, photo_ids: Any, person_id: Any) -> BatchResult:
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    db = runtime.db()
    if db.query_one("SELECT 1 FROM People WHERE person_id = ?", (person_id,)) is None:
        raise not_found("person", person_id)
    result: BatchResult = {"changed": 0, "failed": []}

    def write(conn: Any) -> None:            # one transaction: one Undo step
        for pid in dict.fromkeys(photo_ids):
            row = conn.execute("SELECT owner_id FROM PhotoIds WHERE photo_id = ?", (pid,)).fetchone()
            if row is None or _in_vault(db, pid):
                result["failed"].append(_fail(pid, ErrorCode.NOT_FOUND, "no photo with that ID in the archive"))
            elif row[0] != person_id:
                conn.execute("UPDATE PhotoIds SET owner_id = ? WHERE photo_id = ?", (person_id, pid))
                audit_route.record_change(ctx, conn, "photo", pid, "owner_id", row[0], person_id)
                result["changed"] += 1
    db.write(write)
    return result


# -- revisions -------------------------------------------------------------------------------

def _prior_root(ctx: RequestContext) -> int:
    """The prior revisions root in use, made beside the archive folder when there is none (CC-026).
    PRECONDITION_FAILED (needs choose_folder or locate) when it cannot be made or used."""
    import core.storage.service as storage_roots      # here: storage's layout utility imports this module
    return int(storage_roots.get_root_in_use(ctx, "prior_revision")["root"]["root_id"])


def _current_for_revision(db: Any, photo_id: Any) -> Any:
    if db.query_one("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (photo_id,)) is None:
        raise not_found("photo", photo_id)
    if _in_vault(db, photo_id):
        raise ServiceError(ErrorCode.CONFLICT, "the photo is in the delete vault", {"photo_id": photo_id})
    cur = db.query_one(_CURRENT, (photo_id,))
    if cur is None or cur["relative_path"] is None or cur["root_id"] is None \
            or cur["relative_path"].startswith(_store.STAGING_FOLDER + "/"):
        if db.query_one("SELECT 1 FROM ImportStaging WHERE photo_id = ? AND status = 'Queued'", (photo_id,)):
            raise ServiceError(ErrorCode.CONFLICT, "the photo is waiting for approval", {"photo_id": photo_id})
        raise not_found("photo", photo_id)
    return cur


def _copy_checked(src: Path, dst: Path, expected: str) -> None:
    """Copy src to dst (a new name) and read it back; EXTERNAL_FAILED and nothing left on a mismatch."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(src, dst)
        if _store.sha256(dst) != expected:
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the copy did not read back the same", {"file": dst.name})
    except BaseException:
        dst.unlink(missing_ok=True)
        raise


def add_revision(ctx: RequestContext, photo_id: Any, root_id: Any, relative_path: Any, reason: Any) -> str:
    rel_given = storage.check_relative_path(relative_path)
    if reason not in REASONS:
        raise invalid("reason", f"must be one of {', '.join(REASONS)}")
    with photo_files.held([photo_id] if isinstance(photo_id, int) else []):    # no write or move meanwhile
        new_hash, changed = _add_revision(ctx, photo_id, root_id, rel_given, reason)
    if changed:
        for after in (lambda: images.run_make_thumbnails(ctx, [photo_id]),
                      lambda: filewriter.run_queue_writes(ctx, [photo_id], ["photo_id"])):
            try:
                after()
            except ServiceError:
                pass                                      # never undoes the revision
    return new_hash


def _add_revision(ctx: RequestContext, photo_id: Any, root_id: Any, rel_given: str, reason: str) -> tuple[str, bool]:
    db = runtime.db()
    cur = _current_for_revision(db, photo_id)
    given = storage.resolve(db, root_id, rel_given)          # NOT_FOUND root, PRECONDITION_FAILED no location
    if not given.is_file():
        raise ServiceError(ErrorCode.NOT_FOUND, "the new file could not be found", {"relative_path": rel_given})
    old_path = storage.resolve(db, cur["root_id"], cur["relative_path"])
    if not old_path.is_file():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the photo's archive file is missing",
                           {"relative_path": cur["relative_path"]})
    try:
        new_hash = _store.sha256(given)
        if new_hash == cur["file_hash"]:
            return str(cur["file_hash"]), False
        if db.query_one("SELECT 1 FROM UniquePhotos WHERE file_hash = ?", (new_hash,)) is not None:
            raise ServiceError(ErrorCode.CONFLICT, "that file is already in the archive", {"file_hash": new_hash})
        prior_id = _prior_root(ctx)
        folder, _, name = cur["relative_path"].rpartition("/")
        stem, ext = _naming.split_name(name)
        prior_rel = storage.join_relative(folder, _naming.free_name(stem, ext, _store.used_names(db, prior_id, folder)))
        prior_path = storage.resolve(db, prior_id, prior_rel)
        incoming = old_path.with_name(f".{uuid.uuid4().hex}.part")
        _copy_checked(given, incoming, new_hash)
        try:
            _copy_checked(old_path, prior_path, _store.sha256(old_path))
        except BaseException:
            incoming.unlink(missing_ok=True)
            raise
        os.replace(incoming, old_path)                    # the new file takes the old one's place
    except OSError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the archive disk failed: {exc.strerror or exc}") from exc
    size = old_path.stat().st_size

    def record(conn: Any) -> None:
        # the row as it is now, inside this transaction: a decision (a date...) made while the file was
        # copied is carried over to the new revision, never left behind on the old one
        now = conn.execute("SELECT * FROM UniquePhotos WHERE file_hash = ?", (cur["file_hash"],)).fetchone()
        if now is None or (now["root_id"], now["relative_path"]) != (cur["root_id"], cur["relative_path"]) \
                or conn.execute("SELECT 1 FROM UniquePhotos WHERE revised_photo = ?", (cur["file_hash"],)).fetchone():
            raise ServiceError(ErrorCode.CONFLICT, "the photo's file changed while its new revision was made",
                               {"photo_id": photo_id})
        cols = [r[1] for r in conn.execute("PRAGMA table_info(UniquePhotos)")]
        new = {c: now[c] for c in cols}
        new.update(file_hash=new_hash, file_size=size, revised_photo=cur["file_hash"], revision_reason=reason,
                   revision_timestamp=utc_now(), content_hash=None, perceptual_hash=None, video_content_hash=None)
        conn.execute(f"INSERT INTO UniquePhotos ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                     [new[c] for c in cols])
        conn.execute("UPDATE UniquePhotos SET root_id = ?, relative_path = ?, storage_type = 'prior_revision' "
                     "WHERE file_hash = ?", (prior_id, prior_rel, cur["file_hash"]))
        # The contract's "thumbnail version goes up": C7 raises it only for a changed edit state of the
        # same file, so the archive raises it here (see the report's request on PhotoIds.thumbnail_version).
        version = conn.execute("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (photo_id,)).fetchone()[0]
        conn.execute("UPDATE PhotoIds SET thumbnail_version = ? WHERE photo_id = ?", (version + 1, photo_id))
        audit_route.record_change(ctx, conn, "photo", photo_id, "thumbnail_version", version, version + 1)
        audit_route.record_change(ctx, conn, "photo", photo_id, "file_hash",
                                  {"file_hash": cur["file_hash"], "prior_root_id": prior_id,
                                   "prior_relative_path": prior_rel},
                                  {"file_hash": new_hash, "reason": reason})
    try:
        db.write(record)
    except BaseException:
        os.replace(prior_path, old_path)                  # the old file back where it was
        raise
    return new_hash, True


# -- pure folder moves -----------------------------------------------------------------------

def move_files(ctx: RequestContext, moves: Any) -> BatchResult:
    if not isinstance(moves, list) or not moves:
        raise invalid("moves", "at least one move is needed")
    db = runtime.db()
    changed, failed = 0, []
    for m in moves:
        pid = m.get("photo_id") if isinstance(m, dict) else None
        with photo_files.held([pid] if isinstance(pid, int) else []):   # no write into the file meanwhile
            if _move_one(ctx, db, m, pid, failed):
                changed += 1
    return {"changed": changed, "failed": failed}


def _move_one(ctx: RequestContext, db: Any, m: Any, pid: Any, failed: list[Failure]) -> bool:
    """One folder move; False when it failed (listed in failed) or there was nothing to do."""
    try:
        folder = storage.check_relative_path(m.get("folder") if isinstance(m, dict) else None)
    except ServiceError as exc:
        failed.append(_fail(pid, ErrorCode.INVALID_INPUT, exc.message))
        return False
    cur = db.query_one(_CURRENT, (pid,)) if isinstance(pid, int) and not _in_vault(db, pid) else None
    if cur is None or cur["root_id"] is None or cur["relative_path"] is None:
        failed.append(_fail(pid, ErrorCode.NOT_FOUND, "no archived photo with that ID"))
        return False
    old_rel = cur["relative_path"]
    old_folder, _, name = old_rel.rpartition("/")
    if old_folder == folder:
        return False
    new_rel = storage.join_relative(folder, name)
    try:
        old, new = storage.resolve(db, cur["root_id"], old_rel), storage.resolve(db, cur["root_id"], new_rel)
        if new.exists() or name.lower() in _store.used_names(db, cur["root_id"], folder):
            raise ServiceError(ErrorCode.CONFLICT, f"another file is already named {name} there")
        if not old.is_file():
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the archive file is missing")
        new.parent.mkdir(parents=True, exist_ok=True)
        os.rename(old, new)
    except (ServiceError, OSError) as exc:
        code = exc.code if isinstance(exc, ServiceError) else ErrorCode.EXTERNAL_FAILED
        failed.append(_fail(pid, code, getattr(exc, "message", None) or str(exc)))
        return False

    def record(conn: Any) -> None:
        conn.execute("UPDATE UniquePhotos SET relative_path = ? WHERE file_hash = ?", (new_rel, cur["file_hash"]))
        conn.execute("UPDATE UnreliableDates SET relative_archive_path = ? WHERE file_hash = ?",
                     (new_rel, cur["file_hash"]))
        conn.execute("INSERT INTO FileRenameHistory (file_hash, original_filename, renamed_filename, "
                     "rename_timestamp) VALUES (?,?,?,?)", (cur["file_hash"], cur["relative_path"], new_rel,
                                                             utc_now()))
        audit_route.record_change(ctx, conn, "photo", cur["photo_id"], "relative_path", cur["relative_path"],
                                  new_rel)
    try:
        db.write(record)
    except BaseException:
        os.rename(new, old)
        raise
    return True
