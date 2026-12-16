"""Filing at import: steps 8 and 10 and the end of an import (CC-001).

What: run_file_step copies each kept copy into its date folder (review off)
or into the import staging area (review on), verified by reading the copy
back, with its large sidecars beside it (CC-006); run_finish_step makes the folder-tree album, deletes Move originals
whose copies were verified, and records the import's one audit entry.
Why: the moment an import finishes the app holds a checked copy of every
file, and nothing reaches the date folders unapproved when review is on
(Spec 3, Step 8 Import staging area; Step 10).
Outcome: ImportStaging rows move from step 'merged' to 'filed' (or 'failed'
with a problem), with status Archived or Queued.

Rules:
- A source file is only read. The single exception is Move, in run_finish_step:
  an original is deleted only when its copy was read back and matched
  (move_verified), only when every file of the session is done, and only when
  it still has the size that was imported.
- One bad file never stops the rest; it gets step 'failed' and a problem.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import core.albums.service as albums
import core.places.service as places
import core.similar.service as similar
from core.archive import _naming, _records, _sidecars, _store
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.contracts.shapes import Failure, StepProgress
from core.db.connection import utc_now
import core.filewriter.service as filewriter
import core.images.service as images
from core.shared import audit_route, features, runtime, storage

SIMILAR_BATCH = 10_000          # start_find_similar takes at most this many photos


def session_row(session_id: str) -> Any:
    row = runtime.db().query_one("SELECT * FROM ImportSession WHERE session_id = ?", (session_id,))
    if row is None:
        raise not_found("import", session_id)
    return row


def review_on(session: Any) -> bool:
    if session["review_before_archive"] is not None:
        return bool(session["review_before_archive"])
    return features.is_on(runtime.db(), "review_before_archive")


def staging_folder(session_id: str) -> str:
    return storage.join_relative(_store.STAGING_FOLDER, storage.safe_name(session_id))


def _fail(row_id: int, exc: Exception) -> Failure:
    code = exc.code if isinstance(exc, ServiceError) else ErrorCode.EXTERNAL_FAILED
    reason = exc.message if isinstance(exc, ServiceError) else str(exc)
    runtime.db().write(lambda c: c.execute(
        "UPDATE ImportStaging SET step = 'failed', problem = ? WHERE id = ?", (reason, row_id)))
    return {"id": row_id, "code": str(code), "reason": reason}


def _set_filed(conn: Any, row_id: int, status: str, **cols: Any) -> None:
    sets = "".join(f", {k} = ?" for k in cols)
    conn.execute(f"UPDATE ImportStaging SET status = ?, status_timestamp = ?, step = 'filed', problem = NULL{sets} "
                 "WHERE id = ?", (status, utc_now(), *cols.values(), row_id))


def _file_one(row: Any, session: Any, review: bool, s: dict[str, Any]) -> str:
    """File one kept copy. Returns its new status."""
    db = runtime.db()
    if row["photo_id"] is None or not row["file_hash"]:
        raise ServiceError(ErrorCode.CONFLICT, "the file has no photo ID or hash yet")
    device = session["source_device"]
    there = db.query_one("SELECT root_id, relative_path FROM UniquePhotos WHERE file_hash = ?", (row["file_hash"],))
    if there is not None:
        placed = _sidecars.place(db, row["id"], there["root_id"], there["relative_path"]) \
            if there["root_id"] is not None and there["relative_path"] else []

        def already(conn: Any) -> None:     # the same file is in the archive: only its large sidecars to copy
            _records.add_folder(conn, row, device, original=True)
            _sidecars.record(conn, placed)
            _set_filed(conn, row["id"], "Archived")
        try:
            db.write(already)
        except BaseException:
            _sidecars.discard(db, placed)
            raise
        return "Archived"
    source = _source(db, row)
    if not source.is_file():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the original file could not be found")
    value = row["suggested_date"]
    folder = _naming.date_folder(value, s["layout"])
    kind = _store.root_kind(row["media_kind"], s)
    root_id = _store.choose_root(db, kind, folder[:4], row["file_size"] or source.stat().st_size)
    stem, ext = _naming.archive_name(s["template"] if s["names_on"] else None, value, row["original_filename"])
    if review:
        folder = storage.join_relative(staging_folder(row["session_id"]), folder)
    rel = _store.copy_verified(db, source, root_id, folder, stem, ext, row["file_hash"])
    try:
        placed = _sidecars.place(db, row["id"], root_id, rel)     # large sidecars go beside it (CC-006)
    except BaseException:
        storage.resolve(db, root_id, rel).unlink(missing_ok=True)
        raise

    def record(conn: Any) -> str:
        _records.write_photo_info(conn, row, device)
        _sidecars.record(conn, placed)
        if review:
            _set_filed(conn, row["id"], "Queued", staging_root_id=root_id, staging_relative_path=rel)
            return "Queued"
        _records.write_archived(conn, row, root_id, rel, kind, s["spot_check_rate"])
        _set_filed(conn, row["id"], "Archived", move_verified=1 if session["originals_mode"] == "move" else 0)
        return "Archived"
    try:
        return db.write(record)
    except BaseException:
        storage.resolve(db, root_id, rel).unlink(missing_ok=True)
        _sidecars.discard(db, placed)
        raise


def file_step(ctx: RequestContext, session_id: str, limit: int) -> StepProgress:
    db = runtime.db()
    session = session_row(session_id)
    review = review_on(session)
    s = _store.settings(db)
    rows = db.query("SELECT * FROM ImportStaging WHERE session_id = ? AND step = 'merged' ORDER BY id LIMIT ?",
                    (session_id, max(1, limit)))
    failed: list[Failure] = []
    archived: list[int] = []
    queued: list[int] = []
    done = 0
    for row in rows:
        try:
            if row["is_kept"]:
                status = _file_one(row, session, review, s)
                (queued if status == "Queued" else archived).append(row["photo_id"])
            else:
                def also_found(conn: Any, row: Any = row) -> None:
                    if row["photo_id"] is not None:
                        _records.add_folder(conn, row, session["source_device"], original=False)
                    conn.execute("UPDATE ImportStaging SET step = 'filed' WHERE id = ?", (row["id"],))
                db.write(also_found)
            done += 1
        except (ServiceError, OSError) as exc:
            failed.append(_fail(row["id"], exc))
    after_filing(ctx, archived, queued)
    remaining = db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND step = 'merged'",
                             (session_id,))[0]
    return {"done": done, "remaining": remaining, "failed": failed}


def after_filing(ctx: RequestContext, archived: list[int], queued: list[int]) -> None:
    """Ask C6 to write the photo ID, original folder and (for dates needing no look) the date into the
    archive files, and C7 to make thumbnails. Their failures never undo the filing."""
    db = runtime.db()
    if archived:
        marks = ",".join("?" * len(archived))
        sure = [r[0] for r in db.query(
            f"SELECT DISTINCT photo_id FROM UniquePhotos WHERE photo_id IN ({marks}) AND date_reliable = 1", archived)]
        calls = [(archived, ["photo_id", "original_folder"]), (sure, ["date"])]
        for ids, fields in calls:
            if ids:
                try:
                    filewriter.run_queue_writes(ctx, ids, fields)
                except ServiceError:
                    pass
    if archived or queued:
        try:
            images.run_make_thumbnails(ctx, list(dict.fromkeys(archived + queued)))
        except ServiceError:
            pass


# -- end of import ----------------------------------------------------------------


def _top_folder(folders: list[str]) -> str | None:
    """The common top folder of a folder tree, or None when every photo came from one folder."""
    if len(set(folders)) < 2:
        return None
    split = [f.rstrip("/").split("/") for f in folders]
    common: list[str] = []
    for parts in zip(*split):
        if len(set(parts)) != 1:
            break
        common.append(parts[0])
    top = "/".join(common)
    return top if top.strip("/") else None


def _source(db: Any, row: Any) -> Path:
    """Where the original is on this machine: its source root and relative path (CC-002); the
    history path only for rows imported before those columns existed."""
    if row["source_root_id"] is not None and row["source_relative_path"]:
        return storage.resolve(db, row["source_root_id"], row["source_relative_path"])
    return Path(row["source_path"])


def _delete_originals(session_id: str) -> tuple[int, list[Failure]]:
    db = runtime.db()
    deleted, failed = 0, []
    rows = db.query("SELECT s.id, s.source_path, s.source_root_id, s.source_relative_path, s.file_size, u.root_id, "
                    "u.relative_path FROM ImportStaging s "
                    "JOIN UniquePhotos u ON u.file_hash = s.file_hash WHERE s.session_id = ? AND s.status = 'Archived' "
                    "AND s.move_verified = 1 AND s.original_deleted = 0", (session_id,))
    for r in rows:
        try:
            if not storage.resolve(db, r["root_id"], r["relative_path"]).is_file():
                raise ServiceError(ErrorCode.CONFLICT, "the archive copy is missing; the original is kept")
            source = _source(db, r)
            if source.is_file():
                if r["file_size"] is not None and source.stat().st_size != r["file_size"]:
                    raise ServiceError(ErrorCode.CONFLICT, "the original changed since import; it is kept")
                os.unlink(source)
            db.write(lambda c, i=r["id"]: c.execute(
                "UPDATE ImportStaging SET original_deleted = 1 WHERE id = ?", (i,)))
            deleted += 1
        except (ServiceError, OSError) as exc:
            code = exc.code if isinstance(exc, ServiceError) else ErrorCode.EXTERNAL_FAILED
            failed.append({"id": r["id"], "code": str(code), "reason": getattr(exc, "message", None) or str(exc)})
    return deleted, failed


def _totals(session_id: str) -> dict[str, int]:
    counts = {r[0]: r[1] for r in runtime.db().query(
        "SELECT status, COUNT(*) FROM ImportStaging WHERE session_id = ? GROUP BY status", (session_id,))}
    one = runtime.db().query_one(
        "SELECT COUNT(*), SUM(step = 'failed'), SUM(original_deleted) FROM ImportStaging WHERE session_id = ?",
        (session_id,))
    return {"found": one[0], "added": counts.get("Archived", 0), "waiting": counts.get("Queued", 0),
            "not_kept": counts.get("NotKept", 0), "filtered": counts.get("Filtered", 0),
            "skipped": counts.get("Skipped", 0), "unpaired": counts.get("Unpaired", 0),
            "rejected": counts.get("Rejected", 0), "failed": one[1] or 0, "originals_deleted": one[2] or 0}


def _after_import(ctx: RequestContext, session: Any) -> list[Failure]:
    """Hand the import to places (camera GPS, place names) and, when the after-import setting is on and
    review is off, to similar photos. Their refusals are reported, never undo the import."""
    db, sid = runtime.db(), session["session_id"]
    failed: list[Failure] = []
    try:
        places.run_record_import_places(ctx, sid)
    except ServiceError as exc:
        failed.append({"id": sid, "code": str(exc.code), "reason": f"places: {exc.message}"})
    on = db.query_one("SELECT similar_on_import FROM DatabaseMetadata WHERE id = 1")
    if review_on(session) or not (on and on[0]) or not features.is_on(db, "similar_photos"):
        return failed
    ids = [r[0] for r in db.query("SELECT DISTINCT photo_id FROM ImportStaging WHERE session_id = ? AND is_kept = 1 "
                                  "AND status = 'Archived' AND photo_id IS NOT NULL ORDER BY photo_id", (sid,))]
    for start in range(0, len(ids), SIMILAR_BATCH):
        try:
            similar.start_find_similar(ctx, scope="photos", photo_ids=ids[start:start + SIMILAR_BATCH])
        except ServiceError as exc:
            failed.append({"id": sid, "code": str(exc.code), "reason": f"similar photos: {exc.message}"})
            break
    return failed


def finish_step(ctx: RequestContext, session_id: str) -> StepProgress:
    db = runtime.db()
    session = session_row(session_id)
    if db.query_one("SELECT 1 FROM ChangeLog WHERE target_type = 'import_session' AND target_id = ? AND field = 'import'",
                    (session_id,)) is not None:
        return {"done": 0, "remaining": 0, "failed": []}       # already finished
    failed: list[Failure] = []
    folders = [_records.folder_of(r[0]) for r in db.query(
        "SELECT source_path FROM ImportStaging WHERE session_id = ? AND is_kept = 1 AND status IN ('Archived', 'Queued')",
        (session_id,))]
    album_id = None
    top = _top_folder(folders)
    if top:
        try:
            album_id = albums.create_folder_tree_album(ctx, session_id, top)["album_id"]
        except ServiceError as exc:
            failed.append({"id": session_id, "code": str(exc.code), "reason": f"folder-tree album: {exc.message}"})
    unfinished = db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND status = 'Staged' "
                              "AND step NOT IN ('filed', 'failed')", (session_id,))[0]
    deleted = 0
    if session["originals_mode"] == "move":
        if unfinished:
            failed.append({"id": session_id, "code": str(ErrorCode.CONFLICT),
                           "reason": f"{unfinished} files are not finished; no original was deleted"})
        else:
            deleted, bad = _delete_originals(session_id)
            failed += bad
    failed += _after_import(ctx, session)
    totals: dict[str, Any] = {**_totals(session_id), "album_id": album_id}
    db.write(lambda c: audit_route.record_import(ctx, c, session_id, totals))
    return {"done": deleted, "remaining": 0, "failed": failed}
