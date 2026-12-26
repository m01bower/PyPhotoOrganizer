"""L7 stand-in: storage roots kept in memory.

Sample roots: two archive disks (the first located on this machine, the
second not), a video disk, the prior revision archive and the delete vault.
The Tuscany photos (1-18) sit in today's month-name layout, so Move into
standard layout has work to do. A location is accepted when the folder exists.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, get_args

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import JobId, Page, RootId
from core.db.connection import utc_now
from core.jobs.service import get_job
from core.shared import fakes, runtime
from core.storage.service import (AboutDisk, AboutInfo, DatabaseCheck, DatabaseMove, EnsuredRoot, FolderSearch, MissingFolder, LayoutPreview, RootKind, SetupFolder, SetupFolderCheck, SetupKind,
                                  SetupState, SpecialKind, StorageRoot, StorageRootChanges, StorageRootSpec,
                                  TidyPreview, VersionCopy)

CREATABLE = ("archive", "video", "prior_revision", "delete_vault", "backup")
FILLED = ("archive", "video")
STATUSES = ("active", "full", "retired")
TB = 1_000_000_000_000

_roots: dict[int, dict[str, Any]] = {}
_locations: dict[int, str] = {}
_state: dict[str, Any] = {}


def _reset() -> None:
    _roots.clear()
    _locations.clear()
    for rid, kind, name, pos, limit, years, used in [
        (1, "archive", "Archive disk A", 1, 90, (1987, 2022), int(1.6 * TB)),
        (2, "archive", "Archive disk B", 2, 90, None, 0),
        (3, "video", "Video disk", 1, 90, None, 0),
        (4, "prior_revision", "Prior revisions", None, None, None, 40_000_000_000),
        (5, "delete_vault", "Delete vault", None, None, None, 9_000_000),
    ]:
        _roots[rid] = {"root_id": rid, "kind": kind, "name": name, "position": pos, "fill_limit_pct": limit,
                       "status": "active", "volume_label": name.upper().replace(" ", "_")[:11],
                       "years": years, "used": used, "size": 2 * TB}
    _locations.update({1: "/srv/photos/archive-a", 4: "/srv/photos/prior", 5: "/srv/photos/vault"})
    _state.clear()
    _state.update({"videos_on_own_disks": False, "next_root": 6, "old_layout": set(range(1, 19)), "runs": {}})


_reset()
fakes.on_reset(_reset)


def _shape(r: dict[str, Any]) -> StorageRoot:
    here = r["root_id"] in _locations
    years = r["years"]
    return {"root_id": r["root_id"], "kind": r["kind"], "name": r["name"], "position": r["position"],
            "fill_limit_pct": r["fill_limit_pct"], "status": r["status"], "volume_label": r["volume_label"],
            "located_here": here, "used_bytes": r["used"] if here else None,
            "free_bytes": r["size"] - r["used"] if here else None,
            "first_year": years[0] if years else None, "last_year": years[1] if years else None}


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def _ordered() -> list[dict[str, Any]]:
    kinds = list(get_args(RootKind))
    return sorted(_roots.values(), key=lambda r: (kinds.index(r["kind"]), r["position"] or 0, r["root_id"]))


def _root(root_id: RootId) -> dict[str, Any]:
    r = _roots.get(root_id)
    if r is None:
        raise not_found("storage_root", root_id)
    return r


def _check_fill(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 100:
        raise invalid("fill_limit_pct", "must be 1 to 100")
    return value


def _check_position(kind: str, position: Any, root_id: int | None) -> None:
    if not isinstance(position, int) or isinstance(position, bool) or position < 1:
        raise invalid("position", "must be a whole number from 1")
    if any(r["kind"] == kind and r["position"] == position and r["root_id"] != root_id for r in _roots.values()):
        raise ServiceError(ErrorCode.CONFLICT, f"another {kind} disk is number {position}", {"position": position})


def list_storage_roots(ctx: RequestContext, kind: RootKind | None = None, cursor: str | None = None,
                       page_size: int | None = None) -> Page[StorageRoot]:
    if kind is not None and kind not in get_args(RootKind):
        raise invalid("kind", "unknown storage root kind")
    return _page([_shape(r) for r in _ordered() if kind is None or r["kind"] == kind], cursor, page_size)


def get_storage_root(ctx: RequestContext, root_id: RootId) -> StorageRoot:
    return _shape(_root(root_id))


def create_storage_root(ctx: RequestContext, spec: StorageRootSpec) -> StorageRoot:
    kind = spec.get("kind")
    if kind not in CREATABLE:
        raise invalid("kind", f"must be one of {', '.join(CREATABLE)}; other kinds are made with what uses them")
    name = (spec.get("name") or "").strip()
    if not name:
        raise invalid("name", "a root needs a name")
    position, limit = spec.get("position"), spec.get("fill_limit_pct")
    with fakes.lock():
        if kind in FILLED:
            limit = 90 if limit is None else _check_fill(limit)
            if position is None:
                position = max((r["position"] or 0 for r in _roots.values() if r["kind"] == kind), default=0) + 1
            _check_position(kind, position, None)
        elif position is not None or limit is not None:
            raise invalid("position", f"a {kind} root has no fill order or fill limit")
        rid = _state["next_root"]
        _state["next_root"] += 1
        _roots[rid] = {"root_id": rid, "kind": kind, "name": name, "position": position, "fill_limit_pct": limit,
                       "status": "active", "volume_label": None, "years": None, "used": 0, "size": 2 * TB}
        return _shape(_roots[rid])


def update_storage_root(ctx: RequestContext, root_id: RootId, changes: StorageRootChanges) -> StorageRoot:
    with fakes.lock():
        r = _root(root_id)
        unknown = set(changes) - {"name", "position", "fill_limit_pct", "status"}
        if unknown:
            raise invalid(sorted(unknown)[0], "cannot be changed")
        new = dict(r)
        if "name" in changes:
            new["name"] = (changes["name"] or "").strip()
            if not new["name"]:
                raise invalid("name", "a root needs a name")
        if "position" in changes or "fill_limit_pct" in changes:
            if r["kind"] not in FILLED:
                raise invalid("position", f"a {r['kind']} root has no fill order or fill limit")
            if "position" in changes:
                _check_position(r["kind"], changes["position"], root_id)
                new["position"] = changes["position"]
            if "fill_limit_pct" in changes:
                new["fill_limit_pct"] = _check_fill(changes["fill_limit_pct"])
        if "status" in changes:
            if changes["status"] not in STATUSES:
                raise invalid("status", "must be active, full or retired")
            new["status"] = changes["status"]
            if new["status"] == "retired" and r["kind"] == "archive" and r["status"] == "active" and not any(
                    o["kind"] == "archive" and o["status"] == "active" and o["root_id"] != root_id
                    for o in _roots.values()):
                raise ServiceError(ErrorCode.CONFLICT, "the archive needs at least one active disk")
        r.update(new)
        return _shape(r)


def _is_absolute(location: str) -> bool:
    return location.startswith("/") or bool(re.match(r"^[A-Za-z]:[\\/]", location)) or location.startswith("\\\\")


def set_root_location(ctx: RequestContext, root_id: RootId, location: str) -> StorageRoot:
    r = _root(root_id)
    if not isinstance(location, str) or not location.strip() or not _is_absolute(location.strip()):
        raise invalid("location", "choose a folder: the full path of a folder is needed")
    path = Path(location.strip())
    if not path.is_dir() or not os.access(path, os.R_OK):
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "that folder cannot be found or read on this computer",
                           {"root_id": root_id})
    _locations[root_id] = str(path)
    if r["kind"] == "archive":
        for kind in NAMES:
            if not _active(kind):
                _make_default(kind)
    return _shape(r)


# -- the delete vault and prior revisions (CC-026): no files are made or moved -------------
NAMES = {"delete_vault": "Delete vault", "prior_revision": "Prior revisions"}


def _active(kind: str) -> list[dict[str, Any]]:
    return [r for r in _ordered() if r["kind"] == kind and r["status"] == "active"]


def _new(kind: str, path: str) -> int:
    rid = _state["next_root"]
    _state["next_root"] += 1
    _roots[rid] = {"root_id": rid, "kind": kind, "name": NAMES[kind], "position": None, "fill_limit_pct": None,
                   "status": "active", "volume_label": None, "years": None, "used": 0, "size": 2 * TB}
    _locations[rid] = path
    return rid


def _ensured(kind: str, rid: int, created: bool, folder_name: str | None) -> EnsuredRoot:
    untidy = kind == "delete_vault" and not Path(_locations[rid]).name.casefold().endswith("delete vault")
    return {"root": _shape(_roots[rid]), "created": created, "folder_name": folder_name, "untidy": untidy}


def _make_default(kind: str) -> EnsuredRoot:
    archive = next((r for r in _ordered() if r["kind"] == "archive" and r["root_id"] in _locations), None)
    if archive is None:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "no archive folder is found on this computer to put it beside",
                           {"needs": "choose_folder", "kind": kind})
    where = Path(_locations[archive["root_id"]])
    target = where.parent / f"{where.name} - {NAMES[kind]}"
    return _ensured(kind, _new(kind, str(target)), True, target.name)


def _target(kind: str, location: Any) -> Path:
    if not isinstance(location, str) or not location.strip() or not _is_absolute(location.strip()):
        raise invalid("location", "choose a folder: the full path of a folder is needed")
    place = Path(location.strip())
    if not place.is_dir():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "that folder cannot be found on this computer")
    own = place.name.casefold() == NAMES[kind].casefold() and not any(place.iterdir())
    target = place if own else place / NAMES[kind]
    for r in _roots.values():
        disk = _locations.get(r["root_id"])
        if r["kind"] in FILLED and disk and (target == Path(disk) or Path(disk) in target.parents):
            raise invalid("location", "that folder is inside the archive; choose a place outside it")
    return target


def _check_kind(kind: Any) -> None:
    if kind not in NAMES:
        raise invalid("kind", f"must be one of {', '.join(NAMES)}")


def get_root_in_use(ctx: RequestContext, kind: SpecialKind) -> EnsuredRoot:
    return _ensure(kind, None)


def set_root_place(ctx: RequestContext, kind: SpecialKind, location: str) -> EnsuredRoot:
    if location is None:
        raise invalid("location", "choose a folder: the full path of a folder is needed")
    return _ensure(kind, location)


def _ensure(kind: Any, location: Any) -> EnsuredRoot:
    _check_kind(kind)
    with fakes.lock():
        active = _active(kind)
        here = [r for r in active if r["root_id"] in _locations]
        if location is not None:
            target = _target(kind, location)
            if here and Path(_locations[here[0]["root_id"]]) in (target, Path(location.strip())):
                return _ensured(kind, here[0]["root_id"], False, None)
            for r in active:
                r["status"] = "retired"
            return _ensured(kind, _new(kind, str(target)), True, None)
        if here:
            return _ensured(kind, here[0]["root_id"], False, None)
        if not active:
            return _make_default(kind)
        raise ServiceError(ErrorCode.PRECONDITION_FAILED,
                           f"this computer does not know where the {NAMES[kind].lower()} folder is",
                           {"needs": "locate", "kind": kind, "root_id": active[0]["root_id"]})


def preview_root_place(ctx: RequestContext, kind: SpecialKind, location: str) -> str:
    _check_kind(kind)
    return str(_target(kind, location))


def _tidy_preview(root_id: RootId) -> TidyPreview:
    r = _root(root_id)
    if r["kind"] != "delete_vault":
        raise invalid("root_id", "only a delete vault can be tidied into its own folder")
    if root_id not in _locations:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "this computer does not know where that storage is yet",
                           {"root_id": root_id})
    place = Path(_locations[root_id])
    needed = not place.name.casefold().endswith("delete vault")
    files = len(fakes.library().vault) if needed else 0
    return {"root_id": root_id, "needed": needed, "files": files, "missing": 0, "place": str(place),
            "folder": str(place / "Delete vault" if needed else place)}


def preview_vault_own_folder(ctx: RequestContext, root_id: RootId) -> TidyPreview:
    return _tidy_preview(root_id)


def set_vault_own_folder(ctx: RequestContext, root_id: RootId) -> TidyPreview:
    with fakes.lock():
        p = _tidy_preview(root_id)
        if not p["needed"]:
            raise ServiceError(ErrorCode.CONFLICT, "the delete vault is already in its own folder", {"root_id": root_id})
        _locations[root_id] = p["folder"]
        return p


# -- the first-start setup (CC-059): the sample library is set up; checks look at the real folders ---
SETUP_KINDS = ("archive", "video", "prior_revision", "delete_vault")


def get_version_copy(ctx: RequestContext) -> VersionCopy:
    return {"problem": None, "folder": os.path.dirname(STANDIN_DB)}


def get_about(ctx: RequestContext) -> AboutInfo:
    from core.storage import _about
    disks: list[AboutDisk] = [
        {"name": r["name"], "kind": r["kind"], "location": _locations.get(r["root_id"]),
         "there": bool(_locations.get(r["root_id"])) and os.path.isdir(_locations[r["root_id"]])}
        for r in _ordered() if r["kind"] in _about.ABOUT_KINDS and r["status"] != "retired"]
    return {"version": _about.version(), "build_date": _about.build_date(), "database": STANDIN_DB,
            "disks": disks, "settings_folder": "(stand-in)", "log_folder": _about.log_folder(),
            "system": _about.system()}


def get_setup(ctx: RequestContext, base: str | None = None) -> SetupState:
    from core.storage import _setup
    if base is not None and (not isinstance(base, str) or not _is_absolute(base.strip())):
        raise invalid("base", "choose a folder: its full path is needed")
    out: list[SetupFolderCheck] = []
    for kind in SETUP_KINDS:
        r = next((x for x in _ordered() if x["kind"] == kind and x["status"] == "active"), None)
        if r is None:
            continue
        path = _locations.get(r["root_id"], "")
        out.append({"kind": kind, "name": r["name"], "path": path, "exists": bool(path), "files": 0,  # type: ignore[typeddict-item]
                    "folders": 0, "counted_all": True, "free_bytes": r["size"] - r["used"] if path else None,
                    "problem": None if path else "this computer does not know where it is", "in_use": True,
                    "there": bool(path)})
    b = base.strip() if isinstance(base, str) else _setup.suggested_base()
    return {"needed": False, "archived_files": len(fakes.library().photos), "base": b, "folders": out,
            "database": {"path": STANDIN_DB, "folder": str(Path(STANDIN_DB).parent),
                         "suggested": str(Path(b).parent / (Path(b).name + "-DB")), "can_move": False,
                         "why_not": "the sample library's database stays where it is"}}


STANDIN_DB = "/srv/photos/PyPhotoOrganizer.pyphoto.db"


def preview_database_place(ctx: RequestContext, folder: str, photo_folders: list[str] | None = None) -> DatabaseCheck:
    from core.storage import _dbplace
    t = folder.strip() if isinstance(folder, str) else ""
    if not t or not (_is_absolute(t)):
        raise invalid("folder", "choose a folder: its full path is needed")
    if photo_folders is not None and (not isinstance(photo_folders, list)
                                      or not all(isinstance(p, str) for p in photo_folders)):
        raise invalid("photo_folders", "must be a list of full paths")
    place = Path(t)
    photos = [Path(p) for r, p in _locations.items() if _roots[r]["kind"] in SETUP_KINDS] + \
        [Path(p) for p in photo_folders or []]
    problem = None
    if t.startswith(("//", "\\\\")):
        problem = _dbplace.ON_NETWORK
    elif any(place == p or p in place.parents for p in photos):
        problem = _dbplace.IN_PHOTOS
    return {"folder": str(place), "path": str(place / _dbplace.DB_NAME), "exists": place.is_dir(),
            "free_bytes": 2 * TB, "problem": problem, "same": str(place) == str(Path(STANDIN_DB).parent)}


def set_database_place(ctx: RequestContext, folder: str) -> DatabaseMove:
    preview_database_place(ctx, folder)
    raise ServiceError(ErrorCode.PRECONDITION_FAILED, "the sample library's database stays where it is")


def preview_setup(ctx: RequestContext, folders: list[SetupFolder]) -> list[SetupFolderCheck]:
    from core.storage import _setup
    return _setup.check(folders)


def set_up_folders(ctx: RequestContext, folders: list[SetupFolder], use_anyway: list[SetupKind]) -> list[StorageRoot]:
    from core.storage import _setup
    _setup.check(folders)
    if use_anyway is not None and (not isinstance(use_anyway, list) or any(k not in SETUP_KINDS for k in use_anyway)):
        raise invalid("use_anyway", "must list folder kinds")
    raise ServiceError(ErrorCode.CONFLICT, "your folders are already set up and the archive holds photos; "
                                           "change a place in Settings, Archive and disks")


def list_missing_root_locations(ctx: RequestContext, cursor: str | None = None,
                                page_size: int | None = None) -> Page[StorageRoot]:
    rows = [_shape(r) for r in _ordered() if r["status"] != "retired" and r["root_id"] not in _locations]
    return _page(rows, cursor, page_size)


def get_videos_on_own_disks(ctx: RequestContext) -> bool:
    return bool(_state["videos_on_own_disks"])


def set_videos_on_own_disks(ctx: RequestContext, on: bool) -> bool:
    if on and not any(r["kind"] == "video" and r["status"] == "active" for r in _roots.values()):
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "add a video disk first")
    _state["videos_on_own_disks"] = bool(on)
    return bool(on)


def _folders(pid: int) -> tuple[str, str]:
    p = fakes.library().photos.get(pid)
    taken = (p.taken if p and p.taken else "2019-06-14")[:10]
    y, m, d = taken.split("-")
    month = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December"][int(m) - 1]
    return f"{y}/{m}-{month}/{d}", f"{y}/{m}/{d}"


def preview_move_into_standard_layout(ctx: RequestContext) -> LayoutPreview:
    lib = fakes.library()
    old = sorted(pid for pid in _state["old_layout"] if pid in lib.photos)
    sample = []
    for pid in old[:20]:
        before, after = _folders(pid)
        sample.append({"photo_id": pid, "file_name": lib.photos[pid].file_name, "old_folder": before,
                       "new_folder": after})
    return {"files_to_move": len(old), "files_in_place": len(lib.photos) - len(old),
            "roots": [1] if old else [], "sample": sample}  # type: ignore[typeddict-item]


def _move(handle):  # type: ignore[no-untyped-def]
    undo_of = handle.params.get("undo_of")
    with fakes.lock():
        if undo_of is None:
            moved = sorted(pid for pid in _state["old_layout"] if pid in fakes.library().photos)
            _state["old_layout"] -= set(moved)
            _state["runs"][handle.job_id] = {"moved": moved, "undone": False}
        else:
            run = _state["runs"][undo_of]
            moved = run["moved"]
            _state["old_layout"] |= set(moved)
            run["undone"] = True
    handle.progress(len(moved), len(moved))
    return {"changed": len(moved), "failed": [], "finished": utc_now()}


def _submit(ctx: RequestContext, params: dict[str, Any]) -> JobId:
    if 1 not in _locations:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "this computer does not know where that disk is yet",
                           {"root_id": 1})
    active = [j for j in runtime.jobs().list_jobs(ctx, job_type="move_into_standard_layout")["items"]
              if j["state"] in ("queued", "running", "paused", "cancelling")]
    if active:
        raise ServiceError(ErrorCode.CONFLICT, "a layout move is already running", {"job_id": active[0]["job_id"]})
    runtime.jobs().register("move_into_standard_layout", _move, resumable=True)
    return runtime.jobs().submit(ctx, "move_into_standard_layout", params)


def start_move_into_standard_layout(ctx: RequestContext) -> JobId:
    return _submit(ctx, {"undo_of": None})


def undo_move_into_standard_layout(ctx: RequestContext, job_id: JobId) -> JobId:
    job = get_job(ctx, job_id)
    run = _state["runs"].get(job_id)
    if job["type"] != "move_into_standard_layout" or job["state"] != "succeeded" or run is None:
        raise ServiceError(ErrorCode.CONFLICT, "only a finished layout move can be undone", {"job_id": job_id})
    if run["undone"]:
        raise ServiceError(ErrorCode.CONFLICT, "that layout move was already undone", {"job_id": job_id})
    return _submit(ctx, {"undo_of": job_id})


# -- finding the four folders again (CC-083): the sample's roots with no place here are missing; a search finds
# a folder of the root's name below the chosen folder, on the real disk, and nothing else ---------------------


def _lost() -> list[dict[str, Any]]:
    return [r for r in _ordered() if r["kind"] in SETUP_KINDS and r["status"] != "retired"
            and r["root_id"] not in _locations]


def list_missing_folders(ctx: RequestContext) -> list[MissingFolder]:
    with fakes.lock():
        return [{"root_id": r["root_id"], "kind": r["kind"], "name": r["name"], "last_path": None} for r in _lost()]


def _search(folder: Any) -> FolderSearch:
    if not isinstance(folder, str) or not _is_absolute(folder.strip()):
        raise invalid("folder", "choose a folder: its full path is needed")
    top = Path(os.path.normpath(folder.strip()))
    if not top.is_dir():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "that folder cannot be found on this computer", {"field": "folder"})
    below = [top, *[p for p in top.glob("*") if p.is_dir()], *[p for p in top.glob("*/*") if p.is_dir()]]
    items = []
    for r in _lost():
        hits = [p for p in below if p.name.casefold() == r["name"].casefold()]
        one = hits[0] if len(hits) == 1 else None
        items.append({"root_id": r["root_id"], "kind": r["kind"], "name": r["name"], "last_path": None,
                      "found_path": str(one) if one else None, "found_by": "name" if one else None,
                      "problem": "more than one folder could be it: point to the right one by itself"
                      if len(hits) > 1 else None})
    found = sum(1 for i in items if i["found_path"])
    return {"folder": str(top), "folders": items, "found": found, "still_missing": len(items) - found}  # type: ignore[return-value,typeddict-item]


def preview_find_folders(ctx: RequestContext, folder: str) -> FolderSearch:
    with fakes.lock():
        return _search(folder)


def set_found_folders(ctx: RequestContext, folder: str) -> FolderSearch:
    with fakes.lock():
        out = _search(folder)
        for i in out["folders"]:
            if i["found_path"]:
                _locations[i["root_id"]] = i["found_path"]
        return out
