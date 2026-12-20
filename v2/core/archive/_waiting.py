"""Photos waiting for approval (Spec 3, Step 8 Import staging area; Spec 7, Waiting for approval).

What: list imports and photos waiting in the import staging area, approve
them into their date folders, reject them to the delete vault.
Why: with Review before archive on, nothing reaches the archive folders until
the operator approves it.
Outcome: approve and reject are jobs with a BatchResult; one bad photo never
stops the rest.

Rules:
- A waiting photo is a kept ImportStaging row with status Queued (Approved
  while its approval is being carried out). Its file sits in _Import/<session>/
  on the disk being filled (no sidecars beside it: CC-058), so approval is a move
  within that disk.
- Approval renames by the current template while Date-based file names is on.
- A date a person gives while the photo waits (review, CC-088) is in its ImportStaging row and DateEvidence, so
  approval files the photo under it, as a date a person decided.
- Bringing a rejected photo back from the delete vault puts it here again, never into the archive (CC-088).
- Rejection records the photo (so the vault can hold it), gives it the red X
  through C10 and sends it to the vault through C10's Delete marked photos.
"""
from __future__ import annotations

import json
import posixpath
from typing import TYPE_CHECKING, Any, Callable

from core.archive import _filing, _naming, _records, _store
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, JobId, Page, PhotoId, PhotoSummary
from core.db.connection import utc_now
import core.ratings.service as ratings
from core.shared import audit_route, date_unknown, live, runtime
from core.shared.jobs import JobHandle

if TYPE_CHECKING:
    from core.archive.service import BackToWaiting, WaitingImport, WaitingPhoto

MAX_IDS = 10_000


def list_imports(cursor: str | None, page_size: int | None) -> Page[WaitingImport]:
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    sql = ("SELECT i.session_id, i.start_timestamp, COALESCE(i.source_device, i.source_volume_label) AS name, "
           "COUNT(*) AS n FROM ImportStaging s JOIN ImportSession i ON i.session_id = s.session_id "
           f"WHERE s.status = 'Queued' AND s.is_kept = 1 AND {live.not_paired_clip('s.photo_id')}")
    args: list[Any] = []
    if pos:
        sql += " AND (i.start_timestamp, i.session_id) > (?, ?)"
        args += [pos["t"], pos["s"]]
    sql += " GROUP BY i.session_id ORDER BY i.start_timestamp, i.session_id LIMIT ?"
    rows = runtime.db().query(sql, [*args, size + 1])
    items: list[WaitingImport] = [{"session_id": r["session_id"], "started": r["start_timestamp"],
                                   "source_name": r["name"], "waiting": r["n"]} for r in rows[:size]]
    nxt = encode_cursor({"t": rows[size - 1][1], "s": rows[size - 1][0]}) if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt}


def _summary(row: Any) -> PhotoSummary:
    db = runtime.db()
    pid = row["photo_id"]
    marks = db.query_one("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (pid,))
    flags = {r[0] for r in db.query("SELECT action_type FROM TriageActions WHERE photo_id = ? "
                                    "AND unmarked_timestamp IS NULL", (pid,))}
    version = db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,))
    value = row["suggested_date"]
    taken = None
    family = _records.date_family(db.connection(), row)
    unknown = date_unknown.kind_of(family)
    if value:
        taken = {"value": value, "precision": row["date_precision"] or "time",
                 "source": "operator" if unknown else family or "os", "is_limit": bool(row["date_is_limit"])}
    return {"photo_id": pid, "file_name": row["original_filename"], "media_kind": row["media_kind"] or "photo",
            "taken": taken, "rating": marks["rating"] if marks else 0,
            "colour_label": marks["color_label"] if marks else None, "favourite": "favorite" in flags,
            "red_x": "delete" in flags, "review_status": "Pending" if _records.needs_look(row) else None,
            "date_level": row["date_level"], "stage": "queued", "date_unknown": unknown,
            "thumbnail_version": version[0] if version else 1, "file_hash": row["file_hash"] or ""}


def _target(row: Any, s: dict[str, Any]) -> tuple[str, str, str]:
    """(date folder, stem, extension) a waiting photo will be filed under."""
    value = _records.filed_date(row)
    folder = _naming.date_folder(value, s["layout"])
    if s["names_on"]:
        stem, ext = _naming.archive_name(s["template"], value, row["original_filename"])
    else:
        stem, ext = _naming.split_name(row["staging_relative_path"].rpartition("/")[2])
    return folder, stem, ext


def list_photos(session_id: str, cursor: str | None, page_size: int | None) -> Page[WaitingPhoto]:
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    _filing.session_row(session_id)
    db = runtime.db()
    s = _store.settings(db)
    rows = db.query("SELECT * FROM ImportStaging WHERE session_id = ? AND status = 'Queued' AND is_kept = 1 "
                    f"AND {live.not_paired_clip('photo_id')}", (session_id,))   # a Live Photo's clip goes with it
    keyed = sorted(((_target(r, s), r) for r in rows), key=lambda t: (t[0][0], t[1]["photo_id"]))
    if pos:
        keyed = [t for t in keyed if (t[0][0], t[1]["photo_id"]) > (pos["f"], pos["p"])]
    similar = {r[0] for r in db.query(
        "SELECT m.photo_id FROM SimilarGroupMembers m JOIN SimilarGroups g ON g.id = m.group_id "
        "WHERE g.kind = 'similar' AND g.status = 'open' AND g.session_id = ?", (session_id,))}
    albums = _albums(session_id)
    items: list[WaitingPhoto] = [
        {"photo": _summary(r), "date_folder": folder, "new_file_name": stem + ext, "reason": _records.reason_text(r),
         "has_similar": r["photo_id"] in similar,
         "staged_in": posixpath.dirname(r["staging_relative_path"].replace("\\", "/")),
         "album": albums(r["source_relative_path"])} for (folder, stem, ext), r in keyed[:size]]
    live.decorate(db.connection(), [i["photo"] for i in items])
    nxt = ""
    if len(keyed) > size:
        last = keyed[size - 1]
        nxt = encode_cursor({"f": last[0][0], "p": last[1]["photo_id"]})
    return {"items": items, "next_cursor": nxt, "total": len(rows)}


def _albums(session_id: str) -> Callable[[str | None], str | None]:
    """The folder-tree album a waiting photo joins, from its place in the source: the source's album,
    and the sub-album of its folder when there is one ("Grandma's albums › Tuscany 1982")."""
    db = runtime.db()
    src = db.query_one(
        "SELECT d.id, a.album_name FROM ImportSession i JOIN SourceDirectories d "
        "ON d.root_id = json_extract(i.source_directories, '$[0]') JOIN Albums a ON a.id = d.album_id "
        "WHERE i.session_id = ?", (session_id,))
    if src is None:
        return lambda _rel: None
    subs = {r[0]: r[1] for r in db.query(
        "SELECT s.relative_subdir_path, a.album_name FROM SourceDirectorySubAlbums s JOIN Albums a "
        "ON a.id = s.sub_album_id WHERE s.source_directory_id = ?", (src[0],))}

    def album(rel: str | None) -> str | None:
        folder = posixpath.dirname((rel or "").replace("\\", "/"))
        return f"{src[1]} › {subs[folder]}" if folder in subs else src[1]
    return album


def check_ids(photo_ids: list[PhotoId]) -> list[PhotoId]:
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    return list(dict.fromkeys(photo_ids))


def _waiting_row(pid: PhotoId, statuses: tuple[str, ...]) -> Any:
    db = runtime.db()
    marks = ",".join("?" * len(statuses))
    row = db.query_one(f"SELECT * FROM ImportStaging WHERE photo_id = ? AND is_kept = 1 AND status IN ({marks}) "
                       "ORDER BY id DESC LIMIT 1", (pid, *statuses))
    if row is not None:
        return row
    if db.query_one("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (pid,)) is None:
        raise not_found("photo", pid)
    raise ServiceError(ErrorCode.CONFLICT, "the photo is no longer waiting", {"id": pid})


def _approve_one(ctx: RequestContext, pid: PhotoId, s: dict[str, Any]) -> None:
    db = runtime.db()
    row = _waiting_row(pid, ("Queued", "Approved"))
    if row["status"] == "Queued":
        db.write(lambda c: c.execute("UPDATE ImportStaging SET status = 'Approved', status_timestamp = ? "
                                     "WHERE id = ?", (utc_now(), row["id"])))
    root_id, old_rel = row["staging_root_id"], row["staging_relative_path"]
    folder, stem, ext = _target(row, s)
    new_rel = _store.move_within(db, root_id, old_rel, folder, stem, ext)
    kind = db.query_one("SELECT kind FROM StorageRoots WHERE id = ?", (root_id,))[0]

    def record(conn: Any) -> None:
        _records.write_archived(conn, row, root_id, new_rel, kind, 0)
        conn.execute("UPDATE ImportStaging SET status = 'Archived', status_timestamp = ? WHERE id = ?",
                     (utc_now(), row["id"]))
        audit_route.record_changes(ctx, conn, [("photo", pid, "stage", "queued", "archived"),
                                               ("photo", pid, "relative_path", old_rel, new_rel)])
    try:
        db.write(record)
    except BaseException:
        _store.undo_move(db, root_id, new_rel, old_rel)
        raise


def _reject_one(ctx: RequestContext, pid: PhotoId) -> None:
    db = runtime.db()
    row = _waiting_row(pid, ("Queued",))
    kind = db.query_one("SELECT kind FROM StorageRoots WHERE id = ?", (row["staging_root_id"],))[0]

    def record(conn: Any) -> None:     # the vault holds archive records, so the photo is recorded where it waits
        _records.write_archived(conn, row, row["staging_root_id"], row["staging_relative_path"], kind, 0,
                                flag=False)
        conn.execute("UPDATE ImportStaging SET status = 'Rejected', status_timestamp = ? WHERE id = ?",
                     (utc_now(), row["id"]))
        audit_route.record_change(ctx, conn, "photo", pid, "stage", "queued", "rejected")
    db.write(record)
    marked = db.query_one("SELECT 1 FROM TriageActions WHERE photo_id = ? AND action_type = 'delete' "
                          "AND unmarked_timestamp IS NULL", (pid,))
    if marked is None:
        ratings.run_set_red_x(ctx, [pid], True)
    result = ratings.delete_red_x_photos(ctx, [pid])
    if result["failed"]:
        f = result["failed"][0]
        back = back_to_waiting(ctx, pid)        # its file never left: it still waits, it is not in the archive
        if back["waiting"] and not back["red_x"]:
            ratings.run_set_red_x(ctx, [pid], False)
        raise ServiceError(ErrorCode(f["code"]), f"could not move it to the delete vault: {f['reason']}")


def back_to_waiting(ctx: RequestContext, pid: PhotoId) -> BackToWaiting:
    """A rejected photo whose file is back in the import staging area waits for approval again (CC-088).

    Takes back what _reject_one recorded, in the caller's transaction: the archive record (and what points to
    it) goes, the photo's import row is Queued again, and the history says so. red_x: the photo had the red X
    before it was rejected, so it keeps it. waiting False: the photo was not rejected from an import."""
    no: BackToWaiting = {"waiting": False, "red_x": False}

    def put_back(conn: Any) -> BackToWaiting:
        row = conn.execute("SELECT * FROM ImportStaging WHERE photo_id = ? AND is_kept = 1 AND status = 'Rejected' "
                           "AND file_hash IS NOT NULL ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
        if row is None:
            return no
        u = conn.execute("SELECT * FROM UniquePhotos WHERE file_hash = ? AND photo_id = ?",
                         (row["file_hash"], pid)).fetchone()
        if u is None or (u["root_id"], u["relative_path"]) != (row["staging_root_id"], row["staging_relative_path"]):
            return no
        rejected = conn.execute(
            "SELECT id FROM ChangeLog WHERE target_type = 'photo' AND target_id = ? AND field = 'stage' "
            "AND new_value = ? ORDER BY id DESC LIMIT 1", (str(pid), json.dumps("rejected"))).fetchone()
        since = rejected[0] if rejected else 0
        marked_by_reject = conn.execute(
            "SELECT 1 FROM ChangeLog WHERE target_type = 'photo' AND target_id = ? AND field = 'red_x' AND id > ?",
            (str(pid), since)).fetchone() is not None
        conn.execute("UPDATE TriageActions SET file_hash = NULL WHERE file_hash = ?", (row["file_hash"],))
        conn.execute("DELETE FROM DeletedFiles WHERE file_hash = ? AND photo_id = ?", (row["file_hash"], pid))
        conn.execute("DELETE FROM FileLocations WHERE file_hash = ?", (row["file_hash"],))
        conn.execute("DELETE FROM UniquePhotos WHERE file_hash = ?", (row["file_hash"],))
        conn.execute("UPDATE ImportStaging SET status = 'Queued', status_timestamp = ? WHERE id = ?",
                     (utc_now(), row["id"]))
        audit_route.record_change(ctx, conn, "photo", pid, "stage", "rejected", "queued",
                                  undoes_change_id=rejected[0] if rejected else None)
        return {"waiting": True, "red_x": not marked_by_reject}
    return runtime.db().write(put_back)


def _decide(handle: JobHandle) -> BatchResult:
    """Approve or reject each photo. The result counts photos as Waiting for approval shows them: a Live
    Photo is one, and a clip that could not follow its still is told as that photo's failure (CC-085)."""
    ctx, approve = handle.ctx, handle.params["approve"]
    ids: list[int] = handle.params["photo_ids"]
    s = _store.settings(runtime.db())
    chosen = set(ids)
    still_of = {clip: still for still, clip in live.motion_of(runtime.db().connection(), ids).items() if clip in chosen}
    changed, filed = 0, []
    failed: list[Failure] = []
    for i, pid in enumerate(ids, 1):
        if handle.should_stop():
            break
        try:
            if approve:
                _approve_one(ctx, pid, s)
                filed.append(pid)
            else:
                _reject_one(ctx, pid)
            changed += pid not in still_of
        except (ServiceError, OSError) as exc:
            code = exc.code if isinstance(exc, ServiceError) else ErrorCode.EXTERNAL_FAILED
            reason = getattr(exc, "message", None) or str(exc)
            if pid not in still_of:
                failed.append({"id": pid, "code": str(code), "reason": reason})
            elif all(f["id"] != still_of[pid] for f in failed):
                failed.append({"id": still_of[pid], "code": str(code),
                               "reason": f"its Live Photo movement stayed behind: {reason}"})
        if i % 100 == 0:
            handle.progress(i, len(ids))
    handle.progress(len(ids), len(ids))
    _filing.after_filing(ctx, filed, [])
    return {"changed": changed, "failed": failed}


def submit(ctx: RequestContext, photo_ids: list[PhotoId], approve: bool) -> JobId:
    ids = check_ids(photo_ids)
    job_type = "approve_staged" if approve else "reject_staged"
    runtime.jobs().register(job_type, _decide)
    return runtime.jobs().submit(ctx, job_type, {"photo_ids": ids, "approve": approve})
