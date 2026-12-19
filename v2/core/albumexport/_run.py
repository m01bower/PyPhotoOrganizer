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

Each copy looks as the photo does in the app (CC-029): a member with edits or
a turn is drawn at full size with them (images.run_write_edited_copy, into a
temporary file first), any other is the archive file's bytes.

Refresh removes the copies of members that left (and copies made for an
earlier target) only with sync deletions on, replaces copies of revised
photos, and of photos whose edits changed since they were copied, in place
(same name; a template change waits for Rebuild), and adds
new members under free names. With sync deletions on it also keeps the
folder exactly like the album (CC-025, _mirror): it removes the files the
album did not make that the operator confirmed in the preview (and only
those still there and still not the album's), then puts back the album's
copies that are missing or damaged; in a Google album it puts back copies
that are no longer there. Each removal and put-back is recorded through the
audit route. A new member whose copy is already there
under its own name with the same size (version 1's copies after a migration)
is recorded, not copied again (CC-005 item 5). Rebuild removes every copy the
album made, wherever it made it, then adds every member again.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import core.images.service as images
from core.albumexport import _google, _mirror, _plan, _targets
from core.albumexport._plan import Copy, Settings, Want
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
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


def check_remove_files(value: Any) -> list[str] | None:
    """The preview's extra_files the operator confirmed: a list of paths below the export folder."""
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise invalid("remove_files", "must be a list of file paths from the Refresh preview")
    return list(value)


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


# --- what a copy is made from -----------------------------------------------------------------

@contextmanager
def _source(ctx: RequestContext, w: Want) -> Iterator[Path]:
    """The file a member's copy is made from: the archive file, or the photo drawn with its edits
    into a temporary file (removed afterwards)."""
    archive = storage.resolve(runtime.db(), w.root_id, w.rel)
    if not w.edit_state:
        yield archive
        return
    folder = Path(tempfile.mkdtemp(prefix="pyphoto-album-"))
    try:
        drawn = folder / f"copy{archive.suffix.lower()}"
        images.run_write_edited_copy(ctx, w.photo_id, str(drawn), w.edit_state.startswith("upright:"))
        yield drawn
    finally:
        shutil.rmtree(folder, ignore_errors=True)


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
        before = None if old is None else {"photo_id": old.photo_id, "version": old.file_hash, "copy": old.rel,
                                           "edits": old.edit_state}
        after = None if new is None else {"photo_id": new["photo_id"], "version": new["file_hash"], "copy": new["rel"],
                                          "edits": new["edits"], "size": new["size"]}
        audit_route.record_change(ctx, conn, "album", album_id, "export_copy", before, after)
    runtime.db().write(write)


def _record_extra(ctx: RequestContext, album_id: int, rel: str) -> None:
    runtime.db().write(lambda conn: audit_route.record_change(
        ctx, conn, "album", album_id, "export_extra_removed", {"file": rel}, None))


def _record_put_back(ctx: RequestContext, album_id: int, c: Copy, rel: str, found: str, w: Want, size: int) -> None:
    def write(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE FileLocations SET relative_path = ?, verified_at = ? WHERE id = ?", (rel, utc_now(), c.id))
        audit_route.record_change(ctx, conn, "album", album_id, "export_copy_put_back",
                                  {"photo_id": c.photo_id, "copy": c.rel, "found": found},
                                  {"photo_id": c.photo_id, "version": c.file_hash, "copy": rel,
                                   "edits": w.edit_state, "size": size})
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


def export_one(h: JobHandle, album_id: int, rebuild: bool, totals: dict[str, Any],
               confirmed: set[str] | None = None) -> None:
    ctx = h.ctx
    s = _plan.settings(ctx, album_id)
    check_ready(s)
    targets = _Targets(s)
    current = _guard(targets.current)                    # reach the target before touching anything
    p = _plan.plan(ctx, s)
    removes = p.copies if rebuild else (p.gone if s.sync_deletions else [])
    mirror = s.sync_deletions and not rebuild
    scan = _mirror.scan(s, p) if mirror and s.target_type in _mirror.BACKENDS else None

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

    if scan is not None:
        _clear_extras(h, s, scan, confirmed, totals, step)
        _put_back(h, s, scan.missing, current, totals, step)
    elif mirror and isinstance(current, _targets.GoogleTarget):
        _put_back_google(h, s, p, current, totals, step)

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
        if old is not None and _plan.current(w, old):
            continue
        step()
        try:
            with _source(ctx, w) as source:
                size = source.stat().st_size
                found = None
                stem, ext = _plan.base_name(w, s.copy_name_mode, s.copy_name_template)
                if old is not None:     # a Google copy's rel ends in its media ID: it is sent under its own name
                    keep = f"{stem}{ext}" if old.backend == "google_photos" else old.name
                    rel = _guard(lambda: current.replace(source, old.rel, keep))
                else:
                    if not rebuild and f"{stem}{ext}".lower() not in own_in(w.folder):
                        archive = storage.resolve(runtime.db(), w.root_id, w.rel)
                        found = current.holds_copy(archive, w.folder, f"{stem}{ext}")
                    name = f"{stem}{ext}" if found else _plan.free_name(stem, ext, names_in(w.folder))[0]
                    own_in(w.folder).add(name.lower())
                    if found and w.edit_state:          # an earlier plain copy: drawn with the edits now
                        rel = _guard(lambda: current.replace(source, found, name))
                    else:
                        rel = found or _guard(lambda: current.put(source, w.folder, name))
        except ServiceError as exc:
            if exc.details.get("needs") == "google_sign_in":
                raise
            totals["failed"].append(_failure(w.photo_id, exc))
            continue
        except (OSError, _google.GoogleFailed) as exc:
            totals["failed"].append(_failure(w.photo_id, exc))
            continue
        _record(ctx, album_id, old, _new(w, s, rel, size))
        totals["replaced" if old is not None else "recognised" if found else "added"] += 1


def _clear_extras(h: JobHandle, s: Settings, scan: _mirror.Scan, confirmed: set[str] | None,
                  totals: dict[str, Any], step: Any) -> None:
    """Remove the files the album did not make that the operator confirmed; the rest stay."""
    base = _mirror.root(s)
    for rel in scan.extra:
        if confirmed is None or rel not in confirmed:
            totals["extra_kept"] += 1
            continue
        step()
        try:
            gone = _mirror.remove_extra(base, rel, _mirror.top_of(s, rel))
        except OSError as exc:
            totals["failed"].append({"id": s.album_id, "code": str(ErrorCode.EXTERNAL_FAILED),
                                     "reason": f"{rel}: {exc.strerror or exc}"})
            continue
        if gone:
            _record_extra(h.ctx, s.album_id, rel)
            totals["extra_removed"] += 1
        else:
            totals["extra_kept"] += 1


def _put_back(h: JobHandle, s: Settings, missing: list[tuple[Want, Copy]], current: Target,
              totals: dict[str, Any], step: Any) -> None:
    """Copy the album's missing or damaged copies again, under the same names."""
    base = _mirror.root(s)
    for w, c in missing:
        step()
        try:
            if not _mirror.inside(base, c.rel):
                raise ServiceError(ErrorCode.PRECONDITION_FAILED, "its folder is now a link: left alone", {})
            found = "damaged" if os.path.lexists(base.joinpath(*c.rel.split("/"))) else "missing"
            with _source(h.ctx, w) as source:
                size = source.stat().st_size
                rel = current.replace(source, c.rel, c.name)
        except (ServiceError, OSError) as exc:
            totals["failed"].append(_failure(w.photo_id, exc))
            continue
        _record_put_back(h.ctx, s.album_id, c, rel, found, w, size)
        totals["put_back"] += 1


def _put_back_google(h: JobHandle, s: Settings, p: _plan.Plan, current: _targets.GoogleTarget,
                     totals: dict[str, Any], step: Any) -> None:
    """Add again the album's copies no longer in its Google album. Photos added to it some other
    way cannot be seen or removed by the app, so they stay."""
    try:
        held = _guard(current.held)
    except _google.GoogleFailed as exc:
        totals["failed"].append({"id": s.album_id, "code": str(ErrorCode.EXTERNAL_FAILED),
                                 "reason": f"could not check the Google album for missing photos: {exc}"})
        return
    for w, c in p.same:
        if c.backend != "google_photos" or c.bucket != s.bucket:
            continue
        album, _, media = c.rel.partition("/")
        if album == current.album_id and media in held:
            continue
        step()
        try:
            stem, ext = _plan.base_name(w, s.copy_name_mode, s.copy_name_template)
            with _source(h.ctx, w) as source:
                size = source.stat().st_size
                rel = _guard(lambda: current.put(source, "", f"{stem}{ext}"))
        except ServiceError as exc:
            if exc.details.get("needs") == "google_sign_in":
                raise
            totals["failed"].append(_failure(w.photo_id, exc))
            continue
        except (OSError, _google.GoogleFailed) as exc:
            totals["failed"].append(_failure(w.photo_id, exc))
            continue
        _record_put_back(h.ctx, s.album_id, c, rel, "missing", w, size)
        totals["put_back"] += 1


def _new(w: Want, s: Settings, rel: str, size: int) -> dict[str, Any]:
    return {"photo_id": w.photo_id, "file_hash": w.file_hash, "backend": s.target_type, "bucket": s.bucket,
            "folder": w.folder, "rel": rel, "edits": w.edit_state, "size": size}


def handler(h: JobHandle) -> dict[str, Any]:
    """export_album and rebuild_album: params {"album_ids": [...], "rebuild": bool}."""
    ids: list[int] = list(h.params["album_ids"])
    start = int((h.checkpoint or {}).get("next", 0))
    totals: dict[str, Any] = {"changed": 0, "failed": [], "added": 0, "replaced": 0, "removed": 0, "recognised": 0,
                              "put_back": 0, "extra_removed": 0, "extra_kept": 0,
                              "albums_done": list((h.checkpoint or {}).get("albums_done", [])), "done": 0}
    confirmed = set(h.params["remove_files"]) if h.params.get("remove_files") else None
    for i in range(start, len(ids)):
        h.save_checkpoint({"next": i, "albums_done": totals["albums_done"]})
        try:
            export_one(h, ids[i], bool(h.params.get("rebuild")), totals, confirmed)
        except _Stopped:
            break
        except ServiceError as exc:
            totals["failed"].append({"id": ids[i], "code": str(exc.code), "reason": exc.message})
            continue
        totals["albums_done"].append(ids[i])
    totals["changed"] = (totals["added"] + totals["replaced"] + totals["removed"] + totals["recognised"]
                         + totals["put_back"] + totals["extra_removed"])
    del totals["done"]
    return totals

