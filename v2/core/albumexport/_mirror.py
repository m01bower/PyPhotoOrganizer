"""Sync deletions on: the export folder as it really is (Spec 3, Exporting albums; CC-025).

What: read a folder or Meural target's folder without following links (a folder target: the
whole export folder; a Meural card: only its layout folders meural1 to meural4), and tell apart
the album's own copies, its copies that are missing or damaged, other albums' copies, files the
OS makes, links, and the files the album did not make; remove one such file.
Why: with sync deletions on, Refresh keeps the folder exactly like the album, and its preview
must name every file it would remove before anything is removed.
Outcome: everything here only reads, except remove_extra, which deletes one regular file inside
the export folder (never a link, never through a link, never outside it) and the folders it
leaves empty. The archive is never touched: export roots cannot be in or around it (_settings).
"""
from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

from core.albumexport._plan import MEURAL_FOLDERS, Copy, Plan, Settings, Want, base_name
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import runtime, storage

SYSTEM_NAMES = frozenset({
    "thumbs.db", "ehthumbs.db", "ehthumbs_vista.db", "desktop.ini", "system volume information", "$recycle.bin",
    "recycler", "lost+found", "found.000", "autorun.inf"})
"""Files and folders the OS makes, compared ignoring case; any name starting with a dot is one too
(.DS_Store, .Trashes, .Spotlight-V100, .fseventsd, ._ companions)."""
_PART = re.compile(r"^\..+\.[0-9a-f]{8}\.part$")    # a copy cut short by a stop (_targets._copy): the album's own
_HIDDEN_OR_SYSTEM = 0x2 | 0x4                        # Windows FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM
BACKENDS = ("folder", "meural")


@dataclass
class Scan:
    extra: list[str] = field(default_factory=list)                  # files the album did not make, sorted
    left_alone: list[dict[str, str]] = field(default_factory=list)  # {"path", "why": system | link | other_album}
    missing: list[tuple[Want, Copy]] = field(default_factory=list)  # the album's copies gone or damaged


def tops(s: Settings) -> list[str]:
    """The folders below the export root that the album keeps exactly: all of it, or Meural's four."""
    return list(MEURAL_FOLDERS) if s.target_type == "meural" else [""]


def top_of(s: Settings, rel: str) -> str:
    return rel.split("/", 1)[0] if s.target_type == "meural" else ""


def root(s: Settings) -> Path:
    """The export folder on this computer; PRECONDITION_FAILED when it is not there (a card not plugged in)."""
    assert s.root_id is not None
    path = storage.root_location(runtime.db(), s.root_id)
    if not path.is_dir():
        raise ServiceError(ErrorCode.PRECONDITION_FAILED,
                           "the export folder cannot be found on this computer: is the card or stick plugged in?",
                           {"album_id": s.album_id})
    return path


def is_system(name: str, st: os.stat_result) -> bool:
    if _PART.match(name):
        return False
    return (name.startswith(".") or name.lower() in SYSTEM_NAMES
            or bool(getattr(st, "st_file_attributes", 0) & _HIDDEN_OR_SYSTEM))


def is_link(entry: os.DirEntry[str]) -> bool:
    return entry.is_symlink() or bool(getattr(entry, "is_junction", lambda: False)())


def inside(base: Path, rel: str) -> bool:
    """Whether rel is below base with no link anywhere on the way (so nothing is reached through a link)."""
    parts = rel.split("/")
    if not rel or any(p in ("", ".", "..") for p in parts):
        return False
    here = base
    for part in parts[:-1]:
        here = here / part
        try:
            if not stat.S_ISDIR(os.lstat(here).st_mode):
                return False
        except OSError:
            return False
    return True


def _others(s: Settings) -> set[str]:
    """Copies other albums made at the same export root, as lower-case paths below it."""
    rows = runtime.db().query(
        "SELECT relative_path FROM FileLocations WHERE storage_backend IN (?, ?) AND cloud_bucket = ? "
        "AND location_type NOT LIKE ?", (*BACKENDS, s.bucket, f"album_export:{s.album_id}:%"))
    return {r[0].lower() for r in rows}


class _Sizes:
    """Archive file sizes, each looked up once (a copy is the archive file's bytes)."""

    def __init__(self) -> None:
        self._known: dict[tuple[int, str], int | None] = {}

    def of(self, w: Want) -> int | None:
        key = (w.root_id, w.rel)
        if key not in self._known:
            try:
                self._known[key] = storage.resolve(runtime.db(), w.root_id, w.rel).stat().st_size
            except (OSError, ServiceError):
                self._known[key] = None
        return self._known[key]


def scan(s: Settings, p: Plan) -> Scan:
    """What a Refresh with sync deletions finds in the folder now."""
    base, sizes, out = root(s), _Sizes(), Scan()
    own = {c.rel.lower() for c in p.copies if c.backend in BACKENDS and c.bucket == s.bucket}
    others = _others(s)
    waiting: dict[str, Want] = {}                    # a new member's copy already there is recognised, not removed
    for w in p.add:
        stem, ext = base_name(w, s.copy_name_mode, s.copy_name_template)
        waiting.setdefault(f"{w.folder}/{stem}{ext}".lstrip("/").lower(), w)

    def visit(folder: Path, rel: str) -> None:
        try:
            with os.scandir(folder) as it:
                entries = sorted(it, key=lambda e: e.name.lower())
        except OSError:
            return
        for e in entries:
            r = f"{rel}/{e.name}" if rel else e.name
            if is_link(e):
                out.left_alone.append({"path": r, "why": "link"})
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if is_system(e.name, st):
                out.left_alone.append({"path": r, "why": "system"})
            elif stat.S_ISDIR(st.st_mode):
                visit(Path(e.path), r)
            elif r.lower() in own:
                continue
            elif r.lower() in others:
                out.left_alone.append({"path": r, "why": "other_album"})
            elif not stat.S_ISREG(st.st_mode):
                out.left_alone.append({"path": r, "why": "system"})
            elif (w := waiting.get(r.lower())) is None or sizes.of(w) != st.st_size:
                out.extra.append(r)

    for top in tops(s):
        place = base / top if top else base
        if top and place.is_symlink():
            out.left_alone.append({"path": top, "why": "link"})
        elif not top or place.is_dir():
            visit(place, top)

    for w, c in p.same:
        if c.backend != s.target_type or c.bucket != s.bucket:
            continue
        try:
            st = os.lstat(base.joinpath(*c.rel.split("/")))
        except FileNotFoundError:
            out.missing.append((w, c))
            continue
        except OSError:
            continue
        size = c.size if c.size is not None else sizes.of(w)       # an edited copy's own size (CC-029)
        if not stat.S_ISREG(st.st_mode) or (size is not None and st.st_size != size):
            out.missing.append((w, c))
    return out


def remove_extra(base: Path, rel: str, top: str) -> bool:
    """Delete one file the album did not make, and the folders below top it leaves empty.
    False when it is no longer a plain file inside the export folder (left as it is)."""
    if not inside(base, rel):
        return False
    path = base.joinpath(*rel.split("/"))
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return False
    except FileNotFoundError:
        return True
    path.unlink()
    stop = base / top if top else base
    folder = path.parent
    while folder != stop and stop in folder.parents:
        try:
            folder.rmdir()
        except OSError:
            break
        folder = folder.parent
    return True
