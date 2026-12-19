"""The delete vault and prior-revisions folders every archive needs, and tidying a vault into its own folder (CC-026).

What: ensure(kind) gives the root of that kind in use on this machine, making the default one
when none exists: a folder beside the first archive disk's folder, on the same disk, named
"<archive folder> - Delete vault" or "<archive folder> - Prior revisions". ensure(kind, location)
makes a place the operator chose the one in use from now on. make_missing() makes the defaults
when an archive disk is first located. tidy() moves a delete vault whose year folders sit straight
in a chosen folder into its own "Delete vault" folder there.
Why: Delete moves photos into the delete vault, and every new revision (an applied rotation, a
better copy, a check-in) keeps the old file among the prior revisions. A fresh install only set up
the archive, so both were dead ends; and a folder picked by hand got the vault's years mixed in
with whatever else it held.
Outcome: each new root, location and tidied file is recorded through the audit route.

Rules:
- A chosen folder is where the vault goes: the app makes its own named folder inside it ("Delete
  vault", "Prior revisions"), unless the chosen folder is empty and already has that name (any
  case), which is then used as it is.
- A default is never inside the archive folder (it would read as archive content) and never on
  another disk: when the folder beside the archive cannot be made, PRECONDITION_FAILED with
  details {"needs": "choose_folder"} asks the operator to choose a place.
- A root of the kind that exists but cannot be used here is never replaced silently: this
  computer not knowing where it is gives {"needs": "locate", "root_id"}; its folder missing or
  read-only gives {"needs": "choose_folder", "root_id"}.
- A chosen place retires the kind's other active roots. Their files stay where they are: photos
  already in the vault can still be brought back, prior revisions stay readable.
- Tidying moves only the files the vault recorded (DeletedFiles rows still in the vault), keeps
  their relative paths, removes only year folders it emptied, and puts every file back when any
  move or the record fails.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.db.connection import utc_now
from core.shared import audit_route, runtime, storage
from core.storage import _roots

if TYPE_CHECKING:
    from core.storage.service import EnsuredRoot, TidyPreview

NAMES = {"delete_vault": "Delete vault", "prior_revision": "Prior revisions"}
"""The kinds a core action needs and a fresh install lacks, with the name of the root and of its own folder."""


def _usable(path: Path) -> bool:
    return path.is_dir() and os.access(path, os.W_OK | os.X_OK)


def _tidy_name(path: Path, kind: str, root_name: str | None = None) -> bool:
    """The folder is the kind's own: named for it, alone or after the archive folder's name, or named
    as its root (the first-start setup's DeletedVault, CC-059)."""
    own = path.name.casefold()
    return own.endswith(NAMES[kind].casefold()) or (bool(root_name) and own == str(root_name).casefold())


def _needs(kind: str, message: str, needs: str, root_id: int | None = None) -> ServiceError:
    details: dict[str, Any] = {"needs": needs, "kind": kind}
    if root_id is not None:
        details["root_id"] = root_id
    return ServiceError(ErrorCode.PRECONDITION_FAILED, message, details)


def _active(kind: str) -> list[Any]:
    return runtime.db().query("SELECT * FROM StorageRoots WHERE kind = ? AND status = 'active' "
                              "ORDER BY position IS NULL, position, id", (kind,))


def _in_use(kind: str) -> tuple[int, Path] | None:
    here = _roots._here()
    for r in _active(kind):
        if r["id"] in here and _usable(Path(here[r["id"]])):
            return r["id"], Path(here[r["id"]])
    return None


def _result(kind: str, rid: int, created: bool, folder_name: str | None, path: Path) -> EnsuredRoot:
    root = _roots.get_root(rid)
    return {"root": root, "created": created, "folder_name": folder_name,
            "untidy": kind == "delete_vault" and not _tidy_name(path, kind, root["name"])}


def _mark(root_id: int, folder: Path) -> None:
    from core.storage import _find                   # here: _find imports this module's neighbours
    _find.mark(root_id, folder)                      # best effort: the library's mark (CC-083)


def _store(ctx: RequestContext, kind: str, path: Path, retire: list[int]) -> int:
    """A new active root of the kind, located at path on this machine; the roots in retire are retired."""
    label, serial = _roots.volume_of(path)
    mid, name = storage.machine_id(), NAMES[kind]

    def write(conn: sqlite3.Connection) -> int:
        rid = int(conn.execute("INSERT INTO StorageRoots (kind, name, status, volume_label, volume_serial, "
                               "created_timestamp) VALUES (?, ?, 'active', ?, ?, ?)",
                               (kind, name, label, serial, utc_now())).lastrowid)
        audit_route.record_change(ctx, conn, "storage_root", rid, "created", None,
                                  {"kind": kind, "name": name, "position": None, "fill_limit_pct": None})
        conn.execute("INSERT INTO RootLocations (root_id, machine_id, path, verified_timestamp) VALUES (?,?,?,?)",
                     (rid, mid, str(path), utc_now()))
        audit_route.record_change(ctx, conn, "storage_root", rid, "location", None,
                                  {"machine_id": mid, "path": str(path)})
        for old in retire:
            conn.execute("UPDATE StorageRoots SET status = 'retired' WHERE id = ?", (old,))
            audit_route.record_change(ctx, conn, "storage_root", old, "status", "active", "retired")
        return rid
    return int(runtime.db().write(write))


# -- the default, beside the archive folder ------------------------------------------------


def _archive_folder(kind: str) -> Path:
    here = _roots._here()
    for r in runtime.db().query("SELECT id FROM StorageRoots WHERE kind = 'archive' AND status != 'retired' "
                                "ORDER BY position IS NULL, position, id"):
        if r["id"] in here and Path(here[r["id"]]).is_dir():
            return Path(here[r["id"]])
    raise _needs(kind, "no archive folder is found on this computer to put it beside", "choose_folder")


def _make_default(ctx: RequestContext, kind: str) -> EnsuredRoot:
    archive = _archive_folder(kind)
    if archive.parent == archive:
        raise _needs(kind, "the archive folder is the top of its disk, so there is no room beside it", "choose_folder")
    target = archive.parent / f"{archive.name} - {NAMES[kind]}"
    try:
        disk = os.stat(archive).st_dev
        if os.stat(archive.parent).st_dev != disk:
            raise _needs(kind, "the folder holding the archive folder is on another disk", "choose_folder")
        target.mkdir(exist_ok=True)
        if not _usable(target) or os.stat(target).st_dev != disk:
            raise _needs(kind, f"the folder {target.name} beside the archive cannot be used", "choose_folder")
    except OSError as exc:
        raise _needs(kind, f"the folder {target.name} could not be made beside the archive folder "
                           f"({exc.strerror or exc})", "choose_folder") from exc
    rid = _store(ctx, kind, target, [])
    _mark(rid, target)
    return _result(kind, rid, True, target.name, target)


# -- a place the operator chose ------------------------------------------------------------


def _place(location: Any) -> Path:
    """The chosen place: an absolute folder of this computer that can be written to."""
    if not isinstance(location, str) or not location.strip():
        raise invalid("location", "choose a folder: the full path of a folder is needed")
    text = location.strip()
    if _roots._is_network_share(text):
        raise invalid("location", "it cannot be on a network share; use a disk of this computer")
    if not _roots._is_absolute(text):
        raise invalid("location", "choose a folder: the full path of a folder is needed")
    path = Path(os.path.normpath(text))
    if path.exists() and not path.is_dir():
        raise invalid("location", "that is a file, not a folder")
    if not path.is_dir():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "that folder cannot be found on this computer")
    if not _usable(path):
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "that folder cannot be written to")
    return path


def _target(kind: str, place: Path) -> Path:
    """The folder used for a chosen place: its own named folder inside it, or the place itself when it
    is empty and already has that name."""
    own = place.name.casefold() == NAMES[kind].casefold() and \
        not any(not storage.is_app_file(p.name) for p in place.iterdir())      # its own mark does not count
    target = place if own else place / NAMES[kind]
    here = _roots._here()
    for r in runtime.db().query("SELECT id FROM StorageRoots WHERE kind IN ('archive', 'video')"):
        disk = here.get(r["id"])
        if disk and (target == Path(disk) or Path(disk) in target.parents):
            raise invalid("location", "that folder is inside the archive; choose a place outside it")
    return target


def _check_kind(kind: Any) -> None:
    if kind not in NAMES:
        raise invalid("kind", f"must be one of {', '.join(NAMES)}")


def folder_for(kind: Any, location: Any) -> str:
    _check_kind(kind)
    return str(_target(kind, _place(location)))


def choose(ctx: RequestContext, kind: Any, location: Any) -> EnsuredRoot:
    _check_kind(kind)
    place = _place(location)
    now = _in_use(kind)
    if now is not None and now[1] == place:                # the folder in use itself: nothing changes
        return _result(kind, now[0], False, None, place)
    target = _target(kind, place)
    if now is not None and now[1] == target:
        return _result(kind, now[0], False, None, target)
    try:
        target.mkdir(exist_ok=True)
    except OSError as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the folder {target.name} could not be made there "
                                                      f"({exc.strerror or exc})") from exc
    rid = _store(ctx, kind, target, [r["id"] for r in _active(kind)])
    _mark(rid, target)
    return _result(kind, rid, True, None, target)


def ensure(ctx: RequestContext, kind: Any) -> EnsuredRoot:
    _check_kind(kind)
    now = _in_use(kind)
    if now is not None:
        return _result(kind, now[0], False, None, now[1])
    active = _active(kind)
    if not active:
        return _make_default(ctx, kind)
    first = active[0]["id"]
    what = NAMES[kind].lower()
    if all(r["id"] not in _roots._here() for r in active):
        raise _needs(kind, f"this computer does not know where the {what} folder is", "locate", first)
    raise _needs(kind, f"the {what} folder is not there or cannot be written to: plug in its disk, "
                       "or choose another place", "choose_folder", first)


def make_missing(ctx: RequestContext) -> None:
    """After an archive disk is located: make the default of each kind that has no active root.
    One that cannot be made is left; the action that needs it asks then."""
    for kind in NAMES:
        if not _active(kind):
            try:
                _make_default(ctx, kind)
            except ServiceError:
                pass


# -- tidying a delete vault into its own folder --------------------------------------------


def _vault_rows(root_id: int) -> list[Any]:
    return runtime.db().query("SELECT id, photo_id, relative_vault_path FROM DeletedFiles WHERE vault_root_id = ? "
                              "AND COALESCE(is_restored, 0) = 0 AND purged_timestamp IS NULL "
                              "AND relative_vault_path IS NOT NULL ORDER BY id", (root_id,))


def _tidy_plan(root_id: Any) -> tuple[TidyPreview, list[tuple[Any, Path, Path]]]:
    row = _roots._row(root_id)
    if row["kind"] != "delete_vault":
        raise invalid("root_id", "only a delete vault can be tidied into its own folder")
    place = storage.root_location(runtime.db(), root_id)         # PRECONDITION_FAILED: not located here
    needed = not _tidy_name(place, "delete_vault", row["name"])
    folder = place / NAMES["delete_vault"] if needed else place
    moves, missing = [], 0
    for r in _vault_rows(root_id) if needed else []:
        rel = storage.check_relative_path(r["relative_vault_path"])
        src = place / Path(*rel.split("/"))
        if src.is_file():
            moves.append((r, src, folder / Path(*rel.split("/"))))
        else:
            missing += 1
    preview: TidyPreview = {"root_id": root_id, "needed": needed, "files": len(moves), "missing": missing,
                            "place": str(place), "folder": str(folder)}
    return preview, moves


def tidy_preview(root_id: Any) -> TidyPreview:
    return _tidy_plan(root_id)[0]


def _drop_empty(folder: Path, stop: Path) -> None:
    """Remove folder and its parents up to (not including) stop, each only while it is empty."""
    while folder != stop and stop in folder.parents:
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent


def tidy(ctx: RequestContext, root_id: Any) -> TidyPreview:
    preview, moves = _tidy_plan(root_id)
    if not preview["needed"]:
        raise ServiceError(ErrorCode.CONFLICT, "the delete vault is already in its own folder", {"root_id": root_id})
    place, folder = Path(preview["place"]), Path(preview["folder"])
    made = not folder.exists()
    done: list[tuple[Path, Path]] = []
    mid = storage.machine_id()

    def put_back() -> None:
        for src, dst in reversed(done):
            try:
                shutil.move(str(dst), str(src))
                _drop_empty(dst.parent, folder)
            except OSError:
                pass
        if made:
            _drop_empty(folder, place)

    try:
        folder.mkdir(exist_ok=True)
        for _, src, dst in moves:
            if dst.exists():
                raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"a file named {dst.name} is already in {folder.name}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            done.append((src, dst))

        def write(conn: sqlite3.Connection) -> None:
            conn.execute("UPDATE RootLocations SET path = ?, verified_timestamp = ? WHERE root_id = ? AND machine_id = ?",
                         (str(folder), utc_now(), root_id, mid))
            audit_route.record_change(ctx, conn, "storage_root", root_id, "location",
                                      {"machine_id": mid, "path": str(place)}, {"machine_id": mid, "path": str(folder)})
            for r, _, _ in moves:
                audit_route.record_change(ctx, conn, "photo", r["photo_id"], "vault_tidied",
                                          {"deleted_id": r["id"], "folder": str(place)},
                                          {"deleted_id": r["id"], "folder": str(folder)})
        runtime.db().write(write)
    except ServiceError as exc:
        put_back()
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the tidy stopped and every file was put back: {exc.message}",
                           {"root_id": root_id}) from exc
    except (OSError, sqlite3.Error) as exc:
        put_back()
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the tidy stopped and every file was put back: {exc}",
                           {"root_id": root_id}) from exc
    for src, _ in done:
        _drop_empty(src.parent, place)
    _move_mark(int(root_id), place, folder)
    return preview


def _move_mark(root_id: int, place: Path, folder: Path) -> None:
    """The vault's mark goes with it into its own folder (best effort; a mark of another root stays)."""
    from core.storage import _find                   # here: _find imports this module's neighbours
    old = _find._read_mark(place)
    if old is not None and old.get("root_id") == root_id:
        try:
            (place / storage.FOLDER_MARK).unlink()
        except OSError:
            pass
    _find.mark(root_id, folder)
