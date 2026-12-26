"""Filing at import: steps 8 and 10 and the end of an import (CC-001).

What: run_file_step copies each kept copy into its date folder (review off)
or into the import staging area (review on), verified by reading the copy
back (sidecars are absorbed, never copied: CC-058); run_finish_step makes the folder-tree album, deletes Move originals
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

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import core.albums.service as albums
import core.places.service as places
import core.similar.service as similar
from core.archive import _naming, _records, _store
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.contracts.shapes import Failure, StepProgress
from core.db.connection import utc_now
import core.filewriter.service as filewriter
import core.images.service as images
from core.shared import audit_route, damage, features, runtime, storage, workers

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


@dataclass
class _Filing:
    """One kept copy on its way into the archive: where it goes, and its checked temporary copies."""
    row: Any
    source: Path | None = None              # None: the same file is in the archive already
    root_id: int = 0
    kind: str = ""
    folder: str = ""
    stem: str = ""
    ext: str = ""
    photo_tmp: Path | None = None
    problem: Exception | None = None

    def drop(self) -> None:
        """Remove temporary copies that were not given a name."""
        if self.photo_tmp is not None:
            self.photo_tmp.unlink(missing_ok=True)
            self.photo_tmp = None


def _in_archive(db: Any, file_hash: str) -> Any:
    return db.query_one("SELECT root_id, relative_path FROM UniquePhotos WHERE file_hash = ?", (file_hash,))


def _plan(row: Any, review: bool, s: dict[str, Any], roots: dict[tuple[str, str], int]) -> _Filing:
    """Where one kept copy goes (one file at a time, in order). roots: the disk each (kind, year)
    went on earlier in this batch, as the database would show once those files are recorded."""
    db = runtime.db()
    if row["photo_id"] is None or not row["file_hash"]:
        raise ServiceError(ErrorCode.CONFLICT, "the file has no photo ID or hash yet")
    if _in_archive(db, row["file_hash"]) is not None:
        return _Filing(row)
    source = _source(db, row)
    if not source.is_file():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, damage.GONE)
    value = _records.filed_date(row)
    folder = _naming.date_folder(value, s["layout"])
    kind = _store.root_kind(row["media_kind"], s)
    year = _naming.layout_year(value)
    root_id = roots.get((kind, year)) or _store.choose_root(db, kind, year, row["file_size"] or source.stat().st_size)
    if year != "0000":
        roots[(kind, year)] = root_id
    stem, ext = _naming.archive_name(s["template"] if s["names_on"] else None, value, row["original_filename"])
    if review:
        folder = storage.join_relative(staging_folder(row["session_id"]), folder)
    return _Filing(row, source, root_id, kind, folder, stem, ext)


def _copy(f: Any) -> Any:
    """Copy and check a planned file under a temporary name (many at once). Sidecars are never copied into
    the archive: they are absorbed into the database at import (CC-058)."""
    if not isinstance(f, _Filing) or f.source is None:
        return f
    db = runtime.db()
    try:
        f.photo_tmp = _store.copy_to_part(db, f.source, f.root_id, f.folder, f.row["file_hash"])
    except (ServiceError, OSError) as exc:
        f.drop()
        f.problem = exc
    return f


def _file_already(row: Any, session: Any, there: Any) -> str:
    """The same file is in the archive: nothing to copy."""
    def already(conn: Any) -> None:
        _records.add_folder(conn, row, session["source_device"], original=True)
        _set_filed(conn, row["id"], "Archived")
    runtime.db().write(already)
    return "Archived"


def _file_one(f: _Filing, session: Any, review: bool, s: dict[str, Any]) -> str:
    """Name and record one copied file (one at a time, in order). Returns its new status."""
    db, row = runtime.db(), f.row
    if f.problem is not None:
        raise f.problem
    there = _in_archive(db, row["file_hash"])
    if there is not None:          # filed earlier in this batch, or before it was planned
        f.drop()
        return _file_already(row, session, there)
    if f.photo_tmp is None:        # was in the archive when planned, and is gone now
        raise ServiceError(ErrorCode.CONFLICT, "the archive changed while filing; try again")
    tmp, f.photo_tmp = f.photo_tmp, None
    try:
        rel = _store.claim_name(db, tmp, f.root_id, f.folder, f.stem, f.ext)
    except BaseException:
        f.drop()
        raise
    root_id = f.root_id

    def record(conn: Any) -> str:
        _records.write_photo_info(conn, row, session["source_device"])
        if review:
            _set_filed(conn, row["id"], "Queued", staging_root_id=root_id, staging_relative_path=rel)
            return "Queued"
        _records.write_archived(conn, row, root_id, rel, f.kind, s["spot_check_rate"])
        _set_filed(conn, row["id"], "Archived", move_verified=1 if session["originals_mode"] == "move" else 0)
        return "Archived"
    try:
        return db.write(record)
    except BaseException:
        storage.resolve(db, root_id, rel).unlink(missing_ok=True)
        raise


def file_step(ctx: RequestContext, session_id: str, limit: int) -> StepProgress:
    """Plan each file in turn, copy and check them side by side on the import's workers
    (core.shared.workers), then name and record them in turn, in the same order as one by one."""
    db = runtime.db()
    session = session_row(session_id)
    review = review_on(session)
    s = _store.settings(db)
    rows = db.query("SELECT * FROM ImportStaging WHERE session_id = ? AND step = 'merged' ORDER BY id LIMIT ?",
                    (session_id, max(1, limit)))
    roots: dict[tuple[str, str], int] = {}
    plans: list[Any] = []
    for row in rows:
        try:
            plans.append(_plan(row, review, s, roots) if row["is_kept"] else None)
        except (ServiceError, OSError) as exc:
            plans.append(exc)
    plans = workers.map(_copy, plans)
    failed: list[Failure] = []
    archived: list[int] = []
    queued: list[int] = []
    done = 0
    try:
        for row, plan in zip(rows, plans):
            try:
                if isinstance(plan, Exception):
                    raise plan
                if plan is not None:
                    status = _file_one(plan, session, review, s)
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
    finally:
        for plan in plans:                 # stopped part way: no temporary copy is left behind
            if isinstance(plan, _Filing):
                plan.drop()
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
        # A title or caption found only in a notes file (sidecar) goes into the library copy, never the source
        # (audit decision 3, 24 Dec 2026): the sidecar is not copied into the archive, so its words would be lost.
        noted = [r[0] for r in db.query(
            f"SELECT DISTINCT photo_id FROM MetadataResolutions WHERE photo_id IN ({marks}) "
            "AND field IN ('title', 'caption') AND source_kind = 'sidecar' AND value_taken IS NOT NULL", archived)]
        calls = [(archived, ["photo_id", "original_folder"]), (sure, ["date"]), (noted, ["title", "caption"])]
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
                    "AND s.move_verified = 1 AND s.original_deleted = 0 ORDER BY s.id", (session_id,))      # in order: imports/_query.py _just_removed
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


def _notes(session: Any) -> dict[str, Any]:
    try:
        notes = json.loads(session["notes"] or "{}")
    except (TypeError, ValueError):
        return {}
    return notes if isinstance(notes, dict) else {}


def wants_album(session: Any) -> bool:
    """Did the operator tick "Make an album from its folders" for this import's source (CC-064)? It is
    kept in the session's notes by C1; an import without it makes no album (CC-008's album is opt-in)."""
    return _notes(session).get("make_album") is True


def _tree_top(session: Any, folders: list[str]) -> str | None:
    """The folder the album is made for (CC-064): the source's own folder, so the album is found again by its
    source; None when no photo came from a folder below it. Without a known source, the photos' common folder."""
    root = None
    try:
        rid = json.loads(session["source_directories"] or "[]")[0]
        root = _records.folder_of(str(storage.root_location(runtime.db(), rid)) + "/x")
    except (TypeError, ValueError, IndexError, KeyError, ServiceError):
        root = None
    if root is None:
        return _top_folder(folders)
    low = root.lower()
    if any(f.lower().startswith(low + "/") for f in folders):
        return root
    return None if all(f.lower() == low for f in folders) else _top_folder(folders)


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
    top = _tree_top(session, folders) if wants_album(session) else None
    if top:
        try:
            album_id = albums.create_folder_tree_album(ctx, session_id, top, session["source_device"],
                                                       _notes(session).get("add_to_album"))["album_id"]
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


def replace_waiting_file(ctx: RequestContext, photo_id: int, copy_id: int) -> None:
    """Another copy of a photo still waiting for approval becomes the one that waits (CC-004 item 19, CC-094).

    The chosen copy's original is copied into the photo's place in the import staging area and read back; then,
    in one transaction, it is the kept copy (Queued, keep_reason operator) and the copy kept before is NotKept.
    Only then is the old staged file removed (it was the app's own copy; the original is never touched).
    Errors: CONFLICT when the photo no longer waits or the chosen original cannot be read; nothing changes."""
    from core.shared import photo_files
    db = runtime.db()
    with photo_files.held([photo_id]):
        old = db.query_one("SELECT * FROM ImportStaging WHERE photo_id = ? AND is_kept = 1 AND status = 'Queued' "
                           "ORDER BY id DESC LIMIT 1", (photo_id,))
        if old is None or old["staging_root_id"] is None or not old["staging_relative_path"]:
            raise ServiceError(ErrorCode.CONFLICT, "the photo is no longer waiting for approval", {"id": photo_id})
        new = db.query_one("SELECT * FROM ImportStaging WHERE id = ? AND photo_id = ?", (copy_id, photo_id))
        if new is None:
            raise not_found("copy", copy_id)
        source = _source(db, new)
        if not new["file_hash"] or not source.is_file():
            raise ServiceError(ErrorCode.CONFLICT, "the copy's original file can no longer be read",
                               {"copy_id": copy_id})
        root_id, old_rel = old["staging_root_id"], old["staging_relative_path"]
        folder = old_rel.rsplit("/", 1)[0] if "/" in old_rel else ""
        tmp = _store.copy_to_part(db, source, root_id, folder, new["file_hash"])
        stem = Path(old_rel).stem
        ext = Path(new["original_filename"] or source.name).suffix.lower() or Path(old_rel).suffix
        rel = _store.claim_name(db, tmp, root_id, folder, stem, ext)

        def record(conn: Any) -> None:
            now = utc_now()
            conn.execute("UPDATE ImportStaging SET is_kept = 0, keep_reason = NULL, status = 'NotKept', "
                         "status_timestamp = ?, staging_root_id = NULL, staging_relative_path = NULL WHERE id = ?",
                         (now, old["id"]))
            conn.execute("UPDATE ImportStaging SET is_kept = 1, keep_reason = 'operator', status = 'Queued', "
                         "status_timestamp = ?, step = ?, problem = NULL, staging_root_id = ?, "
                         "staging_relative_path = ? WHERE id = ?", (now, old["step"], root_id, rel, copy_id))
            audit_route.record_changes(ctx, conn, [("photo", photo_id, "kept_copy", old["id"], copy_id),
                                                   ("photo", photo_id, "relative_path", old_rel, rel)])
        try:
            db.write(record)
        except BaseException:
            storage.resolve(db, root_id, rel).unlink(missing_ok=True)
            raise
        storage.resolve(db, root_id, old_rel).unlink(missing_ok=True)
