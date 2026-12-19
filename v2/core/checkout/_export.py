"""Export with sidecars, and check-out (Spec 3, Export, check-out and check-in).

What each photo's export writes (plan):
- The image (CC-029): picture "edited" (default) writes it as the app shows it, every edit and
  turn drawn at full size, upright with orientation flag 1, EXIF kept (images.run_write_edited_copy);
  a photo with no edits and no turn, picture "original", a RAW file and a video are copied byte
  for byte.
- Each stored sidecar of the photo (Sidecars, imported, locked or probable pairing) whose
  format is chosen, named in its own app's style and renamed in step with the image.
  Google Takeout .json, .picasa.ini and other kinds are never exported. Every sidecar is recreated
  from what the database keeps of it (CC-058): a large one that kept only its metadata goes out as
  kept (an .xmp without its embedded pictures); one that kept nothing, Mylio's .myb (a bundle of
  pictures: its iPhone edits are the photo's own edits and are drawn into an edited copy) and Apple's
  edited copy (IMG_E1234.*) are never written.
- Enriched: the approved archive values go into the standard XMP sidecar (updated in
  place), else into a JPEG, HEIC, TIFF, PNG or WebP itself, else into a companion .xmp
  (RAW files, videos). App-specific sidecars are copied unchanged. Original: nothing is
  written into any file.
- The birth certificate (CC-080): every copy the app writes carries the private XMP-pyphoto
  PhotoID, LibraryID (backup.run_get_library_id) and Exported (the export time, as in ExportLog):
  in the image when the image is written (an edited copy, or the knowledge goes into it), else in
  the .xmp that carries the knowledge (RAW files, videos, other kinds). A copy written byte for byte
  with nothing beside it (Original) carries none: its exact fingerprint already names its photo.
  ExportLog.pixel_hash keeps the copy's import content hash (core.shared.image_hash), so an import
  knows a copy whose pixels are still as the app wrote them.
- Turn photos upright for old photo frames (CC-080, upright): a photo with no edits and no turn of
  its own whose file has a camera orientation flag other than 1 is drawn upright with flag 1
  (images.run_write_edited_copy upright), with either picture choice. Off: as before.
The archive file is only read. Each copy gets its own name in the export folder, so a
copy already there (perhaps checked out and edited) is never overwritten.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import uuid
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from PIL import Image

import core.backup.service as backup
import core.images.service as images
from core.checkout import _common as c
from core.checkout import _fields
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.db.connection import Database, utc_now
from core.shared import audit_route, exiftool, image_hash, live, runtime, sidecars as sidecars_kept, storage
from core.shared.jobs import JobHandle

JOB_TYPE = "export_photos"
SAMPLE = 50
RAW = {".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".dng", ".orf", ".rw2", ".raf", ".pef",
       ".srw", ".x3f", ".3fr", ".iiq", ".rwl", ".erf", ".mrw", ".kdc", ".dcr"}
WRITABLE = {".jpg", ".jpeg", ".heic", ".heif", ".tif", ".tiff", ".png", ".webp"}
APP_SPECIFIC = {"aae", "dop", "cos", "on1", "pp3"}
NEVER_WRITTEN = {"myb", "iphone_render"}
"""Sidecars never recreated on export (CC-058): Mylio's bundle of pictures, Apple's edited copy."""
LIGHTROOM_WARNING = ("Edits made in Lightroom with \"Automatically write changes into XMP\" off stay in its "
                     "catalog and cannot come back")
# An XMP sidecar Lightroom or Camera Raw wrote: its tool's name or its develop settings (CC-048)
_LIGHTROOM_MARKS = (b"lightroom", b"ns.adobe.com/camera-raw-settings")
_PRIVATE = "XMP-pyphoto"                 # the app's private XMP section (core/shared/exiftool.config)
_EMPTY_XMP = ('<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
              '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
              '</rdf:RDF></x:xmpmeta>\n<?xpacket end="w"?>\n')


@dataclass
class _Sidecar:
    kind: str
    stored_name: str                    # the name it was imported with
    content: bytes | None               # None: a companion .xmp made here
    action: str
    name: str = ""                      # the name it gets in the export folder


@dataclass
class _Plan:
    pid: int
    file_hash: str
    root_id: int
    relative_path: str
    image_name: str
    image_action: str
    edit_state: str                     # "" unless the copy is drawn with the photo's edits (or upright, CC-080)
    knowledge: str | None               # 'image', 'sidecar' (the xmp) or None
    lightroom: bool = False             # its XMP goes out and was written by Lightroom (CC-048)
    sidecars: list[_Sidecar] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# -- planning -------------------------------------------------------------------------------

def _stored_sidecars(db: Database, pid: int) -> list[sqlite3.Row]:
    """One stored sidecar per kind: locked before probable, newest first."""
    # Imported sidecars are recorded against the staged file; the kept copy's are the photo's.
    rows = db.query("SELECT kind, source_path, content, dropped, sha256 FROM Sidecars WHERE (photo_id = ? "
                    "OR staging_id IN (SELECT id FROM ImportStaging WHERE photo_id = ? AND is_kept = 1)) "
                    "AND version_kind = 'original' AND link_strength IN ('locked', 'probable') "
                    "ORDER BY CASE link_strength WHEN 'locked' THEN 0 ELSE 1 END, id DESC", (pid, pid))
    seen: dict[str, sqlite3.Row] = {}
    for r in rows:
        seen.setdefault(r["kind"], r)
    return list(seen.values())


def _base(path: str) -> str:
    return PurePosixPath(path.replace("\\", "/")).name


def _stem(name: str) -> str:
    return name.rsplit(".", 1)[0] if "." in name else name


def renamed(sidecar: str, old_image: str, new_image: str) -> str:
    """A sidecar's name follows its image's: IMG_1.CR2.xmp -> NEW.CR2.xmp, IMG_1.xmp -> NEW.xmp."""
    if old_image and sidecar.lower().startswith(old_image.lower() + "."):
        return new_image + sidecar[len(old_image):]
    old_stem = _stem(old_image)
    if old_stem and sidecar.lower().startswith(old_stem.lower() + "."):
        return _stem(new_image) + sidecar[len(old_stem):]
    return sidecar


def check_picture(picture: Any) -> str:
    if picture not in ("edited", "original"):
        raise invalid("picture", "must be edited or original")
    return str(picture)


def _has_edits(db: Database, pid: int) -> bool:
    return db.query_one("SELECT 1 FROM PhotoEdits WHERE photo_id = ? AND state = 'active' LIMIT 1", (pid,)) is not None


def plan(ctx: RequestContext, db: Database, pid: int, mode: str, formats: list[str], picture: str,
         upright: bool = False) -> _Plan:
    """What exporting one photo writes. ItemFailed NOT_FOUND when the photo has no archive file."""
    row = c.current_file(db, pid)
    if row is None:
        raise c.ItemFailed(ErrorCode.NOT_FOUND, "photo not found, or not in the archive yet")
    image = _base(row["relative_path"])
    ext = os.path.splitext(image)[1].lower()
    media = db.query_one("SELECT media_kind FROM PhotoFields WHERE photo_id = ?", (pid,))
    video = media is not None and media["media_kind"] == "video"
    raw = ext in RAW
    p = _Plan(pid, row["file_hash"], row["root_id"], row["relative_path"], image, "copy", "", None)
    if raw or video or ext not in WRITABLE:
        if _has_edits(db, pid):
            p.warnings.append("The edits cannot be drawn into this kind of file; it goes out as it is")
    else:
        try:
            state = images.run_get_edit_state(ctx, pid, upright)   # has edits exactly when not "" (CC-040)
        except ServiceError as e:
            raise c.ItemFailed(e.code, e.message) from e
        if picture == "edited" or state.startswith("upright:"):   # upright: no edits, only the camera's flag
            p.edit_state = state
            if state:
                p.image_action = "copy_edited"
        elif state:
            p.warnings.append("The original picture goes out, without the edits made in the app")
    if raw:
        p.image_action = "copy_raw_untouched"
    old_name = _base(row["file_name"] or image)
    xmp = None
    for s in _stored_sidecars(db, pid):
        name = renamed(_base(s["source_path"]), old_name, image)
        if s["kind"] not in formats or s["kind"] in NEVER_WRITTEN or s["content"] is None or \
                (s["dropped"] is not None and s["kind"] not in sidecars_kept.TEXT_KINDS):
            # named as it was imported: it does not go out (CC-058: nothing kept to recreate it from)
            p.sidecars.append(_Sidecar(s["kind"], _base(s["source_path"]), None, "not_exported",
                                       _base(s["source_path"])))
            continue
        action = "updated" if mode == "enriched" and s["kind"] == "xmp" else "copied_unchanged"
        sc = _Sidecar(s["kind"], name, bytes(s["content"]), action, name)
        p.sidecars.append(sc)
        if s["kind"] == "xmp":
            xmp = sc
            p.lightroom = _from_lightroom(sc)
        if sc.content is not None and b"mylio" in sc.content.lower() and mode == "enriched":
            p.warnings.append("Mylio may rewrite this sidecar on its next sync; correct it through Mylio if so")
    if mode == "enriched":
        if xmp is not None:
            p.knowledge = "sidecar"
        elif not raw and not video and ext in WRITABLE:
            p.knowledge = "image"
            if p.image_action == "copy":
                p.image_action = "copy_with_metadata"
        elif "xmp" in formats:
            name = _stem(image) + ".xmp"
            p.sidecars.append(_Sidecar("xmp", name, None, "companion_xmp", name))
            p.knowledge = "sidecar"
        else:
            p.warnings.append("Choose the XMP sidecar format to send the archive's knowledge with this file")
        a = _fields.approved(db, pid)
        if a["taken"] is None and db.query_one("SELECT taken_local FROM PhotoFields WHERE photo_id = ? "
                                               "AND taken_local IS NOT NULL", (pid,)):
            p.warnings.append("The date is waiting for review, so it goes out as it was imported")
    return p


def _from_lightroom(sc: _Sidecar) -> bool:
    """The XMP sidecar was written by Lightroom or Camera Raw (its first 64 KB are looked at)."""
    head = (sc.content[:65536] if sc.content is not None else b"").lower()
    return any(m in head for m in _LIGHTROOM_MARKS)


def _shape(p: _Plan) -> dict[str, Any]:
    return {"photo_id": p.pid, "image_action": p.image_action,
            "sidecars": [{"name": s.name, "action": s.action} for s in p.sidecars], "warnings": list(p.warnings)}


def check_upright(upright: Any) -> bool:
    if not isinstance(upright, bool):
        raise invalid("upright", "must be true or false")
    return upright


def preview(ctx: RequestContext, photo_ids: Any, mode: Any, sidecar_formats: Any,
            picture: Any, upright: Any = False) -> dict[str, Any]:
    ids = c.check_ids(photo_ids, "photo_ids")
    mode = c.check_mode(mode)
    picture = check_picture(picture)
    upright = check_upright(upright)
    db = runtime.db()
    formats = c.check_formats(sidecar_formats) if sidecar_formats is not None else c.get_formats(db)
    items, warnings = [], []
    images_out: dict[str, int] = {}
    notes: dict[str, int] = {}          # each photo note, in the order first met, with its count
    lightroom = False
    for pid in ids:
        try:
            p = plan(ctx, db, pid, mode, formats, picture, upright)
        except c.ItemFailed as e:
            warnings.append(f"photo {pid} was not found" if e.code is ErrorCode.NOT_FOUND
                            else f"photo {pid}: {e.reason}")
            continue
        items.append(_shape(p))
        images_out[p.image_action] = images_out.get(p.image_action, 0) + 1
        for w in dict.fromkeys(p.warnings):
            notes[w] = notes.get(w, 0) + 1
        lightroom = lightroom or p.lightroom
    if lightroom:                       # only when a photo came with Lightroom's XMP and it goes out (CC-048)
        warnings.append(LIGHTROOM_WARNING)
    files = sum(1 + sum(1 for s in i["sidecars"] if s["action"] != "not_exported") for i in items)
    return {"photos": len(items), "files": files, "warnings": warnings, "sample": items[:SAMPLE],
            "images": images_out, "notes": [{"text": t, "photos": n} for t, n in notes.items()]}


# -- starting -------------------------------------------------------------------------------

def start(ctx: RequestContext, photo_ids: Any, destination: Any, mode: Any, check_out: Any,
          sidecar_formats: Any, picture: Any, motion: Any = False, upright: Any = False) -> int:
    ids = c.check_ids(photo_ids, "photo_ids")
    if not isinstance(motion, bool):
        raise invalid("motion", "true or false")
    db = runtime.db()
    clips = live.motion_of(db.connection(), ids) if motion else {}
    if clips:                           # each Live Photo's motion right after its still, named like it (CC-075)
        ids = [x for pid in ids for x in ([pid, clips[pid]] if pid in clips else [pid])]
        ids = list(dict.fromkeys(ids))
    mode = c.check_mode(mode)
    picture = check_picture(picture)
    upright = check_upright(upright)
    db = runtime.db()
    formats = c.check_formats(sidecar_formats) if sidecar_formats is not None else c.get_formats(db)
    root_id = c.export_root(ctx, db, destination)
    return runtime.jobs().submit(ctx, JOB_TYPE, {"photo_ids": ids, "mode": mode, "check_out": bool(check_out),
                                                 "formats": formats, "root_id": root_id,
                                                 "picture": picture, "upright": upright,
                                                 "motion_of": {str(m): st for st, m in clips.items()}})


# -- the job --------------------------------------------------------------------------------

def run(h: JobHandle) -> dict[str, Any]:
    p = h.params
    db = runtime.db()
    cp = h.checkpoint or {"i": 0, "changed": 0, "files": 0, "failed": []}
    ids = p["photo_ids"]
    try:
        folder = _folder(db, p["root_id"])
    except c.ItemFailed as e:
        return {"changed": 0, "files": 0, "failed": [e.failure(pid) for pid in ids]}
    p = {**p, "library_id": backup.run_get_library_id(h.ctx)}
    while cp["i"] < len(ids):
        if h.should_stop():
            h.save_checkpoint(cp)
            return {"changed": cp["changed"], "failed": cp["failed"], "files": cp["files"]}
        pid = ids[cp["i"]]
        still = p.get("motion_of", {}).get(str(pid))
        try:
            named = cp.setdefault("names", {})
            cp["files"] += _export_one(h.ctx, db, h.job_id, folder, pid, p, named.get(str(still)), named)
            if still is None:
                cp["changed"] += 1          # a Live Photo's motion is part of its photo, not one more photo
        except c.ItemFailed as e:
            cp["failed"].append(e.failure(pid))
        cp["i"] += 1
        if cp["i"] % 25 == 0:
            h.save_checkpoint(cp)
        h.progress(cp["i"], len(ids))
    return {"changed": cp["changed"], "failed": cp["failed"], "files": cp["files"]}


def _folder(db: Database, root_id: int) -> Path:
    try:
        folder = storage.root_location(db, root_id)
    except ServiceError as e:
        raise c.ItemFailed(ErrorCode.EXTERNAL_FAILED, e.message) from e
    if not folder.is_dir():
        raise c.ItemFailed(ErrorCode.EXTERNAL_FAILED, "the export folder cannot be reached")
    return folder


def _free_names(folder: Path, pl: _Plan) -> None:
    """Give the image (and its sidecars, in step) a name nothing in the folder has yet."""
    base, n = pl.image_name, 1
    while True:
        image = base if n == 1 else f"{_stem(base)} ({n}){base[len(_stem(base)):]}"
        names = [image] + [renamed(s.stored_name, base, image) for s in pl.sidecars if s.action != "not_exported"]
        if not any((folder / name).exists() for name in names):
            break
        n += 1
    for s in pl.sidecars:
        if s.action != "not_exported":
            s.name = renamed(s.stored_name, base, image)
    pl.image_name = image


def _drawn(conn: sqlite3.Connection, pid: int) -> tuple[list[int], int]:
    """The edit instructions (IDs) and orientation flag drawn into an edited copy: what approving its
    returned picture takes off the photo (CC-029)."""
    ids = [r[0] for r in conn.execute("SELECT id FROM PhotoEdits WHERE photo_id = ? AND state = 'active' "
                                      "ORDER BY position", (pid,))]
    flag = conn.execute("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (pid,)).fetchone()
    return ids, int(flag[0]) if flag and flag[0] else 1


def birth_certificate(pid: int, library_id: str, exported: str) -> dict[str, Any]:
    """The private tags every exported copy carries (CC-080): which photo of which library, written when."""
    return {f"{_PRIVATE}:PhotoID": pid, f"{_PRIVATE}:LibraryID": library_id, f"{_PRIVATE}:Exported": exported}


def _content_hash(image: Path) -> str | None:
    """The copy's import content hash (None for a file Pillow cannot decode: RAW, video)."""
    try:
        with Image.open(image) as img:
            return image_hash.content_hash(image_hash.upright_rgb(img))
    except image_hash.DECODE_ERRORS:
        return None


def _export_one(ctx: RequestContext, db: Database, job_id: int, folder: Path, pid: int, p: dict[str, Any],
                like: str | None = None, named: dict[str, str] | None = None) -> int:
    """Export one photo; like: the stem its still went out under (a Live Photo's motion, CC-075), so the
    two keep one name (IMG_1234.HEIC and IMG_1234.MOV); named gets this photo's stem."""
    upright = bool(p.get("upright", False))
    pl = plan(ctx, db, pid, p["mode"], p["formats"], p.get("picture", "edited"), upright)
    if like:
        pl.image_name = like + os.path.splitext(pl.image_name)[1]
    src = c.resolve(db, pl.root_id, pl.relative_path)
    if not src.is_file():
        raise c.ItemFailed(ErrorCode.EXTERNAL_FAILED, "the archive file is missing")
    _free_names(folder, pl)
    if named is not None:
        named[str(pid)] = _stem(pl.image_name)
    written: list[Path] = []
    document_id = f"xmp.did:pyphoto-{uuid.uuid4().hex}"
    now = utc_now()                              # the export time: in ExportLog and the birth certificate
    try:
        image = folder / pl.image_name
        written.append(image)
        if pl.edit_state:
            images.run_write_edited_copy(ctx, pid, str(image), upright)
        else:
            shutil.copyfile(src, image)
        sidecars = [s for s in pl.sidecars if s.action != "not_exported"]
        xmp_path = None
        for s in sidecars:
            path = folder / s.name
            written.append(path)
            path.write_bytes(s.content if s.content is not None else _EMPTY_XMP.encode("utf-8"))
            if s.kind == "xmp":
                xmp_path = path
        marker = birth_certificate(pid, p["library_id"], now) if p.get("library_id") and exiftool.available() else {}
        marked = image if pl.edit_state or pl.knowledge == "image" else xmp_path if pl.knowledge else None
        if pl.knowledge is not None:
            target = image if pl.knowledge == "image" else xmp_path
            assert target is not None
            approved = _fields.approved(db, pid)
            if pl.edit_state:                    # the turn is drawn into the pixels: the copy's flag is 1
                approved["orientation"] = 1
            tags = _fields.tags_to_write(approved, target.name, pl.knowledge != "image", document_id)
            exiftool.write_tags(target, {**tags, **(marker if target == marked else {})}, keep_modified_time=False)
        if marker and marked is not None and marked != (image if pl.knowledge == "image" else xmp_path):
            exiftool.write_tags(marked, marker, keep_modified_time=False)     # an edited copy, Original mode
        checksum = c.sha256_file(image)
        pixels = c.pixel_hash(image)
        content = _content_hash(image) if pl.image_action != "copy_raw_untouched" else None
        read = exiftool.read_tags([image] + ([xmp_path] if xmp_path else []))
        fields = _fields.read(read)
        finals = [(s, sidecars_kept.absorb(folder / s.name, s.kind)) for s in sidecars]
    except (OSError, ServiceError) as e:
        for path in written:
            path.unlink(missing_ok=True)
        reason = e.message if isinstance(e, ServiceError) else (e.strerror or str(e))
        raise c.ItemFailed(ErrorCode.EXTERNAL_FAILED, f"the copy could not be written: {reason}") from e
    knowledge_format = "xmp" if pl.knowledge == "sidecar" else (sidecars[0].kind if sidecars else None)

    def save(conn: sqlite3.Connection) -> None:
        export_id = conn.execute(
            "INSERT INTO ExportLog (timestamp, job_id, photo_id, file_hash, destination_root_id, destination_path, "
            "export_mode, sidecar_format, sidecar_document_id, exported_checksum, pixel_hash) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (now, job_id, pid, pl.file_hash, p["root_id"], pl.image_name, p["mode"], knowledge_format,
             document_id if pl.knowledge else None, checksum, content)).lastrowid
        if pl.edit_state:        # what was drawn in, for "Keep as a new version" when it comes back edited (CC-080)
            drawn_in = _drawn(conn, pid)
            audit_route.record_change(ctx, conn, "photo", pid, "export_drawn", None, {
                "export_id": export_id, "edits_drawn": drawn_in[0], "orientation_drawn": drawn_in[1]})
        for s, a in finals:                          # absorbed like any sidecar (CC-058)
            conn.execute("INSERT INTO Sidecars (photo_id, source_path, kind, link_strength, version_kind, content, "
                         "sha256, size, read_timestamp, dropped) VALUES (?, ?, ?, 'locked', 'exported', ?, ?, ?, ?, ?)",
                         (pid, s.name, s.kind, a.content, a.sha256, a.size, now, a.dropped))
        if not p["check_out"]:
            return
        cid = int(conn.execute(
            "INSERT INTO CheckOuts (photo_id, file_hash, export_log_id, root_id, relative_path, export_mode, "
            "checksum_out, checked_out_timestamp, status) VALUES (?,?,?,?,?,?,?,?, 'Out')",
            (pid, pl.file_hash, export_id, p["root_id"], pl.image_name, p["mode"], checksum, now)).lastrowid or 0)
        drawn = _drawn(conn, pid) if pl.edit_state else None
        audit_route.record_change(ctx, conn, "photo", pid, "check_out", None, {
            "check_out_id": cid, "destination": c.root_name(db, p["root_id"]), "fields": fields, "pixels": pixels,
            **({"edits_drawn": drawn[0], "orientation_drawn": drawn[1]} if drawn else {}),
            "document_id": document_id if pl.knowledge else None,
            "sidecars": [{"name": s.name, "kind": s.kind, "sha256": a.sha256} for s, a in finals]})

    db.write(save)
    return len(written)
