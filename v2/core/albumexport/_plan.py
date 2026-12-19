"""What an album should hold at its target, what it holds, and the difference
(Spec 3, Exporting albums, Copy names).

What: an album's export settings as this module sees them, the copies it
should have (one per photo per folder, in album order), the copies it made
(its own FileLocations rows), copy names, and the plan Refresh and Rebuild
follow.
Why: counts, previews, Refresh and Rebuild must agree, so they all use these
functions.
Outcome: pure reads; nothing here writes.

Where the copies are recorded: one FileLocations row per copy the album made
(L1 owns FileLocations). location_type is "album_export:<album>:<target>:<bucket>:<folder>"
(a unique key), storage_backend the target type, cloud_bucket the target's
identity (the export root ID, or the Google album title), relative_path the
copy below the root (or "<Google album ID>/<media item ID>"), verified_at
when it was copied, file_hash the revision copied. What the copy was drawn
with (CC-029: the photo's edit state, "" for the file's own bytes) and its
size are kept in the audit entry that recorded it (fields export_copy and
export_copy_put_back), as the schema has no column for them; a copy is out of
date when its member's revision or edit state changed. AlbumPhotos belongs to
C9, which deletes a member's row when it leaves a hand-picked album, so a
copy record kept there would be lost exactly when sync deletions needs it.

Layout of the copies at the target (folder is relative to the target):
- folder, one folder: every photo of the album and its sub-albums, once, at the top.
- folder, keep the tree: the album's own photos at the top, each sub-album in
  a subfolder named after it, all the way down.
- Meural card: one folder puts everything into meural1; keep the tree puts the
  album's own photos into meural1 and its first three sub-albums (each with
  everything below it) into meural2 to meural4; any further sub-albums join meural4.
- Google Photos albums cannot nest: always one flat album.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

import core.albums.service as albums
import core.images.service as images
from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError, invalid
from core.shared import runtime
from core.shared.storage import safe_name

PLACEHOLDERS = ("year", "month", "day", "hour", "minute", "second", "original_name", "original_name_no_ext",
                "ext", "counter", "order")
NUMBERED = {"counter", "order"}
_FIELD = re.compile(r"\{([^{}:]*)(?::([^{}]*))?\}")
_NUMBER_FORMAT = re.compile(r"^0?\d{0,2}d$")
MEURAL_FOLDERS = ("meural1", "meural2", "meural3", "meural4")
PAGE = 1000


@dataclass
class Settings:
    album_id: int
    name: str
    enabled: bool
    target_type: str | None
    root_id: int | None
    target_ref: str | None
    shape: str
    copy_name_mode: str
    copy_name_template: str | None
    sync_deletions: bool
    last_refresh_column: str | None
    upright: bool = False                   # CC-080: Turn photos upright for old photo frames

    @property
    def bucket(self) -> str | None:
        """The target's identity: the export root (folder, Meural) or the Google album title."""
        if self.target_type == "google_photos":
            return self.target_ref
        return None if self.root_id is None else str(self.root_id)


@dataclass(frozen=True)
class Want:
    folder: str
    photo_id: int
    file_hash: str
    root_id: int
    rel: str
    order: int
    original_name: str
    taken: str | None
    edit_state: str = ""                    # "" when the copy is the archive file's bytes (CC-029)


@dataclass(frozen=True)
class Copy:
    id: int
    photo_id: int
    file_hash: str
    backend: str
    bucket: str
    rel: str
    edit_state: str = ""                    # what the copy was drawn with (CC-029)
    size: int | None = None                 # its size when written, if recorded

    @property
    def folder(self) -> str:
        return "" if self.backend == "google_photos" else os.path.dirname(self.rel).replace("\\", "/")

    @property
    def name(self) -> str:
        return self.rel.rsplit("/", 1)[-1]


@dataclass
class Plan:
    add: list[Want]
    replace: list[tuple[Want, Copy]]
    gone: list[Copy]
    copies: list[Copy]
    wants: list[Want]
    same: list[tuple[Want, Copy]]           # copies at the current target already holding their member's revision


UPRIGHT_FIELD = "export_upright"
"""The album's upright setting (CC-080) is its newest audit entry of this field: the schema has no column."""


def upright(album_id: int) -> bool:
    row = runtime.db().query_one("SELECT new_value FROM ChangeLog WHERE target_type = 'album' AND target_id = ? "
                                 "AND field = ? ORDER BY id DESC LIMIT 1", (str(album_id), UPRIGHT_FIELD))
    return bool(row and row[0] and json.loads(row[0]) is True)


def settings(ctx: RequestContext, album_id: int) -> Settings:
    a = albums.get_album(ctx, album_id)                    # NOT_FOUND
    row = runtime.db().query_one("SELECT last_refresh FROM Albums WHERE id = ?", (album_id,))
    return Settings(album_id=album_id, name=a["name"], enabled=bool(a["export_enabled"]),
                    target_type=a["target_type"], root_id=a["export_root_id"], target_ref=a["target_ref"],
                    shape=a["export_shape"], copy_name_mode=a["copy_name_mode"],
                    copy_name_template=a["copy_name_template"], sync_deletions=bool(a["sync_deletions"]),
                    last_refresh_column=row[0] if row else None, upright=upright(album_id))


# --- what the album should hold ---------------------------------------------------------------

def photos(ctx: RequestContext, album_id: int, below: bool) -> list[int]:
    out: list[int] = []
    cursor: str | None = None
    while True:
        page = albums.list_album_photos(ctx, album_id, include_sub_albums=below, cursor=cursor, page_size=PAGE)
        out += [p["photo_id"] for p in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            return out


def _children(ctx: RequestContext, album_id: int) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    cursor: str | None = None
    while True:
        page = albums.list_albums(ctx, parent_id=album_id, cursor=cursor, page_size=PAGE)
        out += [(a["album_id"], a["name"]) for a in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            return out


def _tree(ctx: RequestContext, album_id: int, folder: str) -> list[tuple[str, list[int]]]:
    out = [(folder, photos(ctx, album_id, below=False))]
    for child_id, child_name in _children(ctx, album_id):
        out += _tree(ctx, child_id, f"{folder}/{safe_name(child_name)}".lstrip("/"))
    return out


def layout(ctx: RequestContext, s: Settings) -> list[tuple[str, list[int]]]:
    """(folder, photo IDs in album order) for every folder the album fills at its target."""
    if s.target_type == "google_photos" or (s.shape == "one_folder" and s.target_type != "meural"):
        return [("", photos(ctx, s.album_id, below=True))]
    if s.target_type == "meural":
        if s.shape == "one_folder":
            return [(MEURAL_FOLDERS[0], photos(ctx, s.album_id, below=True))]
        groups = [(MEURAL_FOLDERS[0], photos(ctx, s.album_id, below=False))]
        for i, (child_id, _name) in enumerate(_children(ctx, s.album_id)):
            folder = MEURAL_FOLDERS[min(i + 1, 3)]
            groups.append((folder, photos(ctx, child_id, below=True)))
        return groups
    return _tree(ctx, s.album_id, "")


_ARCHIVED = ("SELECT u.file_hash, u.root_id, u.relative_path, u.file_name, u.create_datetime FROM UniquePhotos u "
             "WHERE u.photo_id = ? AND u.root_id IS NOT NULL AND u.relative_path IS NOT NULL "
             "AND substr(u.relative_path, 1, 8) != '_Import/' "
             "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
             "ORDER BY u.rowid DESC LIMIT 1")


def wants(ctx: RequestContext, s: Settings) -> list[Want]:
    """Every copy the album should have: photos still waiting for approval have no archive file and wait."""
    db, out = runtime.db(), []
    seen: set[tuple[str, int]] = set()
    orders: dict[str, int] = {}
    for folder, photo_ids in layout(ctx, s):
        for pid in photo_ids:
            if (folder, pid) in seen:
                continue
            seen.add((folder, pid))
            row = db.query_one(_ARCHIVED, (pid,))
            if row is None:
                continue
            orders[folder] = orders.get(folder, 0) + 1
            out.append(Want(folder=folder, photo_id=pid, file_hash=row["file_hash"], root_id=row["root_id"],
                            rel=row["relative_path"], order=orders[folder],
                            original_name=os.path.basename(row["file_name"].replace("\\", "/")),
                            taken=row["create_datetime"], edit_state=_edit_state(ctx, pid, s.upright)))
    return out


def _edit_state(ctx: RequestContext, photo_id: int, upright: bool = False) -> str:
    """The member's edit state (CC-029; "upright:<flag>" for the upright setting, CC-080); "" when it cannot
    be read now (copying it reports why)."""
    try:
        return images.run_get_edit_state(ctx, photo_id, upright)
    except ServiceError:
        return ""


# --- what it holds ----------------------------------------------------------------------------

def location_key(album_id: int, backend: str, bucket: str, folder: str) -> str:
    return f"album_export:{album_id}:{backend}:{bucket}:{folder}"


def _drawn(album_id: int) -> dict[str, tuple[str, int | None]]:
    """Each copy's (edit state, size) from the newest audit entry that wrote it."""
    out: dict[str, tuple[str, int | None]] = {}
    for (value,) in runtime.db().query(
            "SELECT new_value FROM ChangeLog WHERE target_type = 'album' AND target_id = ? "
            "AND field IN ('export_copy', 'export_copy_put_back') ORDER BY id", (str(album_id),)):
        v = json.loads(value) if value else None
        if isinstance(v, dict) and v.get("copy"):
            out[v["copy"]] = (str(v.get("edits") or ""), v.get("size"))
    return out


def copies(album_id: int) -> list[Copy]:
    drawn = _drawn(album_id)
    rows = runtime.db().query(
        "SELECT f.id, f.file_hash, f.storage_backend, f.cloud_bucket, f.relative_path, u.photo_id "
        "FROM FileLocations f JOIN UniquePhotos u ON u.file_hash = f.file_hash "
        "WHERE f.location_type LIKE ? ORDER BY f.id", (f"album_export:{album_id}:%",))
    return [Copy(id=r["id"], photo_id=r["photo_id"], file_hash=r["file_hash"], backend=r["storage_backend"],
                 bucket=r["cloud_bucket"] or "", rel=r["relative_path"],
                 edit_state=drawn.get(r["relative_path"], ("", None))[0],
                 size=drawn.get(r["relative_path"], ("", None))[1]) for r in rows]


def current(w: Want, c: Copy) -> bool:
    """The copy holds the member as it is now: the same revision drawn with the same edits."""
    return c.file_hash == w.file_hash and c.edit_state == w.edit_state


def plan(ctx: RequestContext, s: Settings) -> Plan:
    want_list, have = wants(ctx, s), copies(s.album_id)
    here: dict[tuple[str, int], Copy] = {}
    gone: list[Copy] = []
    for c in have:
        key = (c.folder, c.photo_id)
        if c.backend != s.target_type or c.bucket != s.bucket or key in here:
            gone.append(c)                  # made for another target, or a second copy of one photo
        else:
            here[key] = c
    wanted = {(w.folder, w.photo_id) for w in want_list}
    gone += [c for k, c in here.items() if k not in wanted]
    add = [w for w in want_list if (w.folder, w.photo_id) not in here]
    held = [(w, here[(w.folder, w.photo_id)]) for w in want_list if (w.folder, w.photo_id) in here]
    replace = [(w, c) for w, c in held if not current(w, c)]
    same = [(w, c) for w, c in held if current(w, c)]
    return Plan(add=add, replace=replace, gone=gone, copies=have, wants=want_list, same=same)


# --- copy names -------------------------------------------------------------------------------

def check_template(template: Any) -> str:
    if not isinstance(template, str) or not template.strip():
        raise invalid("copy_name_template", "a template is needed")
    if template.count("{") != template.count("}"):
        raise invalid("copy_name_template", "braces do not match")
    fields = _FIELD.findall(template)
    if not fields:
        raise invalid("copy_name_template", "use at least one placeholder, such as {order:03d}")
    for name, fmt in fields:
        if name not in PLACEHOLDERS:
            raise invalid("copy_name_template", f"unknown placeholder {{{name}}}")
        if fmt and (name not in NUMBERED or not _NUMBER_FORMAT.match(fmt)):
            raise invalid("copy_name_template", f"{{{name}:{fmt}}}: only counter and order take a width, as 03d")
    return template.strip()


def _date_parts(value: str | None) -> dict[str, str]:
    raw = (value or "").replace(" ", "T")
    date, _, time = raw.partition("T")
    ymd = (re.split(r"[-:]", date) + ["00", "00"])[:3] if date else ["0000", "00", "00"]
    hms = (time.split(":") + ["00", "00", "00"])[:3] if time else ["00", "00", "00"]
    return {"year": ymd[0].zfill(4), "month": ymd[1].zfill(2), "day": ymd[2].zfill(2),
            "hour": hms[0].zfill(2), "minute": hms[1].zfill(2), "second": hms[2][:2].zfill(2)}


def base_name(w: Want, mode: str, template: str | None) -> tuple[str, str]:
    """(stem, extension) of a copy before clashes are told apart."""
    archive_name = w.rel.rsplit("/", 1)[-1]
    stem, ext = os.path.splitext(archive_name)
    if mode != "template" or not template:
        return stem, ext
    original_stem, original_ext = os.path.splitext(w.original_name)
    values: dict[str, Any] = {**_date_parts(w.taken), "original_name": original_stem,
                              "original_name_no_ext": original_stem, "ext": original_ext or ext,
                              "counter": w.order, "order": w.order}

    def fill(m: re.Match[str]) -> str:
        value = values[m.group(1)]
        return format(value, m.group(2)) if m.group(2) else str(value)

    made = _FIELD.sub(fill, template)
    if ext and made.lower().endswith(ext.lower()):
        made = made[: -len(ext)]
    return safe_name(made) or stem, ext.lower()


def free_name(stem: str, ext: str, taken: set[str]) -> tuple[str, bool]:
    """stem + ext, or stem_1, stem_2 ... (compared ignoring case); whether it clashed. Adds it to taken."""
    name, n = f"{stem}{ext}", 0
    while name.lower() in taken:
        n += 1
        name = f"{stem}_{n}{ext}"
    taken.add(name.lower())
    return name, n > 0


def fresh_names(want_list: list[Want], mode: str, template: str | None) -> tuple[list[str], int]:
    """The names a Rebuild would give, in order, and how many clashes were told apart."""
    taken: dict[str, set[str]] = {}
    names, clashes = [], 0
    for w in want_list:
        name, clashed = free_name(*base_name(w, mode, template), taken.setdefault(w.folder, set()))
        names.append(name)
        clashes += clashed
    return names, clashes
