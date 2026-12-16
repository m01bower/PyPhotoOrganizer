"""The Apply rotations utility: what it would write, and its job.

What: the photos with stored quarter turns (an orientation flag other than the
one imported, or than the one the last Apply left) or an active straighten
instruction, and a job that writes them into the pixels of a new file.
Why/Outcome: see service.py.

For each photo the job draws the archive file upright as shown, turned and/or
straightened at full size, saves it at maximum quality with orientation flag 1
in a work folder on the photo's disk, and hands it to the archive writer
(archive.run_add_revision, reason apply_rotations), which keeps the old file in
the Prior Revision Archive. The work file is then removed. The applied turns
and straighten instructions are cleared from the photo and the change is
recorded (field 'applied_rotation') outside the edit Undo stack, because the
file itself now holds them. Source files are never touched.
JPEG turns are re-encoded at quality 100 (no chroma subsampling) on the new
revision, while the original stays in the Prior Revision Archive.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageOps

import core.archive.service as archive
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.contracts.shapes import Failure, JobId, PhotoId, PhotoSummary
from core.edits import _draw, _rules, _store
from core.shared import audit_route, edit_maths, runtime, storage
from core.shared.jobs import JobHandle

if TYPE_CHECKING:  # service.py imports this module
    from core.edits.service import RotationKind, RotationPreview

JOB_TYPE = "apply_rotations"
SAMPLE = 20
WORK_FOLDER = "_Work/apply_rotations"
APPLIED = "applied_rotation"


def _baseline(conn: sqlite3.Connection, photo_id: int, flag: int) -> int:
    """The flag the file itself shows: the one the last Apply left, else the one imported."""
    row = conn.execute("SELECT new_value FROM ChangeLog WHERE target_type = 'photo' AND target_id = ? AND field = ? "
                       "ORDER BY id DESC LIMIT 1", (str(photo_id), APPLIED)).fetchone()
    return int(json.loads(row[0])["orientation"]) if row else _store.imported_orientation(conn, photo_id, flag)


def _targets(conn: sqlite3.Connection, kinds: list[str],
             photo_ids: list[PhotoId] | None) -> list[tuple[int, bool, bool]]:
    """(photo, has quarter turns, has a straighten) for each photo Apply rotations would write."""
    if photo_ids is None:
        ids = [r[0] for r in conn.execute(
            "SELECT CAST(target_id AS INTEGER) FROM ChangeLog WHERE target_type = 'photo' AND field = 'orientation' "
            "UNION SELECT photo_id FROM PhotoEdits WHERE kind = 'straighten' AND state = 'active' ORDER BY 1")]
    else:
        ids = [p for p in photo_ids if isinstance(p, int) and not isinstance(p, bool)]
    out = []
    for pid in ids:
        row = _store.photo(conn, pid)
        if row is None or row["media_kind"] == "video":
            continue
        flag = row["orientation"]
        turned = "quarter_turns" in kinds and flag is not None and \
            _store.turns_between(_baseline(conn, pid, flag), flag) != 0
        straight = "straighten" in kinds and conn.execute(
            "SELECT 1 FROM PhotoEdits WHERE photo_id = ? AND kind = 'straighten' AND state = 'active' LIMIT 1",
            (pid,)).fetchone() is not None
        if turned or straight:
            out.append((pid, turned, straight))
    return out


def _summary(conn: sqlite3.Connection, photo_id: int) -> PhotoSummary:
    """The grid cell of an archived photo, from the tables (C8 is the module that lists photos)."""
    u = conn.execute("SELECT file_hash, file_name, relative_path, date_level, date_precision, date_source "
                     "FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS "
                     "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
                     "ORDER BY rowid DESC LIMIT 1", (photo_id,)).fetchone()
    f = conn.execute("SELECT media_kind, taken_local, taken_utc_offset FROM PhotoFields WHERE photo_id = ?",
                     (photo_id,)).fetchone()
    marks = conn.execute("SELECT rating, color_label FROM PhotoMarks WHERE photo_id = ?", (photo_id,)).fetchone()
    actions = {r[0] for r in conn.execute("SELECT action_type FROM TriageActions WHERE photo_id = ? "
                                          "AND unmarked_timestamp IS NULL", (photo_id,))}
    review = conn.execute("SELECT review_status FROM UnreliableDates WHERE photo_id = ? ORDER BY id DESC LIMIT 1",
                          (photo_id,)).fetchone()
    vault = conn.execute("SELECT 1 FROM DeletedFiles WHERE photo_id = ? AND is_restored = 0 LIMIT 1",
                         (photo_id,)).fetchone()
    version = conn.execute("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (photo_id,)).fetchone()
    taken = None
    if f is not None and f["taken_local"]:
        value = f["taken_local"]
        precision = (u["date_precision"] if u else None) or \
            ("time" if "T" in value else {4: "year", 7: "month"}.get(len(value), "day"))
        taken = {"value": value, "precision": precision, "utc_offset": f["taken_utc_offset"],
                 "source": (u["date_source"] if u else None) or "camera"}
    path = (u["relative_path"] or u["file_name"] or "") if u else ""
    return {  # type: ignore[typeddict-item]
        "photo_id": photo_id, "file_name": path.replace("\\", "/").rsplit("/", 1)[-1],
        "media_kind": (f["media_kind"] if f else None) or "photo", "taken": taken,
        "rating": marks["rating"] if marks else 0, "colour_label": marks["color_label"] if marks else None,
        "favourite": "favorite" in actions, "red_x": "delete" in actions,
        "review_status": review[0] if review else None, "date_level": u["date_level"] if u else None,
        "stage": "in_vault" if vault else "archived" if u else "queued",
        "thumbnail_version": version[0] if version else 1, "file_hash": (u["file_hash"] if u else "") or ""}


def _check(kinds: Any, photo_ids: Any) -> tuple[list[str], list[PhotoId] | None]:
    return _rules.check_rotation_kinds(kinds), None if photo_ids is None else _rules.check_ids(photo_ids)


def preview_apply_rotations(ctx: RequestContext, kinds: list[RotationKind],
                            photo_ids: list[PhotoId] | None = None) -> RotationPreview:
    k, ids = _check(kinds, photo_ids)
    conn = runtime.db().connection()
    targets = _targets(conn, k, ids)
    return {"files": len(targets), "quarter_turns": sum(t for _, t, _ in targets),
            "straightens": sum(s for _, _, s in targets),
            "sample": [_summary(conn, pid) for pid, _, _ in targets[:SAMPLE]]}


def _draw_file(src: Path, dst: Path, flag: int, bake_turns: bool, angles: list[float]) -> int:
    """Save src upright as shown (turns baked or not), straightened, at full size into dst with orientation
    flag 1. Returns the flag the photo must now carry (1, or the turns left unbaked)."""
    with Image.open(src) as raw:
        fmt = raw.format or "JPEG"
        exif = raw.getexif()
        file_flag = int(exif.get(0x0112) or 1)
        img = ImageOps.exif_transpose(raw)
    k = _store.turns_between(file_flag, flag) if flag in range(1, 9) else 0
    for _ in range(k):
        img = img.transpose(Image.Transpose.ROTATE_270)
    for angle in angles:
        img = edit_maths.straighten(img, angle)
    left = 0 if bake_turns else k
    for _ in range(left):
        img = img.transpose(Image.Transpose.ROTATE_90)
    exif[0x0112] = 1
    dst.parent.mkdir(parents=True, exist_ok=True)
    extra: dict[str, Any] = {"quality": 100, "subsampling": 0} if fmt == "JPEG" else {}
    if fmt == "JPEG" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    img.save(dst, fmt, exif=exif.tobytes(), **extra)
    return _store.turn(1, left)


def _apply_one(ctx: RequestContext, pid: int, turned: bool, straight: bool) -> None:
    db = runtime.db()
    conn = db.connection()
    flag = int(_store.photo(conn, pid)["orientation"] or 1)
    edits = _store.active(conn, pid)
    angles = [float(e["params"].get("angle", 0)) for e in edits if straight and e["kind"] == "straighten"]
    _, root_id, rel = _draw._current_file(conn, pid)
    work_rel = storage.join_relative(WORK_FOLDER, f"{uuid.uuid4().hex}{Path(rel).suffix.lower()}")
    work = storage.resolve(db, root_id, work_rel)
    try:
        try:
            new_flag = _draw_file(storage.resolve(db, root_id, rel), work, flag, turned, angles)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"{Path(rel).name} could not be drawn",
                               {"reason": str(exc)}) from exc
        archive.run_add_revision(ctx, pid, root_id, work_rel, "apply_rotations")
    finally:
        work.unlink(missing_ok=True)
        for folder in (work.parent, work.parent.parent):      # the work folders, when empty
            try:
                folder.rmdir()
            except OSError:
                break
    kept = [e for e in edits if not (straight and e["kind"] == "straighten")]

    def record(c: sqlite3.Connection) -> None:
        if len(kept) != len(edits):
            c.execute("DELETE FROM PhotoEdits WHERE photo_id = ? AND kind = 'straighten'", (pid,))
        c.execute("UPDATE PhotoFields SET orientation = ? WHERE photo_id = ?", (new_flag, pid))
        audit_route.record_change(ctx, c, "photo", pid, APPLIED, {"orientation": flag, "edits": edits},
                                  {"orientation": new_flag, "edits": kept})
    db.write(record)
    _draw.forget()


def _run(job: JobHandle) -> dict[str, Any]:
    db = runtime.db()
    kinds = job.params["kinds"]
    done = job.checkpoint or {"targets": [list(t) for t in _targets(db.connection(), kinds, job.params["photo_ids"])],
                              "next": 0, "changed": 0, "failed": []}
    targets = done["targets"]
    while done["next"] < len(targets):
        pid, turned, straight = targets[done["next"]]
        try:
            _apply_one(job.ctx, pid, turned, straight)
            done["changed"] += 1
        except ServiceError as exc:
            failure: Failure = {"id": pid, "code": str(exc.code), "reason": exc.message}
            done["failed"].append(failure)
        done["next"] += 1
        job.progress(done["next"], len(targets))
        job.save_checkpoint(done)              # every photo: a resumed job never turns a file twice
        job.stop_if_asked()
    return {"changed": done["changed"], "failed": done["failed"]}


def register(runner: Any) -> None:
    runner.register(JOB_TYPE, _run, resumable=True)


def start_apply_rotations(ctx: RequestContext, kinds: list[RotationKind],
                          photo_ids: list[PhotoId] | None = None) -> JobId:
    k, ids = _check(kinds, photo_ids)
    register(runtime.jobs())
    return runtime.jobs().submit(ctx, JOB_TYPE, {"kinds": k, "photo_ids": ids})
