"""An album's export settings: read them with their counts, change them, and the export roots
(Spec 3, Exporting albums, Export targets; D-30).

What: the AlbumExport shape, update_album_export's checks, export roots made
from a picked folder, previews and the list of exported albums.
Why: export settings are album settings; C9 stores them (update_album) and
this module checks them and turns a picked folder into an export root.
Outcome: a folder crosses the contract once, as text from the folder picker;
it is stored as a StorageRoots row of kind album with this machine's
RootLocations row (album roots are created here, L7) and only its name comes back.
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from core.albumexport import _mirror, _plan, _run
import core.albums.service as albums
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.db.connection import utc_now
from core.shared import audit_route, features, runtime, storage
from core.shared.places import system_folder_reason

KEYS = {"enabled", "target_type", "folder", "google_album_title", "shape", "copy_name_mode", "copy_name_template",
        "sync_deletions", "upright"}
TARGETS = ("folder", "meural", "google_photos")
ARCHIVE_KINDS = ("archive", "video", "prior_revision", "delete_vault")


def _target_name(s: _plan.Settings) -> str | None:
    if s.target_type == "google_photos":
        return s.target_ref
    if s.root_id is None:
        return None
    row = runtime.db().query_one("SELECT name FROM StorageRoots WHERE id = ?", (s.root_id,))
    return row[0] if row else None


def _archive_bytes(ids: list[int]) -> int:
    """The photos' archive files' total size: the newest revision, or the copy waiting in review."""
    total = 0
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        row = runtime.db().query_one(
            "SELECT SUM(COALESCE("
            "(SELECT u.file_size FROM UniquePhotos u WHERE u.photo_id = p.photo_id ORDER BY u.rowid DESC LIMIT 1), "
            "(SELECT s.file_size FROM ImportStaging s WHERE s.photo_id = p.photo_id AND s.status = 'Queued' "
            "ORDER BY s.id DESC LIMIT 1), 0)) "
            f"FROM PhotoIds p WHERE p.photo_id IN ({', '.join('?' * len(part))})", part)
        total += int(row[0] or 0)
    return total


def no_rules(ctx: RequestContext, album_id: int) -> dict[str, int] | None:
    """A smart album with no rules holds every photo (D-47): how many, and their size, so the export
    can say so before it copies them (CC-042). None for any other album."""
    a = albums.get_album(ctx, album_id)
    if a["membership"] != "filter" or ((a["rules"] or {}).get("root") or {}).get("items"):
        return None
    ids = _plan.photos(ctx, album_id, below=False)
    return {"photos": len(ids), "bytes": _archive_bytes(ids)}


def shape(ctx: RequestContext, album_id: int) -> dict[str, Any]:
    s = _plan.settings(ctx, album_id)
    new = changed = gone = 0
    exported = len(_plan.copies(album_id))
    if s.target_type is not None and s.bucket is not None:
        p = _plan.plan(ctx, s)
        new, changed, gone = len(p.add), len(p.replace), len(p.gone)
    refreshed = _run.last_done(album_id, _run.JOB_REFRESH)
    rebuilt = _run.last_done(album_id, _run.JOB_REBUILD)
    column = runtime.db().query_one("SELECT last_rebuild FROM Albums WHERE id = ?", (album_id,))
    return {"album_id": album_id, "enabled": s.enabled, "target_type": s.target_type, "target_name": _target_name(s),
            "shape": s.shape, "copy_name_mode": s.copy_name_mode, "copy_name_template": s.copy_name_template,
            "sync_deletions": s.sync_deletions, "new": new, "changed": changed, "gone": gone,
            "exported_count": exported, "last_refresh": refreshed or s.last_refresh_column,
            "last_rebuild": rebuilt or (column[0] if column else None), "no_rules": no_rules(ctx, album_id),
            "upright": s.upright}


# --- export roots -----------------------------------------------------------------------------

def _is_absolute(folder: str) -> bool:
    return os.path.isabs(folder) or bool(re.match(r"^[A-Za-z]:[\\/]", folder)) or folder.startswith("\\\\")


def _inside(a: Path, b: Path) -> bool:
    return a == b or b in a.parents


def _check_folder(folder: Any) -> Path:
    if not isinstance(folder, str) or not folder.strip() or not _is_absolute(folder):
        raise invalid("folder", "choose a folder (an absolute place on disk) with the folder picker")
    path = Path(folder)
    if (why := system_folder_reason(folder)) is not None:
        raise invalid("folder", why)
    try:
        if not path.is_dir():
            path.mkdir()                                  # a new folder on a card or stick that is there
    except OSError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the folder cannot be reached: {exc.strerror or exc}",
                           {"field": "folder"}) from None
    real = Path(os.path.realpath(path))
    if not os.access(real, os.W_OK):
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the folder cannot be written to", {"field": "folder"})
    for r in runtime.db().query(
            "SELECT r.kind, l.path FROM StorageRoots r JOIN RootLocations l ON l.root_id = r.id "
            f"WHERE l.machine_id = ? AND r.kind IN ({','.join('?' * len(ARCHIVE_KINDS))})",
            (storage.machine_id(), *ARCHIVE_KINDS)):
        other = Path(os.path.realpath(r["path"]))
        if _inside(real, other) or _inside(other, real):
            raise invalid("folder", f"copies cannot go into or around the archive's own storage ({r['kind']})")
    return real


def export_root(ctx: RequestContext, folder: Any) -> int:
    """The album root for a picked folder: an existing one for the same place, or a new one."""
    real = _check_folder(folder)
    machine = storage.machine_id()

    def write(conn: sqlite3.Connection) -> int:
        for r in conn.execute("SELECT r.id, l.path FROM StorageRoots r JOIN RootLocations l ON l.root_id = r.id "
                              "WHERE r.kind = 'album' AND r.status != 'retired' AND l.machine_id = ?", (machine,)):
            if Path(os.path.realpath(r["path"])) == real:
                return int(r["id"])
        now = utc_now()
        name = real.name or str(real)
        rid = int(conn.execute("INSERT INTO StorageRoots (kind, name, status, created_timestamp) "
                               "VALUES ('album', ?, 'active', ?)", (name, now)).lastrowid)
        conn.execute("INSERT INTO RootLocations (root_id, machine_id, path, verified_timestamp) VALUES (?,?,?,?)",
                     (rid, machine, str(real), now))
        audit_route.record_change(ctx, conn, "storage_root", rid, "album_export_root", None,
                                  {"kind": "album", "name": name})
        return rid
    return int(runtime.db().write(write))


# --- changing settings ------------------------------------------------------------------------

def _check_choice(changes: dict[str, Any], key: str, allowed: tuple[str, ...]) -> None:
    if key in changes and changes[key] not in allowed:
        raise invalid(key, f"must be one of {', '.join(allowed)}")


def _check_bool(changes: dict[str, Any], key: str) -> None:
    if key in changes and not isinstance(changes[key], bool):
        raise invalid(key, "must be true or false")


def update(ctx: RequestContext, album_id: int, changes: Any) -> dict[str, Any]:
    s = _plan.settings(ctx, album_id)                     # NOT_FOUND first
    if not isinstance(changes, dict):
        raise invalid("changes", "must be a dictionary of settings")
    for key in changes:
        if key not in KEYS:
            raise invalid(str(key), "unknown export setting")
    _check_choice(changes, "target_type", TARGETS)
    _check_choice(changes, "shape", ("one_folder", "tree"))
    _check_choice(changes, "copy_name_mode", ("archive", "template"))
    _check_bool(changes, "enabled")
    _check_bool(changes, "sync_deletions")
    _check_bool(changes, "upright")
    target = changes.get("target_type", s.target_type)
    mode = changes.get("copy_name_mode", s.copy_name_mode)
    template = changes.get("copy_name_template", s.copy_name_template)
    if mode == "template" or "copy_name_template" in changes:
        template = _plan.check_template(template)
    if "folder" in changes and target not in ("folder", "meural"):
        raise invalid("folder", "a folder is for folder and Meural targets")
    if "google_album_title" in changes and target != "google_photos":
        raise invalid("google_album_title", "a Google Photos album title is for the Google Photos target")
    if changes.get("enabled") and target is None:
        raise invalid("target_type", "choose where the copies go")
    change: dict[str, Any] = {}
    if target == "google_photos":
        features.require_feature(runtime.db(), "google_photos_export")
        title = changes.get("google_album_title", s.target_ref if s.target_type == "google_photos" else s.name)
        if not isinstance(title, str) or not title.strip():
            raise invalid("google_album_title", "a title is needed")
        change.update(target_type=target, target_ref=title.strip())
    elif target in ("folder", "meural"):
        if "folder" in changes:
            root_id = export_root(ctx, changes["folder"])
        elif s.target_type in ("folder", "meural") and s.root_id is not None:
            root_id = s.root_id
        else:
            raise invalid("folder", "a folder or Meural target needs a folder")
        change.update(target_type=target, export_root_id=root_id, target_ref=str(root_id))
    for key, column in (("enabled", "export_enabled"), ("shape", "export_shape"), ("copy_name_mode", "copy_name_mode"),
                        ("sync_deletions", "sync_deletions")):
        if key in changes:
            change[column] = changes[key]
    if "copy_name_template" in changes or mode == "template":
        change["copy_name_template"] = template
    if change:
        albums.update_album(ctx, album_id, change)       # C9 stores and records them
    if "upright" in changes and bool(changes["upright"]) != s.upright:
        new = bool(changes["upright"])                   # CC-080: no column; the audit entry is the setting
        runtime.db().write(lambda conn: audit_route.record_change(ctx, conn, "album", album_id, _plan.UPRIGHT_FIELD,
                                                                  s.upright, new))
    return shape(ctx, album_id)


# --- previews and lists -----------------------------------------------------------------------

def preview_names(ctx: RequestContext, album_id: int, mode: Any, template: Any) -> dict[str, Any]:
    s = _plan.settings(ctx, album_id)
    if mode not in ("archive", "template"):
        raise invalid("mode", "must be archive or template")
    if mode == "template":
        template = _plan.check_template(template)
    want_list = _plan.wants(ctx, s)
    names, clashes = _plan.fresh_names(want_list, mode, template if mode == "template" else None)
    return {"sample": [{"photo_id": w.photo_id, "copy_name": n} for w, n in zip(want_list[:20], names)],
            "clashes": clashes}


def preview(ctx: RequestContext, album_id: int, rebuild: bool) -> dict[str, Any]:
    s = _plan.settings(ctx, album_id)
    _run.check_enabled(s)
    mirror = s.sync_deletions and not rebuild
    out: dict[str, Any] = {"add": 0, "replace": 0, "remove": 0, "missing": 0, "extra_files": [], "left_alone": [],
                           "mirror": mirror, "no_rules": no_rules(ctx, album_id)}
    if s.target_type is None or s.bucket is None:
        return out
    p = _plan.plan(ctx, s)
    if rebuild:
        return {**out, "add": len(p.wants), "remove": len(p.copies)}
    out.update(add=len(p.add), replace=len(p.replace), remove=len(p.gone) if mirror else 0)
    if mirror and s.target_type in _mirror.BACKENDS:
        scan = _mirror.scan(s, p)                       # reads the folder; PRECONDITION_FAILED when it is not there
        out.update(missing=len(scan.missing), extra_files=scan.extra, left_alone=scan.left_alone)
    return out


def tree_order() -> list[int]:
    """Every album with export on, in album tree order."""
    rows = runtime.db().query("SELECT id, parent_id, export_enabled FROM Albums WHERE COALESCE(is_active, 1) = 1 "
                              "ORDER BY sort_order, id")
    children: dict[int | None, list[Any]] = {}
    for r in rows:
        children.setdefault(r["parent_id"], []).append(r)
    out: list[int] = []

    def walk(parent: int | None) -> None:
        for r in children.get(parent, []):
            if r["export_enabled"]:
                out.append(int(r["id"]))
            walk(int(r["id"]))
    walk(None)
    return out


def list_exported(ctx: RequestContext, cursor: str | None, page_size: int | None) -> dict[str, Any]:
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    if start < 0:
        raise invalid("cursor", "bad cursor")
    ids = tree_order()
    items = [shape(ctx, a) for a in ids[start:start + size]]
    nxt = encode_cursor({"i": start + size}) if start + size < len(ids) else ""
    return {"items": items, "next_cursor": nxt, "total": len(ids)}
