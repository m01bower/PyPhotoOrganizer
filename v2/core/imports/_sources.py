"""C1 import sources and the checks before an import (D-09, D-30).

What: add, list and remove import sources; check an import request; and the
quick walk behind preview_import and each source's count of new photos.
Why: each source folder is a storage root (kind 'source'), made here because
the storage contract (L7) leaves source roots to C1; later imports and history
refer to it by root_id, and its place on disk never comes back out.
Outcome: a source is a StorageRoots row of kind 'source', this machine's
RootLocations row and a SourceDirectories row. Removing one retires the root
and keeps its imports and history. Its kind (card, folder, phone) is the one
recorded in the audit entry that created it, as the schema has no column for it.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, feature_off, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page
from core.db.connection import utc_now
from core.imports import _scan
from core.imports.service import ImportPreview, ImportRequest, ImportSource, SourcePreview
from core.shared import audit_route, damage, exiftool, features, runtime, storage
from core.shared.places import system_folder_reason

REQUEST_KEYS = frozenset({"sources", "originals", "skip_videos", "include_subfolders", "skip_folder_names",
                          "min_file_size", "speed"})
SOURCE_KINDS = ("card", "folder", "phone")
SEEN_STATUSES = ("Filtered", "NotKept", "Queued", "Approved", "Archived", "Rejected")
"""Files found here before with one of these statuses are not counted as new: they were brought in,
or the photo filter left them out (the same file is left out again)."""
BROUGHT_IN = ("NotKept", "Queued", "Approved", "Archived", "Rejected")
"""Statuses of a file the archive has (or had and the owner turned away): "already in the archive" (CC-103)."""


def seen_places(root_id: int) -> dict[str, str]:
    """Files found in this source before (an estimate for preview and new counts), each by its place in the source
    root, or by the path as read for rows from before that column (CC-002): "in" when an import brought it in;
    when none did (CC-103: not a new photo, and not one already in the archive either), "not_imported" when its last
    import could not import it (it failed, or it could not be opened as a picture) and "skipped" when the photo
    filter left it out (What to skip, the size rules): that one is checked again with the settings of each import."""
    return {place: kind for place, (kind, _) in _seen(root_id).items()}


def not_imported_before(root_id: int) -> dict[str, int | None]:
    """The files of seen_places that are "not_imported" (failed), with their size then (CC-103). A file the photo
    filter left out is not among them: every import checks it again with its own settings."""
    return {place: size for place, (kind, size) in _seen(root_id).items() if kind == "not_imported"}


def left_as_before(place: str, path: Path, before: dict[str, int | None]) -> bool:
    """The file was not imported last time and has not changed since (its size is the same): an import passes it
    by, as New import does not count it (CC-103). Try again and Import anyway in Import history still bring it in."""
    if place not in before:
        return False
    try:
        return before[place] is None or path.stat().st_size == before[place]
    except OSError:
        return False


def _seen(root_id: int) -> dict[str, tuple[str, int | None]]:
    rows = runtime.db().query(
        "SELECT s.source_relative_path, s.source_path, s.status, s.file_size, s.read_error FROM ImportStaging s "
        "JOIN ImportSession i ON i.session_id = s.session_id "
        "WHERE COALESCE(s.source_root_id, json_extract(i.source_directories, '$[0]')) = ? "
        "AND (s.status IN ('Filtered', 'NotKept', 'Queued', 'Approved', 'Archived', 'Rejected') "
        "OR (s.status = 'Staged' AND s.step = 'failed')) ORDER BY s.id", (root_id,))
    out: dict[str, tuple[str, int | None]] = {}
    for r in rows:
        place = r[0] or r[1]
        if r[2] in BROUGHT_IN:
            out[place] = ("in", r[3])
        elif out.get(place, ("",))[0] != "in":
            left_out = r[2] == "Filtered" and r[4] != damage.NOT_A_PICTURE     # not a picture: it failed
            out[place] = ("skipped" if left_out else "not_imported", r[3])
    return out


@dataclass(frozen=True)
class Choices:
    """A checked import request, every default filled in."""
    sources: list[dict[str, Any]]          # {"root_id", "review_first", "make_album"}
    originals: str
    skip_videos: bool
    include_subfolders: bool
    skip_folder_names: list[str] | None    # None: the setting
    min_file_size: int | None
    speed: str | None                      # None: the setting

    def as_params(self) -> dict[str, Any]:
        return dict(self.__dict__)


# -- sources ---------------------------------------------------------------------


def location(root_id: int) -> Path | None:
    try:
        return storage.root_location(runtime.db(), root_id)
    except ServiceError:
        return None


def is_reachable(root_id: int) -> bool:
    loc = location(root_id)
    return loc is not None and loc.is_dir()


def _kind(root_id: int) -> str:
    row = runtime.db().query_one(
        "SELECT new_value FROM ChangeLog WHERE target_type = 'storage_root' AND target_id = ? AND "
        "field = 'import_source' ORDER BY id LIMIT 1", (str(root_id),))
    kind = json.loads(row[0]).get("kind") if row and row[0] else None
    return kind if kind in SOURCE_KINDS else "folder"


def review_default() -> bool:
    return features.is_on(runtime.db(), "review_before_archive")


def last_problems(root_id: int) -> dict[str, Any] | None:
    """The newest ended import of this source with problems, as {session_id, count} (CC-103), or None when its
    newest ended import had none."""
    from core.imports import _query
    row = runtime.db().query_one(
        "SELECT session_id FROM ImportSession WHERE json_extract(source_directories, '$[0]') = ? "
        "AND status NOT IN ('running') ORDER BY start_timestamp DESC, rowid DESC LIMIT 1", (root_id,))
    if row is None:
        return None
    count = _query.problem_count(row[0])
    return {"session_id": row[0], "count": count} if count else None


def _source_shape(row: sqlite3.Row) -> ImportSource:
    rid = row["root_id"]
    reachable = is_reachable(rid)
    new = not_imported = skipped_before = None
    if reachable:
        counts = count_source(rid, _scan.WalkOptions.make(False, True, None))
        new, not_imported = counts["photos"] + counts["videos"], counts["not_imported"]
        skipped_before = counts["skipped_before"]
    return {"root_id": rid, "name": row["name"], "kind": _kind(rid), "is_reachable": reachable,  # type: ignore[typeddict-item]
            "last_imported": row["last_scanned"], "new_photo_count": new, "review_first": review_default(),
            "owner_id": row["owner_id"], "make_album": bool(row["enable_sub_albums"] == 1),
            "not_imported_count": not_imported, "skipped_last_time_count": skipped_before,
            "last_problems": last_problems(rid)}


def _source_row(root_id: int) -> sqlite3.Row | None:
    return runtime.db().query_one(
        "SELECT d.root_id, r.name, d.last_scanned, d.owner_id, d.enable_sub_albums FROM SourceDirectories d "
        "JOIN StorageRoots r ON r.id = d.root_id "
        "WHERE d.root_id = ?", (root_id,))


def list_sources(ctx: RequestContext, cursor: str | None, page_size: int | None) -> Page[ImportSource]:
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    sql = ("SELECT d.root_id, r.name, d.last_scanned, d.owner_id, d.enable_sub_albums FROM SourceDirectories d "
           "JOIN StorageRoots r ON r.id = d.root_id")
    args: list[Any] = []
    if pos:
        sql += " WHERE (casefold(r.name), d.root_id) > (?, ?)"
        args += [pos["name"], pos["id"]]
    sql += " ORDER BY casefold(r.name), d.root_id LIMIT ?"
    rows = runtime.db().query(sql, (*args, size + 1))
    items = [_source_shape(r) for r in rows[:size]]
    nxt = encode_cursor({"name": rows[size - 1]["name"].casefold(), "id": rows[size - 1]["root_id"]}) \
        if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt}


def _inside(a: Path, b: Path) -> bool:
    """a is b or lies under it."""
    return a == b or b in a.parents


def add_source(ctx: RequestContext, folder: str, name: str | None, kind: str) -> ImportSource:
    if not isinstance(folder, str) or not os.path.isabs(folder):
        raise invalid("folder", "must be a full path chosen in the folder picker")
    if (why := system_folder_reason(folder)) is not None:
        raise invalid("folder", why)
    if not os.path.isdir(folder):
        raise invalid("folder", "is not a folder on this machine")
    if kind not in SOURCE_KINDS:
        raise invalid("kind", "must be card, folder or phone")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise invalid("name", "a source needs a name")
    real = Path(os.path.realpath(folder))
    label = (name or real.name or str(real)).strip()
    machine = storage.machine_id()

    def write(conn: sqlite3.Connection) -> int:
        roots = conn.execute(
            "SELECT r.id, r.kind, l.path FROM StorageRoots r JOIN RootLocations l ON l.root_id = r.id "
            "WHERE l.machine_id = ? AND r.status != 'retired'", (machine,)).fetchall()
        for r in roots:
            other = Path(os.path.realpath(r["path"]))
            if r["kind"] == "source" and other == real:
                raise ServiceError(ErrorCode.CONFLICT, "this folder is already a source", {"root_id": r["id"]})
            if _inside(real, other):
                raise ServiceError(ErrorCode.CONFLICT, f"this folder is inside a storage root ({r['kind']})",
                                   {"root_id": r["id"]})
        now = utc_now()
        rid = int(conn.execute("INSERT INTO StorageRoots (kind, name, status, created_timestamp) "
                               "VALUES ('source', ?, 'active', ?)", (label, now)).lastrowid)
        conn.execute("INSERT INTO RootLocations (root_id, machine_id, path, verified_timestamp) VALUES (?,?,?,?)",
                     (rid, machine, str(real), now))
        order = conn.execute("SELECT COALESCE(MAX(order_index), 0) + 1 FROM SourceDirectories").fetchone()[0]
        conn.execute("INSERT INTO SourceDirectories (root_id, order_index, added_date) VALUES (?,?,?)",
                     (rid, order, now))
        audit_route.record_change(ctx, conn, "storage_root", rid, "import_source", None,
                                  {"kind": kind, "name": label})
        return rid

    rid = runtime.db().write(write)
    row = _source_row(rid)
    assert row is not None
    return _source_shape(row)


def remove_source(ctx: RequestContext, root_id: int) -> None:
    row = _source_row(root_id)
    if row is None:
        raise not_found("import source", root_id)
    running = runtime.db().query_one(
        "SELECT 1 FROM ImportSession WHERE status = 'running' AND json_extract(source_directories, '$[0]') = ?",
        (root_id,))
    if running:
        raise ServiceError(ErrorCode.CONFLICT, "an import from this source is running", {"root_id": root_id})

    def write(conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM SourceDirectories WHERE root_id = ?", (root_id,))
        conn.execute("UPDATE StorageRoots SET status = 'retired' WHERE id = ?", (root_id,))
        audit_route.record_change(ctx, conn, "storage_root", root_id, "import_source",
                                  {"kind": _kind(root_id), "name": row["name"]}, None)
    runtime.db().write(write)


def set_owner(ctx: RequestContext, root_id: Any, person_id: Any) -> ImportSource:
    """Whose photos a source holds (CC-004, D-39); archive files photos with it from now on."""
    if _source_row(root_id) is None:
        raise not_found("import source", root_id)

    def write(conn: sqlite3.Connection) -> None:
        if conn.execute("SELECT 1 FROM People WHERE person_id = ?", (person_id,)).fetchone() is None:
            raise not_found("person", person_id)
        old = conn.execute("SELECT owner_id FROM SourceDirectories WHERE root_id = ?", (root_id,)).fetchone()[0]
        if old != person_id:
            conn.execute("UPDATE SourceDirectories SET owner_id = ? WHERE root_id = ?", (person_id, root_id))
            audit_route.record_change(ctx, conn, "storage_root", root_id, "owner_id", old, person_id)
    runtime.db().write(write)
    row = _source_row(root_id)
    assert row is not None
    return _source_shape(row)


def remember_album_choices(ctx: RequestContext, sources: list[dict[str, Any]]) -> None:
    """Keep each source's "Make an album from its folders" choice for its next import (CC-064):
    SourceDirectories.enable_sub_albums 1 for on, 0 for off."""
    def write(conn: sqlite3.Connection) -> None:
        for c in sources:
            old = conn.execute("SELECT enable_sub_albums FROM SourceDirectories WHERE root_id = ?",
                               (c["root_id"],)).fetchone()
            if old is None or (old[0] == 1) == c["make_album"]:
                continue
            conn.execute("UPDATE SourceDirectories SET enable_sub_albums = ? WHERE root_id = ?",
                         (int(c["make_album"]), c["root_id"]))
            audit_route.record_change(ctx, conn, "storage_root", c["root_id"], "make_album", old[0] == 1,
                                      c["make_album"])
    runtime.db().write(write)


def _folders_in_rules(rules_json: str | None) -> list[str]:
    out: list[str] = []

    def walk(node: dict[str, Any]) -> None:
        if node.get("type") == "group":
            for item in node.get("items", []):
                walk(item.get("node", {}))
        elif node.get("kind") == "original_folder" and node.get("folder"):
            out.append(str(node["folder"]))
    try:
        walk(json.loads(rules_json or "{}").get("root", {}))
    except (TypeError, ValueError, AttributeError):
        pass
    return out


def album_for(root_id: int, name: str) -> dict[str, Any]:
    """The album a ticked make_album gives this source (CC-064): the one an earlier import of it made (an
    album whose rules name the source's folder), else a new one with the source's name; clash: another
    album that already has that name (D-23), for the operator to decide about before importing."""
    root = location(root_id)
    folder = str(root).replace("\\", "/").rstrip("/").lower() if root is not None else None
    db = runtime.db()
    if folder:
        for r in db.query("SELECT id, album_name, rules_json FROM Albums WHERE rules_json IS NOT NULL "
                          "AND rules_json LIKE '%original_folder%' ORDER BY is_folder_tree DESC, id"):
            if any(f.replace("\\", "/").rstrip("/").lower() == folder for f in _folders_in_rules(r["rules_json"])):
                return {"name": r["album_name"], "album_id": r["id"], "clash": None}
    same = db.query_one("SELECT id, album_name, membership FROM Albums WHERE casefold(album_name) = casefold(?)",
                        (name.strip(),))
    clash = {"album_id": same["id"], "name": same["album_name"],
             "kind": "filter" if same["membership"] == "filter" else "hand_picked"} if same else None
    return {"name": name, "album_id": None, "clash": clash}


def check_album_names(sources: list[dict[str, Any]]) -> None:
    """start_import's check (CC-064): a ticked make_album whose name another album has is refused before
    anything is read, unless the operator chose to add the photos to that album."""
    for c in sources:
        if not c.get("make_album"):
            continue
        row = _source_row(c["root_id"])
        assert row is not None
        clash = album_for(c["root_id"], row["name"])["clash"]
        if clash and c.get("add_to_album") != clash["album_id"]:
            raise ServiceError(ErrorCode.CONFLICT,
                               f"An album called {clash['name']} already exists. Add these photos to it, or choose "
                               f"another name for {row['name']}",
                               {"root_id": c["root_id"], "album_id": clash["album_id"], "name": clash["name"]})


# -- checking a request ------------------------------------------------------------


def _archive_has_room() -> bool:
    rows = runtime.db().query(
        "SELECT r.fill_limit_pct, l.path FROM StorageRoots r JOIN RootLocations l ON l.root_id = r.id "
        "WHERE r.kind = 'archive' AND r.status = 'active' AND l.machine_id = ?", (storage.machine_id(),))
    for r in rows:
        try:
            usage = shutil.disk_usage(r["path"])
        except OSError:
            continue
        if usage.total and usage.used * 100 / usage.total < (r["fill_limit_pct"] or 90):
            return True
    return False


def _no_archive() -> ServiceError:
    """Why no archive disk can take the import, in the operator's words (CC-059): no folders set up yet
    (details needs "setup"), or the archive folder is not there (needs "archive_folder", with its root)."""
    db = runtime.db()
    rows = db.query("SELECT r.id, r.name, l.path FROM StorageRoots r LEFT JOIN RootLocations l ON l.root_id = r.id "
                    "AND l.machine_id = ? WHERE r.kind = 'archive' AND r.status = 'active' "
                    "ORDER BY r.position IS NULL, r.position, r.id", (storage.machine_id(),))
    if not rows:
        return ServiceError(ErrorCode.PRECONDITION_FAILED, "there is no archive folder yet: set up your folders first",
                            {"needs": "setup"})
    for r in rows:
        if r["path"] and not Path(r["path"]).is_dir():
            return ServiceError(ErrorCode.PRECONDITION_FAILED,
                                f"The {r['name']} folder {r['path']} isn't there. Connect the disk or choose its place "
                                "in Settings, Archive and disks", {"needs": "archive_folder", "root_id": r["id"]})
    first = rows[0]
    if not first["path"]:
        return ServiceError(ErrorCode.PRECONDITION_FAILED, f"this computer does not know where the {first['name']} "
                            "folder is: choose its place in Settings, Archive and disks",
                            {"needs": "archive_folder", "root_id": first["id"]})
    return ServiceError(ErrorCode.PRECONDITION_FAILED, "no archive disk with room is connected to this machine")


def check_request(ctx: RequestContext, request: ImportRequest) -> Choices:
    """Validate a request (the errors of start_import, except CONFLICT)."""
    if not isinstance(request, dict):
        raise invalid("request", "must be an object")
    extra = set(request) - REQUEST_KEYS
    if extra:
        raise invalid("request", f"unknown keys: {', '.join(sorted(extra))}")
    sources = request.get("sources")
    if not isinstance(sources, list) or not sources:
        raise invalid("sources", "choose at least one source")
    originals = request.get("originals", "copy")
    if originals not in ("copy", "move"):
        raise invalid("originals", "must be copy or move")
    speed = request.get("speed")
    if speed is not None and speed not in ("background", "normal", "full"):
        raise invalid("speed", "must be background, normal or full")
    size = request.get("min_file_size")
    if size is not None and (not isinstance(size, int) or isinstance(size, bool) or size < 0):
        raise invalid("min_file_size", "must be a number of bytes, 0 or more")
    names = request.get("skip_folder_names")
    if names is not None and (not isinstance(names, list) or not all(isinstance(n, str) for n in names)):
        raise invalid("skip_folder_names", "must be a list of folder names")
    for key in ("skip_videos", "include_subfolders"):
        if key in request and not isinstance(request[key], bool):  # type: ignore[literal-required]
            raise invalid(key, "must be true or false")
    review_on = review_default()
    out: list[dict[str, Any]] = []
    for choice in sources:
        if not isinstance(choice, dict) or set(choice) - {"root_id", "review_first", "make_album", "add_to_album"}:
            raise invalid("sources", "each source is {root_id, review_first, make_album, add_to_album}")
        rid = choice.get("root_id")
        if any(c["root_id"] == rid for c in out):
            raise invalid("sources", f"source {rid} is given twice")
        row = _source_row(rid) if isinstance(rid, int) else None
        if row is None:
            raise not_found("import source", rid)
        review = choice.get("review_first", review_on)
        if review and not review_on:
            raise feature_off("review_before_archive")
        if not is_reachable(rid):
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, f"{row['name']} is not connected to this machine",
                               {"root_id": rid})
        make = choice.get("make_album", row["enable_sub_albums"] == 1)
        if not isinstance(make, bool):
            raise invalid("make_album", "must be true or false")
        add_to = choice.get("add_to_album")
        if add_to is not None and (not isinstance(add_to, int) or isinstance(add_to, bool)):
            raise invalid("add_to_album", "must be an album id")
        out.append({"root_id": rid, "review_first": bool(review), "make_album": make, "add_to_album": add_to})
    if not exiftool.available():
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "ExifTool is not installed")
    if not _archive_has_room():
        raise _no_archive()
    return Choices(out, originals, bool(request.get("skip_videos", False)),
                   bool(request.get("include_subfolders", True)), names, size, speed)


# -- preview ----------------------------------------------------------------------


def count_source(root_id: int, opts: _scan.WalkOptions) -> dict[str, Any]:
    """Counts from a quick walk: nothing is read with ExifTool or hashed."""
    root = location(root_id)
    assert root is not None
    seen = seen_places(root_id)
    before = not_imported_before(root_id)
    c = {"photos": 0, "videos": 0, "sidecars": 0, "unpaired": 0, "skipped": 0, "already": 0, "not_imported": 0,
         "skipped_before": 0,
         "bytes": 0}
    folders: set[Path] = set()
    photos: dict[tuple[Path, str], str] = {}
    clips: list[tuple[tuple[Path, str], str]] = []
    for f in _scan.walk(root, opts):
        if f.status == "Unpaired" and not f.folder:
            c["unpaired"] += 1
        elif f.folder:
            continue                           # a folder passed over, or one that cannot be opened: not a file
        elif f.status == "Skipped":
            c["skipped"] += 1
        elif f.problem is not None:
            continue                           # it cannot be read: the import names it, and brings nothing in
        else:
            rel = f.path.relative_to(root).as_posix()
            was = seen.get(rel) or seen.get(str(f.path))
            if was == "not_imported" and not (left_as_before(rel, f.path, before) or
                                              left_as_before(str(f.path), f.path, before)):
                was = None                       # changed since: looked at as a new file
            old = was is not None
            kind = ("already" if was == "in" else "not_imported" if was == "not_imported" else
                    "skipped_before" if was == "skipped" else "photos" if f.media_kind == "photo" else "videos")
            c[kind] += 1
            place = (f.path.parent, f.path.stem.lower())
            if f.media_kind == "photo":
                photos[place] = kind
            elif f.path.suffix.lower() == ".mov":
                clips.append((place, kind))
            if not old:
                c["bytes"] += _size(f.path)
                if f.path.parent != root:
                    folders.add(f.path.parent)
        c["sidecars"] += len(f.sidecars)
    for place, kind in clips:                  # a Live Photo is one photo: its clip has the photo's own name
        if place in photos and c[kind] > 0:
            c[kind] -= 1
    # Every folder below the source that holds new photos, and the folders between: each is an album.
    tree = {p for f in folders for p in [f, *f.parents] if p != root and _inside(p, root)}
    c["tree"], c["folders"] = bool(tree), len(tree)
    return c


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def preview(ctx: RequestContext, request: ImportRequest) -> ImportPreview:
    choices = check_request(ctx, request)
    opts = _scan.WalkOptions.make(choices.skip_videos, choices.include_subfolders, choices.skip_folder_names)
    per: list[SourcePreview] = []
    for choice in choices.sources:
        rid = choice["root_id"]
        c = count_source(rid, opts)
        to_import = c["photos"] + c["videos"]
        row = _source_row(rid)
        assert row is not None
        album = album_for(rid, row["name"])
        per.append({"root_id": rid, "name": row["name"], "photos": c["photos"], "videos": c["videos"],
                    "sidecars": c["sidecars"], "unpaired_sidecars": c["unpaired"], "skipped": c["skipped"],
                    "already_imported": c["already"], "not_imported_before": c["not_imported"],
                    "skipped_before": c["skipped_before"],
                    "straight_to_archive": 0 if choice["review_first"] else to_import,
                    "waiting_for_approval": to_import if choice["review_first"] else 0,
                    "new_album": album["name"] if c["tree"] and choice["make_album"] else None,
                    "album_folders": c["folders"], "make_album": choice["make_album"], "album_name": album["name"],
                    "album_clash": album["clash"],
                    "bytes": c["bytes"]})
    return {"sources": per, "straight_to_archive": sum(s["straight_to_archive"] for s in per),
            "waiting_for_approval": sum(s["waiting_for_approval"] for s in per),
            "already_imported": sum(s["already_imported"] for s in per),
            "not_imported_before": sum(s["not_imported_before"] for s in per),
            "skipped_before": sum(s["skipped_before"] for s in per),
            "skipped": sum(s["skipped"] for s in per),
            "to_import": sum(s["photos"] + s["videos"] for s in per),
            "bytes": sum(s["bytes"] for s in per)}
