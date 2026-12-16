"""The Apply rotations utility: what it would write, and its job.

What: the photos with stored quarter turns (an orientation flag other than the
one imported) or an active straighten instruction, and a job that writes them
into the files.
Why/Outcome: see service.py.

For now the job only writes the orientation flag: C5 has no call yet that keeps
the prior file in the Prior Revision Archive and files a new revision (turned
or straightened pixels), and this module may not write archive files itself.
Quarter turns are queued for the write job (C6), which writes the flag into
each file losslessly, and stay on the photo (its pixels are not turned).
Straightenings cannot be written yet: each is returned in failed with
PRECONDITION_FAILED and stays an instruction.
"""
from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any

import core.filewriter.service as filewriter
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode
from core.contracts.shapes import JobId, PhotoId, PhotoSummary
from core.edits import _rules, _store
from core.shared import runtime
from core.shared.jobs import JobHandle

if TYPE_CHECKING:  # service.py imports this module
    from core.edits.service import RotationKind, RotationPreview

JOB_TYPE = "apply_rotations"
BATCH = 100
SAMPLE = 20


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
            _store.turns_between(_store.imported_orientation(conn, pid, flag), flag) != 0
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


def _run(job: JobHandle) -> dict[str, Any]:
    db = runtime.db()
    kinds = job.params["kinds"]
    done = job.checkpoint or {"targets": [list(t) for t in _targets(db.connection(), kinds, job.params["photo_ids"])],
                              "next": 0, "changed": 0, "failed": []}
    targets = done["targets"]
    while done["next"] < len(targets):
        chunk = targets[done["next"]:done["next"] + BATCH]
        turned = [pid for pid, t, _ in chunk if t]
        if turned:
            r = filewriter.run_queue_writes(job.ctx, turned, ["orientation"])
            done["failed"] += r["failed"]
            done["changed"] += r["changed"]
        done["failed"] += [{"id": pid, "code": str(ErrorCode.PRECONDITION_FAILED),
                            "reason": "a straightened file cannot be saved yet (no prior-revision call in C5)"}
                           for pid, _, s in chunk if s]
        done["next"] += len(chunk)
        job.progress(done["next"], len(targets))
        job.save_checkpoint(done)
        job.stop_if_asked()
    return {"changed": done["changed"], "failed": done["failed"]}


def register(runner: Any) -> None:
    runner.register(JOB_TYPE, _run, resumable=True)


def start_apply_rotations(ctx: RequestContext, kinds: list[RotationKind],
                          photo_ids: list[PhotoId] | None = None) -> JobId:
    k, ids = _check(kinds, photo_ids)
    register(runtime.jobs())
    return runtime.jobs().submit(ctx, JOB_TYPE, {"kinds": k, "photo_ids": ids})
