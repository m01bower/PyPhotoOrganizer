"""Erase and forget completely (CC-041, D-46): a vault photo's file and every record of it go.

What: for one photo in the delete vault (its file erased or not), erase the vault file and its
prior revisions' files, and delete every row that names the photo, its staged import files or its
file hashes, so the app behaves as if it had never been imported.
Why: "Erase for good" keeps a record so the app knows the photo if it turns up again; the operator
also wants a way to leave nothing behind. A file imported again later comes in as a new photo.
Outcome: per photo ('changed', bytes freed) or ('failed', Failure). Import sessions keep their
totals; only their per-file rows for the photo go.

History: earlier ChangeLog entries that name the photo are deleted, not anonymised: an entry with
the photo's ID and values blanked out would say nothing useful and could not be undone, and the
point is that no trace of the photo is left. Entries that undid a deleted entry lose that link.
The job then records one plain entry, "N photos forgotten completely", with no names or hashes
(target job, field vault_forgotten).

Safety: one transaction per photo. Only photos with a DeletedFiles record that is not restored
qualify, so nothing in the live archive or a source folder is touched: the files erased are the
vault copy and prior revisions on a prior-revision disk. Each is first renamed aside, then the rows
go, and the renamed files are erased just before the commit; a file that cannot be renamed puts the
others back and leaves the photo as it was (failed, EXTERNAL_FAILED). Sidecar files filed beside
the photo in the archive are not erased (they are in the archive); their rows go.

Table writes outside the vault's own DeletedFiles are the CC-041 exception: forgetting is the one
write that must remove other modules' rows of a photo, in the same transaction.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import audit_route, runtime, storage
from core.vault._vault import active_record, failure

ASIDE = ".forgetting"


def _in(column: str, values: list[Any]) -> tuple[str, list[Any]]:
    """`column IN (?, ...)`, or a condition that is never true for no values."""
    if not values:
        return "0", []
    return f"{column} IN ({','.join('?' * len(values))})", list(values)


def _files(db: Any, rec: Any, pid: int) -> list[Path]:
    """The files to erase: the vault copy (unless already erased) and prior revisions on a prior-revision disk."""
    out = []
    if not rec["purged_timestamp"]:
        root = storage.root_location(db, rec["vault_root_id"])
        if not root.is_dir():
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the delete vault disk cannot be reached")
        out.append(storage.resolve(db, rec["vault_root_id"], rec["relative_vault_path"]))
    for r in db.query("SELECT u.root_id, u.relative_path FROM UniquePhotos u JOIN StorageRoots s ON s.id = u.root_id "
                      "WHERE u.photo_id = ? AND u.storage_type = 'prior_revision' AND s.kind = 'prior_revision'",
                      (pid,)):
        if not storage.root_location(db, r["root_id"]).is_dir():
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the prior revisions disk cannot be reached")
        out.append(storage.resolve(db, r["root_id"], r["relative_path"]))
    return [p for p in out if p.is_file()]


def _set_aside(files: list[Path]) -> list[tuple[Path, Path]]:
    """Rename each file aside; on a failure put back the ones moved and raise."""
    moved: list[tuple[Path, Path]] = []
    try:
        for f in files:
            aside = f.with_name(f.name + ASIDE)
            os.replace(f, aside)
            moved.append((f, aside))
    except OSError:
        _put_back(moved)
        raise
    return moved


def _put_back(moved: list[tuple[Path, Path]]) -> None:
    for f, aside in moved:
        if aside.exists():
            os.replace(aside, f)


def _remove_rows(conn: Any, pid: int) -> list[str]:
    """Delete every row of the photo (children first, for the foreign keys); returns its file hashes."""
    q = lambda sql, args=(): [r[0] for r in conn.execute(sql, args)]  # noqa: E731
    hashes = sorted({h for h in q("SELECT file_hash FROM UniquePhotos WHERE photo_id = ?", (pid,))
                     + q("SELECT file_hash FROM ImportStaging WHERE photo_id = ? AND file_hash IS NOT NULL", (pid,))
                     + q("SELECT file_hash FROM DeletedFiles WHERE photo_id = ? AND file_hash IS NOT NULL", (pid,))
                     + q("SELECT first_hash FROM PhotoIds WHERE photo_id = ?", (pid,)) if h})
    h_in = lambda col: _in(col, hashes)  # noqa: E731
    staged = q(f"SELECT id FROM ImportStaging WHERE photo_id = ? OR {h_in('file_hash')[0]}", (pid, *hashes))
    s_in = lambda col: _in(col, staged)  # noqa: E731
    sidecars = q(f"SELECT id FROM Sidecars WHERE photo_id = ? OR {s_in('staging_id')[0]}", (pid, *staged))
    c_in = lambda col: _in(col, sidecars)  # noqa: E731

    def delete(table: str, *conds: tuple[str, list[Any]]) -> None:
        where = " OR ".join(c for c, _ in conds)
        conn.execute(f"DELETE FROM {table} WHERE {where}", [a for _, args in conds for a in args])

    by_photo = ("photo_id = ?", [pid])
    _history(conn, pid, staged)
    outs = q("SELECT id FROM CheckOuts WHERE photo_id = ?", (pid,))
    delete("CheckOutFields", _in("check_out_id", outs))
    delete("CheckOuts", by_photo)
    delete("ExportLog", by_photo)
    delete("MetadataResolutions", by_photo, s_in("source_staging_id"), c_in("sidecar_id"))
    delete("MetadataEvidence", by_photo, s_in("staging_id"), c_in("sidecar_id"))
    delete("DateEvidence", by_photo, s_in("staging_id"))
    delete("EventClues", by_photo, s_in("staging_id"))
    delete("Sidecars", c_in("id"))
    conn.execute("UPDATE SimilarGroups SET pick_photo_id = NULL WHERE pick_photo_id = ?", (pid,))
    conn.execute("UPDATE PhotoGPS SET based_on_photo_id = NULL WHERE based_on_photo_id = ?", (pid,))
    for table in ("AlbumMembers", "AlbumCandidateMembers", "SimilarGroupMembers", "PhotoGPS", "PhotoMarks",
                  "PhotoTags", "PhotoEdits", "PhotoFields", "PhotoFolders", "PhotoIssues", "UnderwaterState",
                  "IPhoneEdits", "PendingFileWrites"):
        delete(table, by_photo)
    delete("PhotoLinks", by_photo, ("linked_photo_id = ?", [pid]))
    delete("LivePhotos", ("motion_id = ?", [pid]))                       # a Live Photo's clip (CC-075)
    conn.execute("UPDATE LivePhotos SET photo_id = NULL WHERE photo_id = ?", (pid,))
    for table in ("AlbumPhotos", "TriageActions", "UnreliableDates"):
        delete(table, by_photo, h_in("file_hash"))
    # rows kept by file hash: cloud copies, renames, upgrades, copies seen, the auto-import watcher, import detail
    for table in ("CloudSyncStatus", "CloudUploadQueue", "FileLocations", "FileRenameHistory", "PendingOperations"):
        delete(table, h_in("file_hash"))
    delete("MetadataUpgradeHistory", h_in("original_file_hash"), h_in("incoming_file_hash"))
    delete("DuplicateMapping", h_in("original_hash"))
    delete("ProcessedFiles", h_in("result_hash"))
    delete("FileProcessingLog", h_in("file_hash"), h_in("duplicate_of_hash"), h_in("content_duplicate_of_hash"),
           h_in("video_content_duplicate_of_hash"))
    delete("DeletedFiles", by_photo, h_in("file_hash"))
    delete("ImportStaging", _in("id", staged))
    delete("UniquePhotos", by_photo)
    delete("PhotoIds", by_photo)
    return hashes


def _history(conn: Any, pid: int, staged: list[int]) -> None:
    """Delete the ChangeLog entries that name the photo: its own, its import files', and album entries
    that carry its ID. Entries that undid one of them lose the link."""
    files = [f"file {s}" for s in staged]
    f_cond, f_args = _in("field", files)
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM ChangeLog WHERE (target_type = 'photo' AND target_id = ?) "
        f"OR (target_type = 'import_session' AND {f_cond}) "
        "OR (json_valid(old_value) AND json_type(old_value) = 'object' AND json_extract(old_value, '$.photo_id') = ?) "
        "OR (json_valid(new_value) AND json_type(new_value) = 'object' AND json_extract(new_value, '$.photo_id') = ?)",
        (str(pid), *f_args, pid, pid))]
    if not ids:
        return
    marks = ",".join("?" * len(ids))
    conn.execute(f"UPDATE ChangeLog SET undoes_change_id = NULL WHERE undoes_change_id IN ({marks})", ids)
    conn.execute(f"DELETE FROM ChangeLog WHERE id IN ({marks})", ids)


def forget(ctx: RequestContext, pid: Any) -> tuple[str, Any]:
    """Forget one vault photo completely: ('changed', (bytes freed, file hashes)) or ('failed', Failure)."""
    db = runtime.db()
    rec = active_record(db.connection(), pid)
    if rec is None:
        return "failed", failure(pid, ErrorCode.NOT_FOUND, "the photo is not in the vault")
    try:
        files = _files(db, rec, pid)
    except ServiceError as exc:
        return "failed", failure(pid, ErrorCode.EXTERNAL_FAILED, exc.message)
    try:
        moved = _set_aside(files)
    except OSError as exc:
        return "failed", failure(pid, ErrorCode.EXTERNAL_FAILED, f"a file could not be erased: {exc}")
    size = sum(aside.stat().st_size for _, aside in moved)

    def write(conn: Any) -> list[str]:
        hashes = _remove_rows(conn, pid)
        for _, aside in moved:                # erased just before the commit, as _purge does
            aside.unlink()
        return hashes
    try:
        hashes = db.write(write)
    except BaseException:
        _put_back(moved)
        raise
    return "changed", (size, hashes)


def record(ctx: RequestContext, job_id: int | None, count: int) -> None:
    """The one plain history entry of a forget job: how many photos, nothing that names them."""
    if count:
        runtime.db().write(lambda conn: audit_route.record_change(
            ctx, conn, "job", job_id or 0, "vault_forgotten", None,
            {"photos": count, "words": f"{count} photo{'' if count == 1 else 's'} forgotten completely"}))
