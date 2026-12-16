"""Refresh and Rebuild: the export jobs (Spec 3, Exporting albums).

What: check an album can be exported now, and the job that brings its copies
up to date (Refresh) or makes them all again (Rebuild), one album or every
exported album in turn.
Why: copies change only when the operator presses one of these, and only
files the album made are ever touched.
Outcome: each copy added, replaced or removed is one FileLocations change
recorded through the audit route; a file that fails is listed in the job's
failed by photo ID, an album that cannot be exported by album ID, and the
rest go on. Archive files are only read.

Refresh removes the copies of members that left (and copies made for an
earlier target) only with sync deletions on, replaces copies of revised
photos in place (same name; a template change waits for Rebuild), and adds
new members under free names. A new member whose copy is already there
under its own name with the same size (version 1's copies after a migration)
is recorded, not copied again (CC-005 item 5). Rebuild removes every copy the
album made, wherever it made it, then adds every member again.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from core.albumexport import _google, _plan, _targets
from core.albumexport._plan import Copy, Settings, Want
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now
from core.shared import audit_route, features, runtime, storage
from core.shared.jobs import ACTIVE_STATES, JobHandle

JOB_REFRESH, JOB_REBUILD = "export_album", "rebuild_album"
Target = _targets.FolderTarget | _targets.GoogleTarget


# --- checks -----------------------------------------------------------------------------------

def check_enabled(s: Settings) -> None:
    if not s.enabled:
        raise ServiceError(ErrorCode.CONFLICT, "export is off for this album", {"album_id": s.album_id})


def check_ready(s: Settings) -> None:
    """The album exports and its target can be reached from this computer now."""
    check_enabled(s)
    if s.target_type == "google_photos":
        features.require_feature(runtime.db(), "google_photos_export")
        _google.check_signed_in()
        return
    if s.target_type is None or s.root_id is None:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "choose where the album's copies go first",
                           {"album_id": s.album_id})
    storage.root_location(runtime.db(), s.root_id)       # PRECONDITION_FAILED: not located on this computer


def running(album_id: int) -> bool:
    marks = ",".join("?" * len(ACTIVE_STATES))
    return runtime.db().query_one(
        f"SELECT 1 FROM Jobs WHERE type IN (?, ?) AND state IN ({marks}) AND EXISTS "
        "(SELECT 1 FROM json_each(Jobs.params, '$.album_ids') WHERE value = ?)",
        (JOB_REFRESH, JOB_REBUILD, *ACTIVE_STATES, album_id)) is not None


def check_not_running(album_id: int) -> None:
    if running(album_id):
        raise ServiceError(ErrorCode.CONFLICT, "a Refresh or Rebuild of this album is already running",
                           {"album_id": album_id})


def last_done(album_id: int, job_type: str) -> str | None:
    """When a Refresh (or Rebuild) of the album last finished, from the jobs that did it."""
    row = runtime.db().query_one(
        "SELECT MAX(finished_timestamp) FROM Jobs WHERE type = ? AND state IN ('succeeded', 'cancelled') "
        "AND EXISTS (SELECT 1 FROM json_each(Jobs.result, '$.albums_done') WHERE value = ?)", (job_type, album_id))
    return row[0] if row else None


# --- recording copies -------------------------------------------------------------------------

def _record(ctx: RequestContext, album_id: int, old: Copy | None, new: dict[str, Any] | None) -> None:
    def write(conn: sqlite3.Connection) -> None:
        if old is not None:
            conn.execute("DELETE FROM FileLocations WHERE id = ?", (old.id,))
        if new is not None:
            conn.execute(
                "INSERT INTO FileLocations (file_hash, location_type, storage_backend, relative_path, cloud_provider, "
                "cloud_bucket, verified_at) VALUES (?,?,?,?,?,?,?)",
                (new["file_hash"], _plan.location_key(album_id, new["backend"], new["bucket"], new["folder"]),
                 new["backend"], new["rel"], "google_photos" if new["backend"] == "google_photos" else None,
                 new["bucket"], utc_now()))
        before = None if old is None else {"photo_id": old.photo_id, "version": old.file_hash, "copy": old.rel}
        after = None if new is None else {"photo_id": new["photo_id"], "version": new["file_hash"], "copy": new["rel"]}
        audit_route.record_change(ctx, conn, "album", album_id, "export_copy", before, after)
    runtime.db().write(write)


# --- targets ----------------------------------------------------------------------------------

class _Targets:
    """The album's current target, and the earlier ones its older copies are at."""

    def __init__(self, s: Settings):
        self.s = s
        self._made: dict[tuple[str, str], Target] = {}

    def get(self, backend: str, bucket: str) -> Target:
        key = (backend, bucket)
        if key not in self._made:
            if backend == "google_photos":
                features.require_feature(runtime.db(), "google_photos_export")
                self._made[key] = _targets.GoogleTarget(_google.client(), _google.access_token(), bucket)
            else:
                self._made[key] = _targets.FolderTarget(storage.root_location(runtime.db(), int(bucket)))
        return self._made[key]

    def current(self) -> Target:
        return self.get(str(self.s.target_type), str(self.s.bucket))


def _failure(photo_id: int, exc: Exception) -> dict[str, Any]:
    if isinstance(exc, ServiceError):
        return {"id": photo_id, "code": str(exc.code), "reason": exc.message}
    return {"id": photo_id, "code": str(ErrorCode.EXTERNAL_FAILED), "reason": str(exc) or type(exc).__name__}


def _guard(fn: Any) -> Any:
    """Run one file's step; a refused Google sign-in ends the album (asked to sign in again)."""
    try:
        return fn()
    except _google.GoogleRefused:
        _google.mark_revoked()
        raise ServiceError(ErrorCode.PRECONDITION_FAILED,
                           "the Google sign-in has expired or was revoked: sign in to Google Photos again",
                           {"needs": "google_sign_in"}) from None


class _Stopped(Exception):
    pass


def export_one(h: JobHandle, album_id: int, rebuild: bool, totals: dict[str, Any]) -> None:
    ctx = h.ctx
    s = _plan.settings(ctx, album_id)
    check_ready(s)
    targets = _Targets(s)
    current = _guard(targets.current)                    # reach the target before touching anything
    p = _plan.plan(ctx, s)
    removes = p.copies if rebuild else (p.gone if s.sync_deletions else [])

    def step() -> None:
        if h.should_stop():
            raise _Stopped()
        totals["done"] += 1
        h.progress(totals["done"], None, s.name)

    for c in removes:
        step()
        try:
            _guard(lambda c=c: targets.get(c.backend, c.bucket).remove(c.rel))
        except ServiceError as exc:
            if exc.code is ErrorCode.PRECONDITION_FAILED and c.backend == s.target_type and c.bucket == s.bucket:
                raise
            totals["failed"].append(_failure(c.photo_id, exc))
            continue
        except (OSError, _google.GoogleFailed) as exc:
            totals["failed"].append(_failure(c.photo_id, exc))
            continue
        _record(ctx, album_id, c, None)
        totals["removed"] += 1

    here: dict[tuple[str, int], Copy] = {}
    for c in _plan.copies(album_id):
        if c.backend == s.target_type and c.bucket == s.bucket:
            here.setdefault((c.folder, c.photo_id), c)
    taken: dict[str, set[str]] = {}
    own: dict[str, set[str]] = {}                         # names the album's copies have, recorded or this run

    def names_in(folder: str) -> set[str]:
        if folder not in taken:
            taken[folder] = current.taken_names(folder) | own_in(folder)
        return taken[folder]

    def own_in(folder: str) -> set[str]:
        return own.setdefault(folder, {c.name.lower() for c in here.values() if c.folder == folder})

    for w in p.wants:
        old = here.get((w.folder, w.photo_id))
        if old is not None and old.file_hash == w.file_hash:
            continue
        step()
        try:
            source = storage.resolve(runtime.db(), w.root_id, w.rel)
            found = None
            if old is not None:
                rel = _guard(lambda: current.replace(source, old.rel, old.name))
            else:
                stem, ext = _plan.base_name(w, s.copy_name_mode, s.copy_name_template)
                if not rebuild and f"{stem}{ext}".lower() not in own_in(w.folder):
                    found = current.holds_copy(source, w.folder, f"{stem}{ext}")
                name = f"{stem}{ext}" if found else _plan.free_name(stem, ext, names_in(w.folder))[0]
                own_in(w.folder).add(name.lower())
                rel = found or _guard(lambda: current.put(source, w.folder, name))
        except ServiceError as exc:
            if exc.details.get("needs") == "google_sign_in":
                raise
            totals["failed"].append(_failure(w.photo_id, exc))
            continue
        except (OSError, _google.GoogleFailed) as exc:
            totals["failed"].append(_failure(w.photo_id, exc))
            continue
        _record(ctx, album_id, old, _new(w, s, rel))
        totals["replaced" if old is not None else "recognised" if found else "added"] += 1


def _new(w: Want, s: Settings, rel: str) -> dict[str, Any]:
    return {"photo_id": w.photo_id, "file_hash": w.file_hash, "backend": s.target_type, "bucket": s.bucket,
            "folder": w.folder, "rel": rel}


def handler(h: JobHandle) -> dict[str, Any]:
    """export_album and rebuild_album: params {"album_ids": [...], "rebuild": bool}."""
    ids: list[int] = list(h.params["album_ids"])
    start = int((h.checkpoint or {}).get("next", 0))
    totals: dict[str, Any] = {"changed": 0, "failed": [], "added": 0, "replaced": 0, "removed": 0, "recognised": 0,
                              "albums_done": list((h.checkpoint or {}).get("albums_done", [])), "done": 0}
    for i in range(start, len(ids)):
        h.save_checkpoint({"next": i, "albums_done": totals["albums_done"]})
        try:
            export_one(h, ids[i], bool(h.params.get("rebuild")), totals)
        except _Stopped:
            break
        except ServiceError as exc:
            totals["failed"].append({"id": ids[i], "code": str(exc.code), "reason": exc.message})
            continue
        totals["albums_done"].append(ids[i])
    totals["changed"] = totals["added"] + totals["replaced"] + totals["removed"] + totals["recognised"]
    del totals["done"]
    return totals

