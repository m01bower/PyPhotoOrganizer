"""Storage roots, where each is on this machine, and the videos-on-own-disks setting
(Spec 3: Archive on several disks, Paths that work on any machine; D-09, D-30).

What: list, create and change roots (StorageRoots), store this machine's folder
for a root (RootLocations), and the videos_on_own_disks setting.
Why: the archive spreads over several disks filled in order, and the same
database works on machines that see each disk at a different place.
Outcome: every change goes through the audit route in the same transaction
(target storage_root, or setting for videos_on_own_disks); a value a root
already has is not a change.

Rules:
- Source, album and export roots are made by imports, album and photo exports;
  only the other kinds are created here (D-09: there is no favourites kind).
- Position and fill limit belong to archive and video disks only.
- A location is an absolute folder that exists and can be read, not on a
  network share (the database's rule), and on the same volume as the root's
  recorded label or serial when both sides know them. A volume first seen is
  recorded on the root, so the next machine is checked against it.
- The folder never comes back out: shapes say only located_here.
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page, RootId
from core.db.connection import utc_now
from core.shared import audit_route, automount, runtime, storage
from core.shared.places import system_folder_reason

if TYPE_CHECKING:
    from core.storage.service import StorageRoot, StorageRootChanges, StorageRootSpec


# The order of RootKind in service.py: lists show archive disks first, then video disks, and so on.
KINDS = ("archive", "video", "prior_revision", "delete_vault", "album", "export", "source", "backup")
CREATABLE = ("archive", "video", "prior_revision", "delete_vault", "backup")
FILLED = ("archive", "video")
STATUSES = ("active", "full", "retired")
DEFAULT_FILL_LIMIT = 90
CHANGEABLE = ("name", "position", "fill_limit_pct", "status")


# -- reading -------------------------------------------------------------------------


def _order_key(r: Any) -> list[int]:
    return [KINDS.index(r["kind"]), r["position"] or 0, r["id"]]


def _here() -> dict[int, str]:
    rows = runtime.db().query("SELECT root_id, path FROM RootLocations WHERE machine_id = ?", (storage.machine_id(),))
    return {r["root_id"]: r["path"] for r in rows}


def _years() -> dict[int, tuple[int, int]]:
    rows = runtime.db().query(
        "SELECT u.root_id, MIN(u.create_year), MAX(u.create_year) FROM UniquePhotos u "
        "JOIN StorageRoots r ON r.id = u.root_id WHERE r.kind IN ('archive', 'video') "
        "AND u.create_year GLOB '[0-9][0-9][0-9][0-9]' AND u.create_year != '0000' GROUP BY u.root_id")
    return {r[0]: (int(r[1]), int(r[2])) for r in rows}


def _space(path: str | None) -> tuple[int | None, int | None]:
    if path is None:
        return None, None
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None, None
    return usage.used, usage.free


def _shape(r: Any, here: dict[int, str], years: dict[int, tuple[int, int]]) -> StorageRoot:
    used, free = _space(here.get(r["id"]))
    first, last = years.get(r["id"], (None, None))
    return {"root_id": r["id"], "kind": r["kind"], "name": r["name"], "position": r["position"],
            "fill_limit_pct": r["fill_limit_pct"], "status": r["status"], "volume_label": r["volume_label"],
            "located_here": r["id"] in here, "used_bytes": used, "free_bytes": free,
            "first_year": first, "last_year": last}


def _row(root_id: Any) -> Any:
    if not isinstance(root_id, int) or isinstance(root_id, bool):
        raise not_found("storage_root", root_id)
    row = runtime.db().query_one("SELECT * FROM StorageRoots WHERE id = ?", (root_id,))
    if row is None:
        raise not_found("storage_root", root_id)
    return row


def _page(rows: list[Any], cursor: str | None, page_size: int | None) -> Page[StorageRoot]:
    size = check_page_size(page_size)
    after = (decode_cursor(cursor) or {}).get("after")
    if after is not None and not (isinstance(after, list) and len(after) == 3):
        raise invalid("cursor", "the page cursor is not valid")
    rows = sorted(rows, key=_order_key)
    total = len(rows)
    if after is not None:
        rows = [r for r in rows if _order_key(r) > after]
    chunk = rows[:size]
    here, years = _here(), _years()
    nxt = encode_cursor({"after": _order_key(chunk[-1])}) if len(rows) > size else ""
    return {"items": [_shape(r, here, years) for r in chunk], "next_cursor": nxt, "total": total}


def list_roots(kind: str | None, cursor: str | None, page_size: int | None) -> Page[StorageRoot]:
    if kind is not None and kind not in KINDS:
        raise invalid("kind", "unknown storage root kind")
    sql, args = "SELECT * FROM StorageRoots", []
    if kind is not None:
        sql, args = sql + " WHERE kind = ?", [kind]
    return _page(runtime.db().query(sql, args), cursor, page_size)


def get_root(root_id: RootId) -> StorageRoot:
    return _shape(_row(root_id), _here(), _years())


def list_missing(cursor: str | None, page_size: int | None) -> Page[StorageRoot]:
    rows = runtime.db().query(
        "SELECT * FROM StorageRoots r WHERE r.status != 'retired' AND NOT EXISTS "
        "(SELECT 1 FROM RootLocations l WHERE l.root_id = r.id AND l.machine_id = ?)", (storage.machine_id(),))
    return _page(rows, cursor, page_size)


# -- creating and changing -----------------------------------------------------------


def _check_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "a root needs a name")
    return name.strip()


def _check_fill(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 100:
        raise invalid("fill_limit_pct", "must be 1 to 100")
    return value


def _check_position(conn: sqlite3.Connection, kind: str, position: Any, root_id: int | None) -> int:
    if not isinstance(position, int) or isinstance(position, bool) or position < 1:
        raise invalid("position", "must be a whole number from 1")
    taken = conn.execute("SELECT id FROM StorageRoots WHERE kind = ? AND position = ? AND id IS NOT ?",
                         (kind, position, root_id)).fetchone()
    if taken is not None:
        raise ServiceError(ErrorCode.CONFLICT, f"another {kind} disk is number {position}",
                           {"position": position, "root_id": taken[0]})
    return position


def create_root(ctx: RequestContext, spec: StorageRootSpec) -> StorageRoot:
    if not isinstance(spec, dict):
        raise invalid("spec", "must be a dictionary")
    unknown = set(spec) - {"kind", "name", "position", "fill_limit_pct"}
    if unknown:
        raise invalid(sorted(unknown)[0], "unknown key")
    kind = spec.get("kind")
    if kind not in CREATABLE:
        raise invalid("kind", f"must be one of {', '.join(CREATABLE)}; other kinds are made with what uses them")
    name = _check_name(spec.get("name"))
    position, limit = spec.get("position"), spec.get("fill_limit_pct")
    if kind not in FILLED and (position is not None or limit is not None):
        raise invalid("position" if position is not None else "fill_limit_pct",
                      f"a {kind} root has no fill order or fill limit")

    def add(conn: sqlite3.Connection) -> int:
        pos, lim = position, limit
        if kind in FILLED:
            lim = DEFAULT_FILL_LIMIT if lim is None else _check_fill(lim)
            if pos is None:
                pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM StorageRoots WHERE kind = ?",
                                   (kind,)).fetchone()[0]
            _check_position(conn, kind, pos, None)
        rid = int(conn.execute("INSERT INTO StorageRoots (kind, name, position, fill_limit_pct, status, "
                               "created_timestamp) VALUES (?,?,?,?, 'active', ?)",
                               (kind, name, pos, lim, utc_now())).lastrowid)
        audit_route.record_change(ctx, conn, "storage_root", rid, "created", None,
                                  {"kind": kind, "name": name, "position": pos, "fill_limit_pct": lim})
        return rid
    return get_root(runtime.db().write(add))


def update_root(ctx: RequestContext, root_id: RootId, changes: StorageRootChanges) -> StorageRoot:
    row = _row(root_id)
    if not isinstance(changes, dict):
        raise invalid("changes", "must be a dictionary")
    unknown = set(changes) - set(CHANGEABLE)
    if unknown:
        raise invalid(sorted(unknown)[0], "cannot be changed")
    if "name" in changes:
        _check_name(changes["name"])
    if "status" in changes and changes["status"] not in STATUSES:
        raise invalid("status", "must be active, full or retired")
    for key in ("position", "fill_limit_pct"):
        if key in changes and row["kind"] not in FILLED:
            raise invalid(key, f"a {row['kind']} root has no fill order or fill limit")
    if "fill_limit_pct" in changes:
        _check_fill(changes["fill_limit_pct"])

    def change(conn: sqlite3.Connection) -> None:
        cur = conn.execute("SELECT * FROM StorageRoots WHERE id = ?", (root_id,)).fetchone()
        new = {k: changes[k] for k in CHANGEABLE if k in changes}  # type: ignore[literal-required]
        if "name" in new:
            new["name"] = new["name"].strip()
        if "position" in new:
            _check_position(conn, cur["kind"], new["position"], root_id)
        if new.get("status") == "retired" and cur["kind"] == "archive" and cur["status"] == "active":
            others = conn.execute("SELECT COUNT(*) FROM StorageRoots WHERE kind = 'archive' AND status = 'active' "
                                  "AND id != ?", (root_id,)).fetchone()[0]
            if not others:
                raise ServiceError(ErrorCode.CONFLICT, "the archive needs at least one active disk",
                                   {"root_id": root_id})
        diff = {k: v for k, v in new.items() if cur[k] != v}
        if not diff:
            return
        conn.execute(f"UPDATE StorageRoots SET {', '.join(f'{k} = ?' for k in diff)} WHERE id = ?",
                     (*diff.values(), root_id))
        for k, v in diff.items():
            audit_route.record_change(ctx, conn, "storage_root", root_id, k, cur[k], v)
    runtime.db().write(change)
    return get_root(root_id)


# -- where a root is on this machine (D-30) ------------------------------------------


def _is_absolute(location: str) -> bool:
    return location.startswith("/") or bool(re.match(r"^[A-Za-z]:[\\/]", location))


def _is_network_share(location: str) -> bool:
    """The database's rule (core.db.connection): a UNC path, \\\\server\\share or //server/share."""
    return location.startswith("\\\\") or location.startswith("//")


def volume_of(path: Path) -> tuple[str | None, str | None]:
    """(label, serial) of the volume holding path, each None when this system does not say."""
    try:
        if os.name == "nt":  # pragma: no cover - not tested on Linux
            return _windows_volume(path)
        dev = os.stat(path).st_dev
        block = Path(f"/sys/dev/block/{os.major(dev)}:{os.minor(dev)}")
        if not block.exists():
            return None, None
        device = block.resolve().name
        found: dict[str, str | None] = {"by-label": None, "by-uuid": None}
        for kind in found:
            folder = Path("/dev/disk") / kind
            for link in folder.iterdir() if folder.is_dir() else []:
                if Path(os.path.realpath(link)).name == device:
                    found[kind] = _unescape(link.name)
                    break
        return found["by-label"], found["by-uuid"]
    except OSError:
        return None, None


def _unescape(name: str) -> str:
    """udev writes spaces and other bytes in link names as \\x20."""
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), name)


def _windows_volume(path: Path) -> tuple[str | None, str | None]:  # pragma: no cover - Windows only
    import ctypes
    root = ctypes.create_unicode_buffer(261)
    if not ctypes.windll.kernel32.GetVolumePathNameW(str(path), root, 261):
        return None, None
    label = ctypes.create_unicode_buffer(261)
    serial = ctypes.c_uint32()
    if not ctypes.windll.kernel32.GetVolumeInformationW(root.value, label, 261, ctypes.byref(serial),
                                                        None, None, None, 0):
        return None, None
    return label.value or None, f"{serial.value:08X}"


def _same_volume(row: Any, label: str | None, serial: str | None) -> bool:
    if row["volume_serial"] and serial:
        return bool(row["volume_serial"] == serial)
    if row["volume_label"] and label:
        return bool(row["volume_label"] == label)
    return True


def set_location(ctx: RequestContext, root_id: RootId, location: str) -> StorageRoot:
    row = _row(root_id)
    if not isinstance(location, str) or not location.strip():
        raise invalid("location", "choose a folder: the full path of a folder is needed")
    text = location.strip()
    if _is_network_share(text):
        raise invalid("location", "a storage root cannot be on a network share; use a disk of this computer")
    if not _is_absolute(text):
        raise invalid("location", "choose a folder: the full path of a folder is needed")
    path = Path(os.path.normpath(text))
    if (why := system_folder_reason(str(path))) is not None:
        raise invalid("location", why)
    if path.exists() and not path.is_dir():
        raise invalid("location", "that is a file, not a folder")
    automount.ensure(str(path))        # a labelled drive of this computer not open yet is opened first (CC-102)
    if not path.is_dir() or not os.access(path, os.R_OK | os.X_OK):
        drive = automount.drive_words(str(path), then="choose the folder again")
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, drive or "that folder cannot be found or read on this computer",
                           {"root_id": root_id})
    label, serial = volume_of(path)
    if not _same_volume(row, label, serial):
        raise invalid("location", f"that folder is on another disk, not on {row['name']}")
    mid = storage.machine_id()

    def store(conn: sqlite3.Connection) -> None:
        old = conn.execute("SELECT path FROM RootLocations WHERE root_id = ? AND machine_id = ?",
                           (root_id, mid)).fetchone()
        conn.execute("INSERT INTO RootLocations (root_id, machine_id, path, verified_timestamp) VALUES (?,?,?,?) "
                     "ON CONFLICT (root_id, machine_id) DO UPDATE SET path = excluded.path, "
                     "verified_timestamp = excluded.verified_timestamp", (root_id, mid, str(path), utc_now()))
        audit_route.record_change(ctx, conn, "storage_root", root_id, "location",
                                  {"machine_id": mid, "path": old[0]} if old else None,
                                  {"machine_id": mid, "path": str(path)})
        known = {"volume_label": label, "volume_serial": serial}
        for col, value in known.items():
            if value and not row[col]:
                conn.execute(f"UPDATE StorageRoots SET {col} = ? WHERE id = ?", (value, root_id))
                audit_route.record_change(ctx, conn, "storage_root", root_id, col, None, value)
    runtime.db().write(store)
    return get_root(root_id)


# -- videos on their own disks ---------------------------------------------------------


def get_videos_apart() -> bool:
    row = runtime.db().query_one("SELECT videos_on_own_disks FROM DatabaseMetadata WHERE id = 1")
    return bool(row[0])


def set_videos_apart(ctx: RequestContext, on: Any) -> bool:
    if not isinstance(on, bool):
        raise invalid("on", "must be true or false")

    def change(conn: sqlite3.Connection) -> None:
        if on and conn.execute("SELECT 1 FROM StorageRoots WHERE kind = 'video' AND status = 'active'").fetchone() \
                is None:
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, "add a video disk first")
        old = bool(conn.execute("SELECT videos_on_own_disks FROM DatabaseMetadata WHERE id = 1").fetchone()[0])
        if old != on:
            conn.execute("UPDATE DatabaseMetadata SET videos_on_own_disks = ? WHERE id = 1", (int(on),))
            audit_route.record_change(ctx, conn, "setting", "archive", "videos_on_own_disks", old, on)
    runtime.db().write(change)
    return get_videos_apart()

