"""C1 step 1: walk a source and pair each sidecar with its photo (Spec 3, Step 1).

What: one walk of a source folder sorts every file into media (photo or
video), sidecar or skipped, and pairs each sidecar with its photo, in order:
same base name; full name plus ending; Google Takeout's shortened names by
prefix; .picasa.ini to every photo in its folder; Capture One's settings
subfolder to the photos above it. Apple's edited copy IMG_E1234.* beside IMG_1234.* is
not a photo of its own: it pairs with the original as an 'iphone_render' sidecar, used only
to work out the iPhone's edits (CC-058). Then the scan writes one ImportStaging row per
file found, and one Sidecars row per pairing, absorbed (core.shared.sidecars.absorb): the
whole sidecar up to the inline limit, else only its metadata parts, with its place in the
source root (never copied into the archive).
Why: sidecars must be matched in place, before anything moves, and every file
found must be listed in Import history whatever became of it.
Outcome: walk() is pure (a plan, no database); write_plan() stores it and is
safe to run again after an interruption (files already recorded are skipped).
"""
from __future__ import annotations

import errno
import fnmatch
import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from core.db.connection import BATCH_SIZE, utc_now
from core.imports import _read, _settings
from core.shared import damage, runtime, sidecars, storage

PICASA_NAMES = ("picasa.ini", ".picasa.ini")
FOLDER_MARK = "/"
"""A row of ImportStaging whose file name ends with it is a folder that was not looked into, not a file."""
CAPTURE_ONE_FOLDER = "captureone"
TAKEOUT_SUFFIX = ".supplemental-metadata"
IPHONE_RENDER = re.compile(r"^([A-Za-z]+)_E(\d+)$")
"""Apple's edited copy: IMG_E1234.JPG is IMG_1234's edit, as the iPhone saves it beside the original."""
IPHONE_ORIGINAL_AAE = re.compile(r"^([A-Za-z]+)_O(\d+)$")
"""IMG_O1234.AAE: the edit record Apple names after the original when it also exports the edited copy."""
KINDS = {".xmp": "xmp", ".aae": "aae", ".dop": "dop", ".cos": "cos", ".on1": "on1", ".pp3": "pp3",
         ".json": "takeout_json", ".picasa.ini": "picasa_ini", ".myb": "myb"}


class Stopped(Exception):
    """The walk was asked to stop (Stop or Pause) before it ended."""


@dataclass
class Pairing:
    path: Path
    kind: str
    strength: str          # locked, probable, weak


@dataclass
class Found:
    """One file found by the walk."""
    path: Path
    status: str            # Staged (media), Skipped or Unpaired
    media_kind: str | None
    sidecars: list[Pairing] = field(default_factory=list)
    sidecar_kind: str | None = None   # Unpaired only
    problem: str | None = None        # it was found and cannot be read (CC-089)
    folder: bool = False              # a folder that was not looked into, not a file


@dataclass(frozen=True)
class WalkOptions:
    media_endings: frozenset[str]
    sidecar_endings: tuple[str, ...]
    skip_videos: bool
    include_subfolders: bool
    skip_folder_names: frozenset[str]

    @staticmethod
    def make(skip_videos: bool, include_subfolders: bool, skip_folder_names: list[str] | None) -> "WalkOptions":
        s = _settings.load()
        names = s.skipped_folder_names if skip_folder_names is None else skip_folder_names
        return WalkOptions(frozenset(e.lower() for e in s.file_endings),
                           tuple(sorted((e.lower() for e in s.sidecar_extensions), key=len, reverse=True)),
                           skip_videos, include_subfolders, frozenset(n.lower() for n in names))


def skipped_folder(name: str, patterns: frozenset[str]) -> bool:
    """The folder's name is one to skip: exactly, ignoring case, or by a pattern (* any letters, ? one)."""
    low = name.lower()
    return low in patterns or any(fnmatch.fnmatchcase(low, p) for p in patterns if "*" in p or "?" in p)


def sidecar_ending(name: str, endings: tuple[str, ...]) -> str | None:
    """The sidecar ending a file name has, or None. Picasa's older Picasa.ini counts as .picasa.ini."""
    low = name.lower()
    if low in PICASA_NAMES:
        return ".picasa.ini" if ".picasa.ini" in endings else None
    return next((e for e in endings if low.endswith(e) and len(low) > len(e)), None)


def kind_of(ending: str) -> str:
    return KINDS.get(ending, "other")


def _classify(name: str, opts: WalkOptions) -> tuple[str, str | None] | None:
    """('sidecar', ending), ('media', photo/video), ('skipped', kind) or None for a hidden file to ignore."""
    if storage.is_app_file(name):
        return None                       # the app's own: a folder's mark, ExifTool's temporary file
    ending = sidecar_ending(name, opts.sidecar_endings)
    if ending:
        return "sidecar", ending
    if name.startswith("."):
        # hidden files count only when they are sidecars; a hidden photo is left out, and said so
        media = os.path.splitext(name)[1].lower() in opts.media_endings and not name.startswith("._")
        return ("skipped", None) if media else None
    suffix = os.path.splitext(name)[1].lower()
    if suffix in opts.media_endings:
        kind = "video" if suffix in _settings.VIDEO_ENDINGS else "photo"
        return ("skipped", "video") if kind == "video" and opts.skip_videos else ("media", kind)
    return "skipped", None


def _pair_by_name(stem: str, media: list[Path]) -> list[Pairing] | None:
    """Rules 1 and 2: same base name (locked, or weak when several photos share it); full name plus ending."""
    low = stem.lower()
    full = [m for m in media if m.name.lower() == low]
    if full:
        return [Pairing(full[0], "", "locked")]
    same = [m for m in media if m.stem.lower() == low]
    if same:
        return [Pairing(m, "", "locked" if len(same) == 1 else "weak") for m in same]
    return None


def _pair_takeout(stem: str, media: list[Path]) -> list[Pairing] | None:
    """Rule 3: Google Takeout names, cut short or with the newer supplemental suffix."""
    low = stem.lower()
    cut = low.rfind(".")
    if cut > 0 and TAKEOUT_SUFFIX.startswith(low[cut:]) and len(low) - cut > 1:
        core = low[:cut]
        match = _pair_by_name(core, media)
        if match:
            return match
        low = core
    # an edited copy "IMG_1(1).JPG" has "IMG_1.JPG(1).json"
    if low.endswith(")") and "(" in low:
        base, num = low[:low.rindex("(")], low[low.rindex("("):]
        stem_part, dot, ext = base.rpartition(".")
        if dot:
            named = [m for m in media if m.name.lower() == f"{stem_part}{num}.{ext}"]
            if named:
                return [Pairing(named[0], "", "probable")]
    starts = [m for m in media if m.name.lower().startswith(low)] if low else []
    if starts:
        return [Pairing(m, "", "probable" if len(starts) == 1 else "weak") for m in starts]
    return None


def _picasa_sections(path: Path) -> set[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    return {line.strip()[1:-1].lower() for line in text.splitlines() if line.strip().startswith("[")
            and line.strip().endswith("]")}


def pair(sidecar: Path, ending: str, folder_media: dict[Path, list[Path]]) -> list[Pairing]:
    """Every photo the sidecar belongs to, with link strength; empty when it is unpaired."""
    kind = kind_of(ending)
    folder = sidecar.parent
    media = folder_media.get(folder, [])
    if kind == "picasa_ini":
        sections = _picasa_sections(sidecar)
        return [Pairing(m, kind, "locked" if m.name.lower() in sections else "probable") for m in media]
    stem = sidecar.name[:-len(ending)]
    found = _pair_by_name(stem, media)
    original = IPHONE_ORIGINAL_AAE.match(stem) if kind == "aae" else None
    if found is None and original:                   # IMG_O1234.AAE: the iPhone's record for IMG_1234
        found = _pair_by_name(f"{original.group(1)}_{original.group(2)}", media)
    if found is None and kind == "takeout_json":
        found = _pair_takeout(stem, media)
    if found is None:
        above = next((p.parent for p in (folder, *folder.parents) if p.name.lower() == CAPTURE_ONE_FOLDER), None)
        if above is not None:
            found = _pair_by_name(stem, folder_media.get(above, []))
    return [Pairing(p.path, kind, p.strength) for p in (found or [])]


def iphone_renders(media: list[Path], media_kind: dict[Path, str | None]) -> dict[Path, Path]:
    """Apple's edited copies in one folder: IMG_E1234.* -> its original IMG_1234.* (a photo, not the
    Live Photo's video). A copy whose original is not in the folder stays a photo of its own."""
    photos = {m.stem.lower(): m for m in media if media_kind.get(m) == "photo"}
    out: dict[Path, Path] = {}
    for m in media:
        hit = IPHONE_RENDER.match(m.stem)
        if hit and media_kind.get(m) == "photo":
            original = photos.get(f"{hit.group(1)}_{hit.group(2)}".lower())
            if original is not None and original != m:
                out[m] = original
    return out


SHUT = "This folder could not be opened, so nothing in it was imported. {why}"
SHUT_NO_PERMISSION = ("This computer has no permission to open this folder, so nothing in it was imported.")


def _not_there(path: Path) -> str | None:
    """Why a photo, video or notes file in the folder's list cannot be opened, or None. Anything there
    that is not a file (a folder named like a photo) is no problem; it is passed over."""
    try:
        path.stat()
        return None
    except OSError as exc:
        if path.is_symlink() and exc.errno in (errno.ENOENT, errno.ELOOP):
            return "This is a link to a file that is not there, so there was nothing to import."
        return damage.why(exc)


def _holds_files(folder: Path, opts: WalkOptions, stop: Callable[[], bool] | None) -> bool:
    """A folder that is passed over on purpose holds files a person would miss, so leaving it out must be said: any
    file that is not hidden (CC-091), and in a hidden folder the photos and videos."""
    hidden = folder.name.startswith(".")
    for _, _, files in os.walk(folder):
        if stop is not None and stop():
            raise Stopped()
        if any((not hidden and not n.startswith(".") and not storage.is_app_file(n))
               or (os.path.splitext(n)[1].lower() in opts.media_endings and not n.startswith("._")) for n in files):
            return True
    return False


def walk(root: Path, opts: WalkOptions, stop: Callable[[], bool] | None = None) -> Iterator[Found]:
    """Every file under root (folder by folder, names in order), sidecars paired. Held until the walk
    ends, because a Capture One settings subfolder pairs with photos of a folder above it.
    stop: asked in every folder and for every file (it should be cheap); True raises Stopped."""
    folder_media: dict[Path, list[Path]] = {}
    found: dict[Path, Found] = {}

    def shut(error: OSError) -> None:
        """A folder that cannot be opened is named: whatever it holds was not imported."""
        path = Path(error.filename or root)
        found[path] = Found(path, "Skipped", None, folder=True, problem=SHUT.format(why=damage.why(error))
                            if error.errno not in (errno.EACCES, errno.EPERM) else SHUT_NO_PERMISSION)
    for folder, dirs, files in os.walk(root, onerror=shut):
        if stop is not None and stop():
            raise Stopped()
        here = Path(folder)
        walked = sorted(d for d in dirs if opts.include_subfolders and not d.startswith(".")
                        and not skipped_folder(d, opts.skip_folder_names))
        for d in sorted(set(dirs) - set(walked)):
            if _holds_files(here / d, opts, stop):
                found[here / d] = Found(here / d, "Skipped", None, folder=True)
        dirs[:] = walked
        sidecars: list[tuple[Path, str]] = []
        media: list[Path] = []
        for name in sorted(files):
            if stop is not None and stop():
                raise Stopped()
            path = here / name
            what = _classify(name, opts)
            if what is None:
                continue
            problem = _not_there(path) if what[0] in ("media", "sidecar") else None
            if problem is not None:
                found[path] = Found(path, "Staged" if what[0] == "media" else "Unpaired",
                                    what[1] if what[0] == "media" else None, problem=problem)
                continue
            if not os.path.isfile(path):
                continue
            if what[0] == "sidecar":
                sidecars.append((path, what[1]))  # type: ignore[arg-type]
            elif what[0] == "media":
                found[path] = Found(path, "Staged", what[1])
                media.append(path)
            else:
                found[path] = Found(path, "Skipped", what[1])
        renders = iphone_renders(media, {m: found[m].media_kind for m in media})
        for render, original in renders.items():
            del found[render]
            found[original].sidecars.append(Pairing(render, "iphone_render", "locked"))
        media = [m for m in media if m not in renders]
        folder_media[here] = media
        for path, ending in sidecars:
            pairings = pair(path, ending, folder_media)
            for p in pairings:
                found[p.path].sidecars.append(Pairing(path, p.kind, p.strength))
            if not pairings:
                found[path] = Found(path, "Unpaired", None, sidecar_kind=kind_of(ending))
    return iter(found.values())


# -- writing the plan ---------------------------------------------------------


def _file_time(ts: float) -> str:
    """A file time as recorded: UTC, so it means the same moment on every computer. Where it becomes a day, it is
    read on this computer's clock (core.dates._evidence.on_this_computer)."""
    return datetime.fromtimestamp(ts, timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def os_times(st: os.stat_result) -> tuple[str, str]:
    created = getattr(st, "st_birthtime", None) or (st.st_ctime if os.name == "nt" else min(st.st_ctime, st.st_mtime))
    return _file_time(created), _file_time(st.st_mtime)


def has_source_columns(conn: sqlite3.Connection) -> bool:
    """ImportStaging.source_root_id and source_relative_path (architect's ruling for C1/C2/C5); until the
    schema has them, files are found by source_path alone."""
    return "source_relative_path" in {r[1] for r in conn.execute("PRAGMA table_info(ImportStaging)")}


def _insert_staging(conn: sqlite3.Connection, session_id: str, f: Found, now: str,
                    place: tuple[int, str] | None) -> int:
    created = modified = size = None
    problem = f.problem
    try:
        st = f.path.stat()
        size = None if f.folder else st.st_size
        created, modified = os_times(st)
    except OSError as exc:                 # gone between the walk and now, or it cannot be reached
        problem = problem or damage.why(exc)
    cols = {"session_id": session_id, "source_path": str(f.path),
            "original_filename": f.path.name + (FOLDER_MARK if f.folder else ""),
            "media_kind": f.media_kind, "file_size": size, "os_created": created, "os_modified": modified,
            "status": f.status, "status_timestamp": now}
    if problem is not None:
        cols.update(problem=problem, step="failed")
    if place is not None:
        cols.update(source_root_id=place[0], source_relative_path=place[1])
    return int(conn.execute(f"INSERT INTO ImportStaging ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                            tuple(cols.values())).lastrowid)


def _insert_sidecar(conn: sqlite3.Connection, session_id: str, staging_id: int, path: Path, kind: str,
                    strength: str, now: str, place: tuple[int, str],
                    cache: dict[Path, sidecars.Absorbed]) -> None:
    """One Sidecars row, absorbed (CC-058): a sidecar up to sidecars.INLINE_LIMIT whole; a larger one keeps
    only its metadata parts (a large file is never read whole into memory), what was not kept, and its
    place in the source root, where the iPhone edits step may read its parts again during the import."""
    if path not in cache:
        try:
            cache[path] = sidecars.absorb(path, kind)
        except OSError as exc:            # the photo is imported; what its notes file holds is missing, and said so
            column = "read_error" if strength != "none" else "problem"
            conn.execute(f"UPDATE ImportStaging SET {column} = ? WHERE id = ?",
                         (_read.NOTES_UNREAD.format(name=path.name) if strength != "none" else damage.why(exc), staging_id))
            return
    a = cache[path]
    conn.execute(
        "INSERT INTO Sidecars (session_id, staging_id, source_path, kind, link_strength, content, sha256, size, "
        "read_timestamp, root_id, relative_path, dropped) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (session_id, staging_id, str(path), kind, strength, a.content, a.sha256, a.size, now,
         *((None, None) if a.dropped is None else place), a.dropped))


def write_plan(session_id: str, root_id: int, root: Path, files: Iterator[Found]) -> int:
    """Record every file found (ImportStaging, with its place in the source root) and every pairing
    (Sidecars) in batches. Files the session already has (a resumed scan) are skipped, and so is a file the last
    import of this source left out or could not import, unchanged since (CC-103). Returns how many rows were
    added."""
    db = runtime.db()
    seen = {r[0] for r in db.query("SELECT source_path FROM ImportStaging WHERE session_id = ?", (session_id,))}

    def write(conn: sqlite3.Connection, batch: list[Found]) -> None:
        now = utc_now()
        with_place = has_source_columns(conn)
        cache: dict[Path, sidecars.Absorbed] = {}     # one batch only (a .picasa.ini pairs many)

        def where(path: Path) -> tuple[int, str]:
            return root_id, "" if path == root else storage.check_relative_path(path.relative_to(root).as_posix())
        for f in batch:
            place = where(f.path) if with_place else None
            staging_id = _insert_staging(conn, session_id, f, now, place)
            if f.problem is not None:
                continue
            if f.status == "Unpaired":
                _insert_sidecar(conn, session_id, staging_id, f.path, f.sidecar_kind or "other", "none", now,
                                where(f.path), cache)
            for s in f.sidecars:
                _insert_sidecar(conn, session_id, staging_id, s.path, s.kind, s.strength, now, where(s.path), cache)

    from core.imports._sources import left_as_before, not_imported_before
    before = not_imported_before(root_id)     # not imported last time and unchanged: passed by (CC-103)

    def passed_by(f: Found) -> bool:
        if f.folder or not before:
            return False
        rel = "" if f.path == root else f.path.relative_to(root).as_posix()
        return left_as_before(rel, f.path, before) or left_as_before(str(f.path), f.path, before)
    return db.write_batches((f for f in files if str(f.path) not in seen and not passed_by(f)), write, size=BATCH_SIZE)
