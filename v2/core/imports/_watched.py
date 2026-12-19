"""C1 watched folders: chosen one by one under Utilities › Watched folders, each with its own settings (CC-077).

What: add, change, list and remove watched folders (WatchedFolders, schema 10), the import a Watched folders
run makes from them (one session per folder with new files, each with its own album, Copy or Move, owner,
review and schedule choice), and the run's result in plain words for each folder.
Why: Import is one-time. A source is looked at again by itself only when the operator made it a watched
folder; sources imported before schema 10 are not watched.
Outcome: a watched folder is an import source (StorageRoots kind 'source' and SourceDirectories, so its
history is the import history) plus its WatchedFolders row. Its owner is the source's owner (archive files
photos with it). Removing a watched folder stops watching only: the source and its history stay.
Rules:
- Wait for approval is honoured: a folder set to wait gives its new photos status Queued (Waiting for
  approval), whatever the Features page's default; when Waiting for approval is switched off the folder is
  skipped and the run says why, never sent straight in.
- A folder-tree folder imports as CC-064's ticked make_album: one album with the folder's name, new subfolders
  become its folders with path tags. A name clash is refused when set (the screen asks first) and reported,
  not asked, in a run.
- Move is the import's Move: an original is deleted only after its archive copy was read back and matched,
  and only after the whole run of that folder; photos waiting for approval keep their originals.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import PurePosixPath
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, feature_off, invalid, not_found
from core.contracts.shapes import Failure
from core.db.connection import utc_now
from core.imports import _query, _scan, _sources
from core.shared import audit_route, features, runtime

ALBUM_MODES = ("none", "album", "folder_tree")
WHEN = ("schedule", "manual")
CHANGE_KEYS = frozenset({"name", "album_mode", "album_id", "originals", "owner_id", "review_first", "run_when",
                         "enabled"})
COLUMNS = ("album_mode", "album_id", "originals", "review_first", "run_when", "enabled")
REVIEW_OFF = ("{name} is set to wait for approval, but Waiting for approval is switched off (Settings › Features). "
              "Nothing was brought in from it: switch Waiting for approval on, or set {name} to go straight in.")


def _review_available() -> bool:
    return features.is_on(runtime.db(), "review_before_archive")


def _row(watch_id: Any) -> sqlite3.Row:
    row = runtime.db().query_one(
        "SELECT w.*, r.name, d.owner_id FROM WatchedFolders w JOIN StorageRoots r ON r.id = w.root_id "
        "JOIN SourceDirectories d ON d.root_id = w.root_id WHERE w.id = ?",
        (watch_id,)) if isinstance(watch_id, int) and not isinstance(watch_id, bool) else None
    if row is None:
        raise not_found("watched folder", watch_id)
    return row


def _album_name(album_id: int | None) -> str | None:
    if album_id is None:
        return None
    row = runtime.db().query_one("SELECT album_name FROM Albums WHERE id = ?", (album_id,))
    return str(row[0]) if row else None


def _tree_album(row: sqlite3.Row) -> dict[str, Any]:
    """The folder-tree album this folder fills: the one an earlier import of it made, the clash album the
    operator chose to add to, or a new one with the folder's name (with the clash, if another has it)."""
    found = _sources.album_for(row["root_id"], row["name"])
    if found["clash"] and row["album_id"] == found["clash"]["album_id"]:
        return {"name": found["clash"]["name"], "album_id": found["clash"]["album_id"], "clash": None}
    return found


def shape(row: sqlite3.Row, count: bool = True) -> dict[str, Any]:
    rid = row["root_id"]
    loc = _sources.location(rid)
    reachable = loc is not None and loc.is_dir()
    new = None
    if reachable and count:
        c = _sources.count_source(rid, _scan.WalkOptions.make(False, True, None))
        new = c["photos"] + c["videos"]
    mode = row["album_mode"]
    clash = None
    album_id, album_name = row["album_id"], None
    if mode == "folder_tree":
        tree = _tree_album(row)
        album_id, album_name, clash = tree["album_id"], tree["name"], tree["clash"]
    elif mode == "album":
        album_name = _album_name(album_id)
    return {"watch_id": row["id"], "root_id": rid, "name": row["name"], "folder": str(loc) if loc else None,
            "is_reachable": reachable, "new_photo_count": new, "album_mode": mode, "album_id": album_id,
            "album_name": album_name, "album_clash": clash, "originals": row["originals"],
            "owner_id": row["owner_id"], "review_first": bool(row["review_first"]), "run_when": row["run_when"],
            "enabled": bool(row["enabled"]), "last_run": row["last_run_timestamp"],
            "last_run_words": row["last_run_words"]}


def _last_job() -> dict[str, Any] | None:
    row = runtime.db().query_one("SELECT id FROM Jobs WHERE type = 'auto_import' ORDER BY id DESC LIMIT 1")
    if row is None:
        return None
    return dict(runtime.jobs().get_job(RequestContext.new("job"), row[0]))


def list_folders(ctx: RequestContext) -> dict[str, Any]:
    rows = runtime.db().query(
        "SELECT w.*, r.name, d.owner_id FROM WatchedFolders w JOIN StorageRoots r ON r.id = w.root_id "
        "JOIN SourceDirectories d ON d.root_id = w.root_id ORDER BY lower(r.name), w.id")
    job = _last_job()
    words = list((job.get("result") or {}).get("words") or []) if job else []
    return {"folders": [shape(r) for r in rows], "review_available": _review_available(),
            "last_job_id": job["job_id"] if job else None,
            "last_run": (job["started"] or job["created"]) if job else None, "last_run_words": words}


# -- changing ------------------------------------------------------------------------------------


def _check(changes: Any) -> dict[str, Any]:
    if changes is None:
        return {}
    if not isinstance(changes, dict):
        raise invalid("changes", "must be an object")
    extra = set(changes) - CHANGE_KEYS
    if extra:
        raise invalid("changes", f"unknown keys: {', '.join(sorted(extra))}")
    c = dict(changes)
    if "name" in c and (not isinstance(c["name"], str) or not c["name"].strip()):
        raise invalid("name", "a watched folder needs a name")
    if "album_mode" in c and c["album_mode"] not in ALBUM_MODES:
        raise invalid("album_mode", "must be none, album or folder_tree")
    if "album_id" in c and c["album_id"] is not None and (not isinstance(c["album_id"], int)
                                                          or isinstance(c["album_id"], bool)):
        raise invalid("album_id", "must be an album id")
    if "originals" in c and c["originals"] not in ("copy", "move"):
        raise invalid("originals", "must be copy or move")
    if "run_when" in c and c["run_when"] not in WHEN:
        raise invalid("run_when", "must be schedule or manual")
    for key in ("review_first", "enabled"):
        if key in c and not isinstance(c[key], bool):
            raise invalid(key, "must be true or false")
    if "owner_id" in c and (not isinstance(c["owner_id"], int) or isinstance(c["owner_id"], bool)):
        raise invalid("owner_id", "must be a person id")
    if c.get("review_first") and not _review_available():
        raise feature_off("review_before_archive")
    return c


def _apply(ctx: RequestContext, watch_id: int, c: dict[str, Any]) -> None:
    """Write the checked changes to a watched folder, each through the audit route."""
    row = _row(watch_id)
    new = {k: c.get(k, row[k]) for k in COLUMNS}
    if new["album_mode"] == "album":
        if new["album_id"] is None:
            raise invalid("album_id", "choose the album the new photos go to")
        if _album_name(new["album_id"]) is None:
            raise not_found("album", new["album_id"])
    elif new["album_mode"] == "none":
        new["album_id"] = None
    elif new["album_mode"] == "folder_tree":
        if "album_mode" in c and row["album_mode"] != "folder_tree" and "album_id" not in c:
            new["album_id"] = None
        name = str(c.get("name", row["name"])).strip()
        found = _sources.album_for(row["root_id"], name)
        clash = found["clash"]
        if clash and new["album_id"] != clash["album_id"]:
            raise ServiceError(ErrorCode.CONFLICT,
                               f"An album called {clash['name']} already exists. Add these photos to it, or choose "
                               f"another name for {name}",
                               {"root_id": row["root_id"], "album_id": clash["album_id"], "name": clash["name"]})
        if not clash:
            new["album_id"] = None
    if "owner_id" in c and c["owner_id"] != row["owner_id"]:
        _sources.set_owner(ctx, row["root_id"], c["owner_id"])
    rename = str(c["name"]).strip() if "name" in c and str(c["name"]).strip() != row["name"] else None

    def write(conn: sqlite3.Connection) -> None:
        for k in COLUMNS:
            old = row[k]
            value = int(new[k]) if k in ("review_first", "enabled") else new[k]
            if old != value:
                conn.execute(f"UPDATE WatchedFolders SET {k} = ? WHERE id = ?", (value, watch_id))
                audit_route.record_change(ctx, conn, "storage_root", row["root_id"], f"watched_{k}", old, value)
        if rename:
            conn.execute("UPDATE StorageRoots SET name = ? WHERE id = ?", (rename, row["root_id"]))
            audit_route.record_change(ctx, conn, "storage_root", row["root_id"], "name", row["name"], rename)
    runtime.db().write(write)


def add(ctx: RequestContext, folder: Any, changes: Any) -> dict[str, Any]:
    c = _check(changes)
    if not isinstance(folder, str) or not os.path.isabs(folder):
        raise invalid("folder", "must be a full path chosen in the folder picker")
    try:
        rid = _sources.add_source(ctx, folder, c.get("name"), "folder")["root_id"]
    except ServiceError as exc:
        if exc.code is not ErrorCode.CONFLICT or exc.details.get("root_id") is None or \
                exc.message != "this folder is already a source":
            raise
        rid = exc.details["root_id"]           # an Import source already: it becomes watched
    db = runtime.db()
    if db.query_one("SELECT 1 FROM WatchedFolders WHERE root_id = ?", (rid,)):
        raise ServiceError(ErrorCode.CONFLICT, "this folder is already watched", {"root_id": rid})
    review = c.get("review_first", _review_available())

    def write(conn: sqlite3.Connection) -> int:
        wid = int(conn.execute("INSERT INTO WatchedFolders (root_id, review_first, added_timestamp) VALUES (?,?,?)",
                               (rid, int(bool(review)), utc_now())).lastrowid)
        audit_route.record_change(ctx, conn, "storage_root", rid, "watched_folder", None, {"watch_id": wid})
        return wid
    wid = db.write(write)
    rest = {k: v for k, v in c.items() if k != "name"}
    try:
        _apply(ctx, wid, rest)
    except ServiceError:
        db.write(lambda conn: conn.execute("DELETE FROM WatchedFolders WHERE id = ?", (wid,)))
        raise
    return shape(_row(wid))


def change(ctx: RequestContext, watch_id: Any, changes: Any) -> dict[str, Any]:
    c = _check(changes)
    _row(watch_id)
    _apply(ctx, watch_id, c)
    return shape(_row(watch_id))


def remove(ctx: RequestContext, watch_id: Any) -> None:
    row = _row(watch_id)

    def write(conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM WatchedFolders WHERE id = ?", (row["id"],))
        audit_route.record_change(ctx, conn, "storage_root", row["root_id"], "watched_folder",
                                  {"watch_id": row["id"]}, None)
    runtime.db().write(write)


# -- a run ---------------------------------------------------------------------------------------


def _plural(n: int) -> str:
    return f"{n:,} new photo" if n == 1 else f"{n:,} new photos"


def run_params(scheduled: bool) -> tuple[list[dict[str, Any]], list[Failure], list[dict[str, Any]]]:
    """(the sources to import, failures, words) for a run: each watched folder that is on (and, for a
    scheduled run, set to run on the schedule), can be reached and has new files."""
    review_on = _review_available()
    opts = _scan.WalkOptions.make(False, True, None)
    chosen: list[dict[str, Any]] = []
    failed: list[Failure] = []
    words: list[dict[str, Any]] = []
    sql = ("SELECT w.*, r.name, d.owner_id FROM WatchedFolders w JOIN StorageRoots r ON r.id = w.root_id "
           "JOIN SourceDirectories d ON d.root_id = w.root_id WHERE w.enabled = 1")
    if scheduled:
        sql += " AND w.run_when = 'schedule'"
    for r in runtime.db().query(sql + " ORDER BY lower(r.name), w.id"):
        name = r["name"]

        def say(text: str, r: sqlite3.Row = r) -> None:
            words.append({"watch_id": r["id"], "words": text})
        if not _sources.is_reachable(r["root_id"]):
            failed.append(Failure(id=r["root_id"], code=str(ErrorCode.PRECONDITION_FAILED),
                                  reason=f"{name} is not connected to this machine"))
            say(f"'{name}' can't be reached now (is the disk connected?). It is looked at again next time.")
            continue
        if r["review_first"] and not review_on:
            failed.append(Failure(id=r["root_id"], code=str(ErrorCode.NOT_AVAILABLE),
                                  reason=REVIEW_OFF.format(name=name)))
            say(REVIEW_OFF.format(name=f"'{name}'"))
            continue
        counts = _sources.count_source(r["root_id"], opts)
        if not counts["photos"] + counts["videos"]:
            say(f"Nothing new in '{name}'.")
            continue
        choice: dict[str, Any] = {"root_id": r["root_id"], "review_first": bool(r["review_first"]),
                                  "make_album": r["album_mode"] == "folder_tree", "originals": r["originals"],
                                  "watch_id": r["id"], "album_mode": r["album_mode"]}
        if r["album_mode"] == "folder_tree":
            tree = _tree_album(r)
            if tree["clash"]:
                failed.append(Failure(id=r["root_id"], code=str(ErrorCode.CONFLICT),
                                      reason=f"An album called {tree['clash']['name']} already exists"))
                say(f"Nothing was brought in from '{name}': an album called {tree['clash']['name']} already "
                    "exists. Choose to add to it, or give the folder another name, under Watched folders.")
                continue
            if tree["album_id"] is not None:
                choice["add_to_album"] = tree["album_id"] if r["album_id"] == tree["album_id"] else None
        elif r["album_mode"] == "album":
            if _album_name(r["album_id"]) is None:
                failed.append(Failure(id=r["root_id"], code=str(ErrorCode.NOT_FOUND),
                                      reason=f"the album chosen for {name} is gone"))
                say(f"Nothing was brought in from '{name}': the album chosen for it is gone. Choose another under "
                    "Watched folders.")
                continue
            choice["album_id"] = r["album_id"]
        chosen.append(choice)
    return chosen, failed, words


def _new_folders(session_id: str) -> list[str]:
    """The folders below the watched folder that the session's new photos came from ('' for the top)."""
    out: list[str] = []
    for r in runtime.db().query(
            "SELECT DISTINCT source_relative_path FROM ImportStaging WHERE session_id = ? AND is_kept = 1 "
            "AND status IN ('Archived', 'Approved', 'Queued') ORDER BY source_relative_path", (session_id,)):
        folder = str(PurePosixPath((r[0] or "").replace("\\", "/")).parent)
        folder = "" if folder == "." else folder
        if folder not in out:
            out.append(folder)
    return out


def after_session(ctx: RequestContext, choice: dict[str, Any], session_id: str) -> dict[str, Any]:
    """Once a watched folder's session has finished: its photos into the album picked for it, and the
    run's words for it. Safe to call again (the same photos are added once)."""
    db = runtime.db()
    row = db.query_one("SELECT r.name FROM StorageRoots r WHERE r.id = ?", (choice["root_id"],))
    name = row[0] if row else "the folder"
    failed: list[Failure] = []
    if choice.get("album_mode") == "album" and choice.get("album_id") is not None:
        ids = [r[0] for r in db.query(
            "SELECT DISTINCT photo_id FROM ImportStaging WHERE session_id = ? AND is_kept = 1 AND photo_id IS NOT NULL "
            "AND status IN ('Archived', 'Approved', 'Queued')", (session_id,))]
        if ids:
            import core.albums.service as albums
            try:
                got = albums.add_to_album(ctx, choice["album_id"], ids)
                failed += [f for f in got["failed"] if f.get("code") != str(ErrorCode.CONFLICT)]
            except ServiceError as exc:
                failed.append(Failure(id=session_id, code=str(exc.code), reason=f"album: {exc.message}"))
    t = _query.totals(session_id)
    new, waiting = t["added"] + t["waiting"], t["waiting"]
    folders = _new_folders(session_id)
    tree = choice.get("album_mode") == "folder_tree"
    sub = folders[0] if len(folders) == 1 else ""
    if len(folders) > 1:
        source = f"{len(folders)} folders of '{name}'"
    elif tree and sub:
        source = f"'{sub}'"
    else:
        source = f"'{name}/{sub}'" if sub else f"'{name}'"
    if tree:
        album = _sources.album_for(choice["root_id"], name)["name"]
        where = " › ".join([album, *sub.split("/")]) if sub else album
    elif choice.get("album_mode") == "album":
        where = _album_name(choice.get("album_id")) or "the album chosen"
    else:
        where = "your library"
    if not new:
        text = f"Nothing new from {source}: every file there is already in your library."
    elif waiting == new:
        text = (f"{_plural(new)} from {source} are waiting for approval (Waiting for approval); once approved "
                f"they go to {where}.") if new > 1 else (
                f"1 new photo from {source} is waiting for approval (Waiting for approval); once approved it goes "
                f"to {where}.")
    elif waiting:
        text = (f"{_plural(new - waiting)} from {source} added to {where}; {waiting:,} more "
                "waiting for approval.")
    else:
        text = f"{_plural(new)} from {source} added to {where}."
    if t["failed"]:
        text += f" {t['failed']:,} could not be brought in: see Import history."
    return {"watch_id": choice.get("watch_id"), "words": text, "failed": failed}


def record_words(words: list[dict[str, Any]]) -> None:
    now = utc_now()

    def write(conn: sqlite3.Connection) -> None:
        for w in words:
            if w.get("watch_id") is not None:
                conn.execute("UPDATE WatchedFolders SET last_run_timestamp = ?, last_run_words = ? WHERE id = ?",
                             (now, w["words"], w["watch_id"]))
    runtime.db().write(write)
