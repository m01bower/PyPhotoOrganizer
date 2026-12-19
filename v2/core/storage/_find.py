"""Finding the four folders again after their base folder was renamed or moved (CC-083).

What: missing() lists the photo archive, videos, prior revisions and delete vault folders in use that this
computer cannot find (no place known here, or the place is not there). search(folder) looks below the one folder
the operator points to (it, and folders inside it down to MAX_DEPTH levels) for each of them, and says where each
is and how it was recognised; record(folder) searches again and stores the places found. A folder still missing
is asked for by itself, with the same search from the folder the operator points to for it.
Why: the operator renames or moves ~/PyPhotoOrganizer (holding PhotoVault, VideoVault, PhotoRevisions and
DeletedVault, each of which may also have been put somewhere else on its own). Pointing to the new base folder
once must find all four; a folder of the same name that is not this library's must never be taken for it.
Outcome: RootLocations for this computer, each change through the audit route, in one transaction.

Rules:
- A folder is recognised, strongest first, by the library's own mark in it (MARKER, written when Setup makes the
  folder: the root's ID, kind and creation time, which no other library has); else by the files this library
  recorded in it (a sample of the archive's or the vault's recorded files, each there with its recorded size;
  at least half must be); else, for a folder that holds no recorded file yet, by its own name (the name it had,
  or the root's name), and then only on the same disk as before.
- A mark of another root or another library rules a folder out. A folder found for two roots, or two folders
  equally good for one root, is not chosen: the operator points to that one by itself.
- Nothing is made, moved, renamed or written on disk: only the places are recorded. Hidden folders and links
  are not looked into; the search stops after MAX_FOLDERS folders.
"""
from __future__ import annotations

import json
import os
import sqlite3
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now
from core.shared import audit_route, runtime, storage
from core.storage import _roots, _setup

if TYPE_CHECKING:
    from core.storage.service import FolderFound, FolderSearch, MissingFolder

MARKER = storage.FOLDER_MARK
"""The library's mark in each folder Setup makes: {"app", "kind", "root_id", "created"}."""
MAX_DEPTH = 3
MAX_FOLDERS = 20_000
SAMPLE = 24
KINDS = _setup.KINDS


# -- the library's mark -------------------------------------------------------------------------


def mark(root_id: int, folder: Path) -> None:
    """Write the library's mark into a folder Setup made (best effort: a folder that cannot take it is still
    used; it is then recognised by its files or its name)."""
    row = runtime.db().query_one("SELECT id, kind, created_timestamp FROM StorageRoots WHERE id = ?", (root_id,))
    if row is None:
        return
    data = {"app": "PyPhotoOrganizer", "kind": row["kind"], "root_id": row["id"], "created": row["created_timestamp"]}
    part = folder / f"{MARKER}.part"
    try:
        part.write_text(json.dumps(data) + "\n", encoding="utf-8")
        os.replace(part, folder / MARKER)
    except OSError:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass


def mark_unmarked() -> list[int]:
    """At engine start: each of the four folders in use that is where this computer has it and has no mark yet
    (a folder set up before CC-083) gets its mark, once. A folder holding another mark is left as it is.
    Returns the roots marked."""
    done = []
    here = _roots._here()
    for r in _rows():
        path = here.get(r["id"])
        if not _there(path):
            continue
        folder = Path(path)            # type: ignore[arg-type]
        try:
            if (folder / MARKER).exists():
                continue
        except OSError:
            continue
        mark(r["id"], folder)
        if _read_mark(folder) is not None:
            done.append(r["id"])
    return done


def _read_mark(folder: Path) -> dict[str, Any] | None:
    try:
        data = json.loads((folder / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("app") == "PyPhotoOrganizer" else None


def _is_mine(m: dict[str, Any], r: Any) -> bool:
    return m.get("root_id") == r["id"] and m.get("kind") == r["kind"] and m.get("created") == r["created_timestamp"]


# -- what is missing ----------------------------------------------------------------------------


def _rows() -> list[Any]:
    return runtime.db().query(
        f"SELECT * FROM StorageRoots WHERE kind IN ({','.join('?' * len(KINDS))}) AND status != 'retired' "
        "ORDER BY CASE kind WHEN 'archive' THEN 0 WHEN 'video' THEN 1 WHEN 'prior_revision' THEN 2 ELSE 3 END, "
        "position IS NULL, position, id", KINDS)


def _there(path: str | None) -> bool:
    try:
        return bool(path) and Path(path).is_dir()   # type: ignore[arg-type]
    except OSError:
        return False


def _missing_rows() -> list[tuple[Any, str | None]]:
    here = _roots._here()
    return [(r, here.get(r["id"])) for r in _rows() if not _there(here.get(r["id"]))]


def missing() -> list[MissingFolder]:
    return [{"root_id": r["id"], "kind": r["kind"], "name": r["name"], "last_path": last}
            for r, last in _missing_rows()]


# -- looking below the chosen folder ------------------------------------------------------------


def _folders_below(top: Path) -> list[Path]:
    out: list[Path] = []
    todo: deque[tuple[Path, int]] = deque([(top, 0)])
    while todo and len(out) < MAX_FOLDERS:
        folder, depth = todo.popleft()
        out.append(folder)
        if depth >= MAX_DEPTH:
            continue
        try:
            with os.scandir(folder) as it:
                subs = sorted((Path(e.path) for e in it
                               if not e.name.startswith(".") and e.is_dir(follow_symlinks=False)), key=lambda p: p.name)
        except OSError:
            continue
        todo.extend((s, depth + 1) for s in subs)
    return out


def _sample(r: Any) -> list[tuple[str, int | None]]:
    """Up to SAMPLE recorded files of the root, spread over its records: (relative path, size)."""
    db = runtime.db()
    if r["kind"] == "delete_vault":
        sql = ("SELECT relative_vault_path, file_size FROM DeletedFiles WHERE vault_root_id = ? "
               "AND purged_timestamp IS NULL AND COALESCE(is_restored, 0) = 0 AND relative_vault_path IS NOT NULL")
    else:
        sql = ("SELECT u.relative_path, u.file_size FROM UniquePhotos u WHERE u.root_id = ? AND u.relative_path "
               "IS NOT NULL AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.file_hash = u.file_hash "
               "AND COALESCE(d.is_restored, 0) = 0)")
    total = db.query_one(f"SELECT COUNT(*) FROM ({sql})", (r["id"],))[0]
    if not total:
        return []
    step = max(1, total // SAMPLE)
    rows = db.query(f"SELECT * FROM ({sql}) ORDER BY 1 LIMIT ?", (r["id"], step * SAMPLE))
    return [(str(x[0]), x[1]) for x in rows[::step][:SAMPLE]]


def _holds(folder: Path, sample: list[tuple[str, int | None]]) -> bool:
    need = (len(sample) + 1) // 2
    hits = misses = 0
    for rel, size in sample:
        try:
            p = folder.joinpath(*[x for x in rel.replace("\\", "/").split("/") if x not in ("", ".", "..")])
            ok = p.is_file() and (size is None or size < 0 or p.stat().st_size == size)
        except OSError:
            ok = False
        hits, misses = hits + ok, misses + (not ok)
        if hits >= need:
            return True
        if misses > len(sample) - need:
            return False
    return False


RANK = {"marker": 3, "files": 2, "name": 1}


def _plan(top_text: Any) -> tuple[Path, list[tuple[Any, str | None, Path | None, str | None, str | None]]]:
    top, problem = _setup._path_problem(top_text)
    if top is None or (problem and not top.is_dir()):
        raise ServiceError(ErrorCode.INVALID_INPUT, f"folder: {problem or 'choose a folder'}", {"field": "folder"})
    if not top.is_dir():
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "that folder cannot be found on this computer",
                           {"field": "folder"})
    lost = _missing_rows()
    here = _roots._here()
    in_use = {_setup._key(Path(p)) for rid, p in here.items() if _there(p) and rid not in {r["id"] for r, _ in lost}}
    folders = [f for f in _folders_below(top) if _setup._key(f) not in in_use] if lost else []
    marks = {f: _read_mark(f) for f in folders}
    best: dict[int, tuple[int, list[Path], str]] = {}
    for r, last in lost:
        sample = _sample(r)
        names = {n.casefold() for n in (Path(last).name if last else None, r["name"]) if n}
        found: list[tuple[str, Path]] = []
        for f in folders:
            m = marks[f]
            if m is not None:
                if _is_mine(m, r):
                    found.append(("marker", f))
                continue                     # another root's or another library's folder
            if sample:
                if _holds(f, sample):
                    found.append(("files", f))
            elif f.name.casefold() in names:
                label, serial = _roots.volume_of(f)
                if _roots._same_volume(r, label, serial):
                    found.append(("name", f))
        if found:
            rank = max(RANK[h] for h, _ in found)
            how = next(h for h, _ in found if RANK[h] == rank)
            best[r["id"]] = (rank, [f for h, f in found if RANK[h] == rank], how)
    claimed: dict[str, list[int]] = {}
    for rid, (_, fs, _) in best.items():
        if len(fs) == 1:
            claimed.setdefault(_setup._key(fs[0]), []).append(rid)
    out = []
    for r, last in lost:
        b = best.get(r["id"])
        if b is None:
            out.append((r, last, None, None, None))
        elif len(b[1]) > 1:
            out.append((r, last, None, None, "more than one folder could be it: point to the right one by itself"))
        elif len(claimed[_setup._key(b[1][0])]) > 1:
            out.append((r, last, None, None, "the same folder looks like another of your folders too: point to "
                                             "the right one by itself"))
        else:
            out.append((r, last, b[1][0], b[2], None))
    return top, out


def _shape(top: Path, rows: list[Any]) -> FolderSearch:
    items: list[FolderFound] = [{"root_id": r["id"], "kind": r["kind"], "name": r["name"], "last_path": last,
                                 "found_path": str(f) if f else None, "found_by": how, "problem": problem}
                                for r, last, f, how, problem in rows]
    found = sum(1 for i in items if i["found_path"])
    return {"folder": str(top), "folders": items, "found": found, "still_missing": len(items) - found}


def search(folder: Any) -> FolderSearch:
    return _shape(*_plan(folder))


def record(ctx: RequestContext, folder: Any) -> FolderSearch:
    top, rows = _plan(folder)
    mid = storage.machine_id()
    chosen = [(r, f, how) for r, _, f, how, _ in rows if f is not None]
    volumes = {r["id"]: _roots.volume_of(f) for r, f, _ in chosen}

    def write(conn: sqlite3.Connection) -> None:
        for r, f, how in chosen:
            old = conn.execute("SELECT path FROM RootLocations WHERE root_id = ? AND machine_id = ?",
                               (r["id"], mid)).fetchone()
            conn.execute("INSERT INTO RootLocations (root_id, machine_id, path, verified_timestamp) VALUES (?,?,?,?) "
                         "ON CONFLICT (root_id, machine_id) DO UPDATE SET path = excluded.path, "
                         "verified_timestamp = excluded.verified_timestamp", (r["id"], mid, str(f), utc_now()))
            audit_route.record_change(ctx, conn, "storage_root", r["id"], "location",
                                      {"machine_id": mid, "path": old[0]} if old else None,
                                      {"machine_id": mid, "path": str(f), "found_by": how})
            label, serial = volumes[r["id"]]
            for col, value in (("volume_label", label), ("volume_serial", serial)):
                # a folder recognised by its mark or its files may sit on another disk now: the disk follows it
                if value and value != r[col] and (not r[col] or how != "name"):
                    conn.execute(f"UPDATE StorageRoots SET {col} = ? WHERE id = ?", (value, r["id"]))
                    audit_route.record_change(ctx, conn, "storage_root", r["id"], col, r[col], value)
    if chosen:
        runtime.db().write(write)
    return _shape(top, rows)
