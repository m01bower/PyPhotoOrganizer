"""Setting up the four folders on first start: PhotoVault, VideoVault, PhotoRevisions, DeletedVault (CC-059).

What: get_setup says whether this library still needs its folders and suggests them under one base
folder on the disk with the most room; check() looks at four chosen folders without changing
anything; run() makes them and records them as the archive, video, prior revisions and delete vault
roots of this computer.
Why: a first start asked for "a disk" in Settings, took the folder picker's answer without showing
it back, and made "<folder> - Delete vault" and "<folder> - Prior revisions" beside it unasked. The
operator wants one screen: a base folder, four named folders under it, one button that just works,
and each folder renamed or put elsewhere when wanted.
Outcome: the four roots and their locations, every change through the audit route in one
transaction; videos are kept on their own (VideoVault) from then on.

Rules:
- A folder that is not there is made, with the base folder above it. One that is there and empty is
  used. One that holds anything is used only when the operator said so for that folder
  (PRECONDITION_FAILED with details {"needs": "confirm"} otherwise). Nothing is ever mixed silently.
- Refused, in plain words: a relative path, a file, a network share, a place that cannot be written
  to, two folders at the same place, or one inside another.
- Nothing falls back to another place. When making a folder, the write check or the record fails,
  every folder this call made is removed again and nothing is recorded.
- Setup is for a library with no archived file yet: once the archive holds photos, places change in
  Settings, Archive and disks, with the tools that move files there (CONFLICT here).
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now
from core.shared import audit_route, runtime, storage
from core.storage import _roots
from core.shared.places import system_folder_reason

if TYPE_CHECKING:
    from core.storage.service import SetupFolder, SetupFolderCheck, SetupState, StorageRoot

KINDS = ("archive", "video", "prior_revision", "delete_vault")
DEFAULT_NAMES = {"archive": "PhotoVault", "video": "VideoVault", "prior_revision": "PhotoRevisions",
                 "delete_vault": "DeletedVault"}
WORDS = {"archive": "the photo archive", "video": "videos", "prior_revision": "prior revisions",
         "delete_vault": "deleted photos"}
APP_FOLDER = "PyPhotoOrganizer"
COUNT_LIMIT = 100_000
"""Counting what a folder holds stops here: a folder with more says "at least"."""
NETWORK_FS = {"nfs", "nfs4", "cifs", "smb3", "smbfs", "fuse.sshfs", "sshfs", "afs", "ncpfs", "davfs", "fuse.davfs2",
              "fuse.rclone", "fuse.gvfsd-fuse", "9p"}
BAD_NAME_CHARS = set('<>:"/\\|?*')
FILLED = ("archive", "video")


# -- looking at a place ----------------------------------------------------------------------


def _existing_above(path: Path) -> Path | None:
    """The nearest folder at or above path that is there (None: not even the top of the disk)."""
    for p in (path, *path.parents):
        try:
            if p.is_dir():
                return p
            if p.exists():
                return None            # a file on the way: nothing can be made below it
        except OSError:
            return None
    return None


def _mounts() -> list[tuple[str, str]]:
    """(mount point, file system type), longest mount point first. Linux only; empty elsewhere."""
    try:
        with open("/proc/self/mounts", encoding="utf-8") as f:
            rows = [line.split() for line in f]
    except OSError:
        return []
    out = [(r[1].replace("\\040", " "), r[2]) for r in rows if len(r) >= 3]
    return sorted(out, key=lambda m: len(m[0]), reverse=True)


def _on_network(path: Path) -> bool:
    text = str(path)
    if _roots._is_network_share(text):
        return True
    for point, fs in _mounts():
        if text == point or text.startswith(point.rstrip("/") + "/"):
            return fs in NETWORK_FS
    return False


def _free(path: Path) -> int | None:
    above = _existing_above(path)
    if above is None:
        return None
    try:
        return int(shutil.disk_usage(above).free)
    except OSError:
        return None


def _count(path: Path) -> tuple[int, int, bool]:
    """(files, folders, counted all) inside a folder, stopping at COUNT_LIMIT."""
    files = folders = 0
    for _, dirs, names in os.walk(path):
        files += sum(1 for n in names if not storage.is_app_file(n))     # the folder's mark is not a file of yours
        folders += len(dirs)
        if files + folders >= COUNT_LIMIT:
            return files, folders, False
    return files, folders, True


def _key(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _inside(inner: Path, outer: Path) -> bool:
    i, o = _key(inner), _key(outer).rstrip(os.sep)
    return i.startswith(o + os.sep)


def _name_problem(name: Any) -> str | None:
    if not isinstance(name, str) or not name.strip():
        return "it needs a name"
    n = name.strip()
    if n in (".", "..") or any(c in BAD_NAME_CHARS or ord(c) < 32 for c in n):
        return f"the name “{n}” cannot be a folder name (leave out / \\ : * ? \" < > |)"
    if len(n) > 100:
        return "the name is too long (100 letters at most)"
    return None


def _path_problem(text: Any) -> tuple[Path | None, str | None]:
    if not isinstance(text, str) or not text.strip():
        return None, "choose a folder: its full path is needed"
    t = text.strip()
    if _roots._is_network_share(t):
        return None, "it is on a network share; use a disk of this computer"
    if not _roots._is_absolute(t):
        return None, "choose a folder: its full path is needed, such as /home/you/Pictures or D:\\Photos"
    path = Path(os.path.normpath(t))
    if (why := system_folder_reason(str(path))) is not None:
        return path, why
    if path.exists() and not path.is_dir():
        return path, "that is a file, not a folder"
    if _on_network(path):
        return path, "it is on a network share; use a disk of this computer"
    above = _existing_above(path)
    if above is None:
        return path, "there is no disk or folder there"
    if not os.access(above, os.W_OK | os.X_OK):
        return path, ("it cannot be written to" if above == path else
                      f"a folder cannot be made there: {above} cannot be written to")
    return path, None


def _check_one(f: Any) -> SetupFolderCheck:
    kind = f.get("kind") if isinstance(f, dict) else None
    name = (f.get("name") or "").strip() if isinstance(f, dict) and isinstance(f.get("name"), str) else ""
    path, problem = _path_problem(f.get("path") if isinstance(f, dict) else None)
    problem = _name_problem(f.get("name") if isinstance(f, dict) else None) or problem
    exists = bool(path and path.is_dir())
    files = folders = 0
    counted = True
    if exists and path is not None and problem is None:
        try:
            files, folders, counted = _count(path)
        except OSError as exc:
            problem = f"it cannot be read ({exc.strerror or exc})"
    typed = f.get("path") if isinstance(f.get("path"), str) else ""
    return {"kind": kind, "name": name, "path": str(path) if path else typed,
            "exists": exists, "files": files, "folders": folders, "counted_all": counted,
            "free_bytes": _free(path) if path else None, "problem": problem, "in_use": False, "there": exists}


def _check_shape(folders: Any) -> None:
    if not isinstance(folders, list) or not all(isinstance(f, dict) for f in folders):
        raise ServiceError(ErrorCode.INVALID_INPUT, "folders: must be a list of {kind, name, path}", {"field": "folders"})
    kinds = [f.get("kind") for f in folders]
    if sorted(map(str, kinds)) != sorted(KINDS):
        raise ServiceError(ErrorCode.INVALID_INPUT, "folders: give each of archive, video, prior_revision and "
                                                    "delete_vault once", {"field": "folders"})
    for f in folders:
        extra = set(f) - {"kind", "name", "path"}
        if extra:
            raise ServiceError(ErrorCode.INVALID_INPUT, f"folders: unknown key {sorted(extra)[0]}", {"field": "folders"})


def check(folders: Any) -> list[SetupFolderCheck]:
    _check_shape(folders)
    out = [_check_one(f) for f in folders]
    order = {k: i for i, k in enumerate(KINDS)}
    out.sort(key=lambda c: order[c["kind"]])
    names = {c["kind"]: c["name"] or DEFAULT_NAMES[c["kind"]] for c in out}
    for c in out:
        if c["problem"] or not c["path"]:
            continue
        me = Path(c["path"])
        for o in out:
            if o is c or not o["path"] or not _roots._is_absolute(o["path"]):
                continue
            other = Path(o["path"])
            if _key(me) == _key(other):
                c["problem"] = f"it is the same folder as {names[o['kind']]}; each needs its own folder"
            elif _inside(me, other):
                c["problem"] = f"it is inside {names[o['kind']]}; put it beside it instead"
            elif _inside(other, me):
                c["problem"] = f"{names[o['kind']]} is inside it; put them side by side instead"
            if c["problem"]:
                break
    return out


# -- the state of this library -----------------------------------------------------------------


def _archived_files() -> int:
    row = runtime.db().query_one(
        "SELECT COUNT(*) FROM UniquePhotos u JOIN StorageRoots r ON r.id = u.root_id WHERE r.kind IN ('archive', 'video')")
    return int(row[0]) if row else 0


def _archive_there() -> bool:
    here = _roots._here()
    for r in runtime.db().query("SELECT id FROM StorageRoots WHERE kind = 'archive' AND status = 'active'"):
        if r["id"] in here and Path(here[r["id"]]).is_dir():
            return True
    return False


def needed() -> bool:
    return not _archive_there() and _archived_files() == 0


def _is_other_os_system(point: Path) -> bool:
    return (point / "Windows" / "System32").is_dir() or (point / "pagefile.sys").exists() \
        or (point / "hiberfil.sys").exists()


def _disk_places() -> list[Path]:
    """Folders where a base folder could go, one per disk: the home folder first (the operator's choice,
    2026-12-18: photos are not documents or pictures of the desktop's own), then the top of each other
    disk of this computer that can be written to (another system's disk left out)."""
    home = Path.home()
    out = [home]
    tops: list[Path] = []
    if os.name == "nt":  # pragma: no cover - Windows only
        tops = [Path(f"{d}:\\") for d in "DEFGHIJKLMNOPQRSTUVWXYZ"]
    elif sys.platform == "darwin":  # pragma: no cover - macOS only
        tops = [p for p in Path("/Volumes").glob("*") if not p.is_symlink()]
    else:
        user = home.name
        for parent in (Path("/media") / user, Path("/run/media") / user, Path("/mnt")):
            try:
                tops += [p for p in parent.iterdir() if p.is_dir()]
            except OSError:
                pass
    for t in tops:
        try:
            if t.is_dir() and os.access(t, os.W_OK | os.X_OK) and not _on_network(t) and not _is_other_os_system(t):
                out.append(t)
        except OSError:
            continue
    return out


def _disk_of(place: Path) -> tuple[int, int] | None:
    """(device, free bytes) of the disk a place is on."""
    above = _existing_above(place)
    if above is None:
        return None
    try:
        return os.stat(above).st_dev, int(shutil.disk_usage(above).free)
    except OSError:
        return None


def suggested_base() -> str:
    """APP_FOLDER on the disk with the most free room: ~/PyPhotoOrganizer unless another disk has clearly
    more (a quarter more)."""
    best: tuple[int, Path] | None = None
    seen: set[int] = set()
    for i, place in enumerate(_disk_places()):
        disk = _disk_of(place)
        if disk is None:
            continue
        dev, free = disk
        if dev in seen:
            continue
        seen.add(dev)
        if best is None or (i > 0 and free > best[0] * 1.25):
            best = (free, place)
    return str((best[1] if best else Path.home()) / APP_FOLDER)


def defaults(base: str) -> list[SetupFolder]:
    b = Path(os.path.normpath(base.strip())) if isinstance(base, str) and base.strip() else Path(suggested_base())
    return [{"kind": k, "name": DEFAULT_NAMES[k], "path": str(b / DEFAULT_NAMES[k])} for k in KINDS]


def _in_use() -> list[SetupFolderCheck]:
    here = _roots._here()
    out: list[SetupFolderCheck] = []
    for kind in KINDS:
        rows = runtime.db().query("SELECT id, name FROM StorageRoots WHERE kind = ? AND status = 'active' "
                                  "ORDER BY position IS NULL, position, id", (kind,))
        row = next((r for r in rows if r["id"] in here), rows[0] if rows else None)
        if row is None:
            continue
        path = here.get(row["id"])
        there = bool(path) and Path(path).is_dir()
        out.append({"kind": kind, "name": row["name"], "path": path or "", "exists": there, "files": 0, "folders": 0,
                    "counted_all": True, "free_bytes": _free(Path(path)) if path else None,
                    "problem": None if there else ("this computer does not know where it is" if not path
                                                   else "the folder is not there: connect its disk or choose its place"),
                    "in_use": True, "there": there})
    return out


def state(base: Any) -> SetupState:
    if base is not None and not isinstance(base, str):
        raise ServiceError(ErrorCode.INVALID_INPUT, "base: must be the full path of a folder", {"field": "base"})
    need = needed()
    b = base.strip() if isinstance(base, str) and base.strip() else suggested_base()
    if base is not None and not _roots._is_absolute(b):
        raise ServiceError(ErrorCode.INVALID_INPUT, "base: choose a folder: its full path is needed", {"field": "base"})
    from core.storage import _dbplace
    return {"needed": need, "archived_files": _archived_files(), "base": str(Path(os.path.normpath(b))),
            "folders": check(defaults(b)) if need else _in_use(), "database": _dbplace.place(b)}


# -- making the folders and recording them -----------------------------------------------------


def _remove(made: list[Path]) -> None:
    for p in reversed(made):
        try:
            p.rmdir()
        except OSError:
            pass


def _make(path: Path, made: list[Path]) -> None:
    missing = []
    for p in (path, *path.parents):
        if p.is_dir():
            break
        missing.append(p)
    for p in reversed(missing):
        p.mkdir()
        made.append(p)


def _write_check(path: Path) -> None:
    probe = path / f".pyphoto-write-check-{uuid.uuid4().hex}"
    try:
        probe.write_bytes(b"ok")
        if probe.read_bytes() != b"ok":
            raise OSError("what was written could not be read back")
    finally:
        probe.unlink(missing_ok=True)


def _record(ctx: RequestContext, chosen: list[SetupFolderCheck]) -> list[int]:
    mid = storage.machine_id()
    volumes = {c["kind"]: _roots.volume_of(Path(c["path"])) for c in chosen}

    def write(conn: sqlite3.Connection) -> list[int]:
        ids = []
        for old in conn.execute("SELECT id FROM StorageRoots WHERE kind IN (?,?,?,?) AND status != 'retired'",
                                KINDS).fetchall():
            conn.execute("UPDATE StorageRoots SET status = 'retired' WHERE id = ?", (old[0],))
            audit_route.record_change(ctx, conn, "storage_root", old[0], "status", "active", "retired")
        for c in chosen:
            kind = c["kind"]
            pos = lim = None
            if kind in FILLED:
                lim = _roots.DEFAULT_FILL_LIMIT
                pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM StorageRoots WHERE kind = ?",
                                   (kind,)).fetchone()[0]
            label, serial = volumes[kind]
            rid = int(conn.execute("INSERT INTO StorageRoots (kind, name, position, fill_limit_pct, status, volume_label, "
                                   "volume_serial, created_timestamp) VALUES (?,?,?,?, 'active', ?,?,?)",
                                   (kind, c["name"], pos, lim, label, serial, utc_now())).lastrowid)
            audit_route.record_change(ctx, conn, "storage_root", rid, "created", None,
                                      {"kind": kind, "name": c["name"], "position": pos, "fill_limit_pct": lim})
            conn.execute("INSERT INTO RootLocations (root_id, machine_id, path, verified_timestamp) VALUES (?,?,?,?)",
                         (rid, mid, c["path"], utc_now()))
            audit_route.record_change(ctx, conn, "storage_root", rid, "location", None,
                                      {"machine_id": mid, "path": c["path"]})
            ids.append(rid)
        old = bool(conn.execute("SELECT videos_on_own_disks FROM DatabaseMetadata WHERE id = 1").fetchone()[0])
        if not old:
            conn.execute("UPDATE DatabaseMetadata SET videos_on_own_disks = 1 WHERE id = 1")
            audit_route.record_change(ctx, conn, "setting", "archive", "videos_on_own_disks", False, True)
        return ids
    return list(runtime.db().write(write))


def run(ctx: RequestContext, folders: Any, use_anyway: Any) -> list[StorageRoot]:
    if use_anyway is None:
        use_anyway = []
    if not isinstance(use_anyway, list) or any(k not in KINDS for k in use_anyway):
        raise ServiceError(ErrorCode.INVALID_INPUT, "use_anyway: must list folder kinds", {"field": "use_anyway"})
    checks = check(folders)
    if not needed():
        raise ServiceError(ErrorCode.CONFLICT, "your folders are already set up and the archive holds photos; "
                                               "change a place in Settings, Archive and disks")
    for c in checks:
        if c["problem"]:
            raise ServiceError(ErrorCode.INVALID_INPUT, f"{c['name'] or DEFAULT_NAMES[c['kind']]}: {c['problem']}",
                               {"field": "folders", "kind": c["kind"]})
    for c in checks:
        if c["exists"] and (c["files"] or c["folders"]) and c["kind"] not in use_anyway:
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, f"{c['name']} already has things in it",
                               {"needs": "confirm", "kind": c["kind"], "files": c["files"], "folders": c["folders"]})
    made: list[Path] = []
    try:
        for c in checks:
            path = Path(c["path"])
            try:
                _make(path, made)
                _write_check(path)
            except OSError as exc:
                raise ServiceError(ErrorCode.EXTERNAL_FAILED,
                                   f"the folder {c['name']} could not be made at {path} ({exc.strerror or exc}). "
                                   "Nothing was set up", {"kind": c["kind"]}) from exc
        try:
            ids = _record(ctx, checks)
        except (sqlite3.Error, OSError) as exc:
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the folders could not be recorded ({exc}). Nothing was set up"
                               ) from exc
    except BaseException:
        _remove(made)
        raise
    from core.storage import _find
    for rid, c in zip(ids, checks):
        _find.mark(rid, Path(c["path"]))   # the library's mark, so a renamed base folder is found again (CC-083)
    return [_roots.get_root(i) for i in ids]
