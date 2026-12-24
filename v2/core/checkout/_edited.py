"""Edited pictures of a photo become its versions, never photos of their own (CC-093).

What: keep() makes each edited picture found for an archived photo its new version (a revision,
archive.run_add_revision with reason edited_version): Apple's edited copy IMG_E1234.* beside IMG_1234.*,
and the FullSizeRender kept inside a Mylio .myb. The original moves to the Prior Revision Archive,
byte for byte (both are kept; the edited one is shown). The iPhone's edits the app had drawn over the
original ("From iPhone" crop and straighten, and its turn) are in the edited picture, so they come off
the photo and it is left turned as the edited picture says; edits made in this app stay.
keep_session() does it for one import's photos, and also keeps an exported copy that came back edited in
another program (CC-080, "edited elsewhere") as its photo's new version at once, as approve_new_version does.
Why: the owner's rule: an edit is a revision of the same photo, never a separate photo or stack. Before,
the edited picture was only read for its edit and was lost once the source was cleared.
Outcome: a BatchResult. Safe to run again: an edited picture already in the archive is recognised by its
SHA-256 and changes nothing. A photo waiting for approval or in the delete vault is left for later (Find
edited versions, after approving). An edited picture that is already a photo of its own is reported,
never guessed at.
"""
from __future__ import annotations

import io
import logging
import os
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

from core.checkout import _common as c
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.contracts.shapes import BatchResult
from core.db.connection import Database
from core.shared import runtime, sidecars, storage
from core.shared.jobs import JobHandle

_log = logging.getLogger(__name__)

REASON = "edited_version"
JOB_TYPE = "find_edited_versions"
RENDER_LIMIT = 256 * 1024 * 1024
TMP_FOLDER = ".pyphoto-edited-version"
_CYCLE = [1, 6, 3, 8]


def _current(db: Database, pid: int) -> Any:
    return db.query_one("SELECT u.* FROM UniquePhotos u WHERE u.photo_id = ? AND NOT EXISTS (SELECT 1 FROM UniquePhotos "
                        "n WHERE n.revised_photo = u.file_hash) ORDER BY u.revision_timestamp DESC, u.rowid DESC LIMIT 1",
                        (pid,))


def _candidates(db: Database, pid: int) -> list[Any]:
    """The photo's edited pictures, newest import first: IMG_E files, then .myb bundles."""
    return db.query(
        "SELECT s.id, s.kind, s.source_path, s.sha256, s.root_id, s.relative_path FROM Sidecars s "
        "WHERE s.version_kind = 'original' AND s.link_strength != 'none' AND s.kind IN ('iphone_render', 'myb') "
        "AND (s.photo_id = ? OR s.staging_id IN (SELECT id FROM ImportStaging WHERE photo_id = ?)) "
        "ORDER BY s.staging_id DESC, s.kind = 'myb', s.id", (pid, pid))


def _place(db: Database, r: Any) -> Path:
    path = Path(r["source_path"])
    if r["root_id"] is not None and r["relative_path"]:
        try:
            here = storage.resolve(db, r["root_id"], r["relative_path"])
            path = here if here.is_file() else path
        except ServiceError:
            pass
    return path


def _picture(db: Database, r: Any) -> tuple[bytes, Path | None] | None:
    """The edited picture's bytes (and its own file when it is one), or None when it cannot be read now."""
    path = _place(db, r)
    try:
        if r["kind"] == "iphone_render":
            if not path.is_file() or sidecars.file_sha256(path)[0] != r["sha256"]:
                return None                       # gone, or not the file that was read at import
            return path.read_bytes(), path
        data = sidecars.read_part(path, "FullSizeRender", RENDER_LIMIT)
        return (data, None) if data else None
    except OSError:
        return None


def _flag(data: bytes) -> int:
    try:
        return int(Image.open(io.BytesIO(data)).getexif().get(274) or 1)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return 1


def _take_off_iphone(ctx: RequestContext, db: Database, pid: int, flag: int) -> None:
    """The edited picture holds the iPhone's crop, straighten and turn: they come off the photo, and it is
    turned as the edited picture's own flag says. Edits made in this app stay."""
    import core.edits.service as edits
    for r in db.query("SELECT id, params FROM PhotoEdits WHERE photo_id = ? AND state = 'active'", (pid,)):
        if '"source": "iphone"' in (r["params"] or "") or '"source":"iphone"' in (r["params"] or ""):
            edits.remove_edit(ctx, pid, r["id"])
    row = db.query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (pid,))
    now = int(row[0]) if row and row[0] else 1
    if now in _CYCLE and flag in _CYCLE:
        turns = (_CYCLE.index(flag) - _CYCLE.index(now)) % 4
        if turns:
            edits.update_orientation(ctx, [pid], turns)


def _one(ctx: RequestContext, db: Database, pid: int) -> bool:
    """True when the photo got a new version. ItemFailed when it cannot be done cleanly."""
    import core.archive.service as archive
    cur = _current(db, pid)
    if cur is None:
        raise c.ItemFailed(ErrorCode.NOT_FOUND, "not in the archive")
    if db.query_one("SELECT 1 FROM DeletedFiles WHERE photo_id = ? AND COALESCE(is_restored, 0) = 0", (pid,)):
        raise c.ItemFailed(ErrorCode.CONFLICT, "in the delete vault")
    for r in _candidates(db, pid):
        got = _picture(db, r)
        if got is None:
            continue
        data, own_file = got
        sha = sidecars.bytes_sha256(data)
        known = db.query_one("SELECT photo_id FROM UniquePhotos WHERE file_hash = ?", (sha,))
        if known is not None:
            if known[0] == pid:
                return False                      # already one of its versions: nothing to do
            raise c.ItemFailed(ErrorCode.CONFLICT, f"its edited picture is already photo {known[0]} of its own; "
                                                   "nothing was changed")
        flag = _flag(data)
        tmp: Path | None = None
        try:
            if own_file is not None and r["root_id"] is not None and r["relative_path"] \
                    and _place(db, r) == own_file and own_file.is_file():
                root_id, rel = r["root_id"], r["relative_path"]
            else:                                 # inside a .myb: written beside the archive file for the copy-in
                root_id = cur["root_id"]
                rel = storage.join_relative(TMP_FOLDER, f"{uuid.uuid4().hex}.jpg")
                tmp = storage.resolve(db, root_id, rel)
                tmp.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(data)
            archive.run_add_revision(ctx, pid, root_id, rel, REASON)  # type: ignore[arg-type]
        except ServiceError as e:
            raise c.ItemFailed(e.code, f"the edited picture could not be kept: {e.message}") from e
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
                try:
                    os.rmdir(tmp.parent)
                except OSError:
                    pass
        try:
            _take_off_iphone(ctx, db, pid, flag)
        except ServiceError as e:
            raise c.ItemFailed(e.code, f"the edited picture is in, but the iPhone's edits could not be taken off: "
                                       f"{e.message}") from e
        return True
    return False


def keep(ctx: RequestContext, photo_ids: list[int]) -> BatchResult:
    db = runtime.db()
    changed, failed = 0, []
    for pid in dict.fromkeys(photo_ids):
        try:
            if _one(ctx, db, pid):
                changed += 1
        except c.ItemFailed as err:
            failed.append(err.failure(pid))
    return {"changed": changed, "failed": failed}  # type: ignore[typeddict-item]


def _waiting_ok(db: Database, pid: int) -> bool:
    """Archived (not waiting for approval)."""
    return db.query_one("SELECT 1 FROM UniquePhotos WHERE photo_id = ? LIMIT 1", (pid,)) is not None


def keep_session(ctx: RequestContext, session_id: Any) -> BatchResult:
    import core.copies.service as copies
    from core.checkout import _returned
    db = runtime.db()
    if not isinstance(session_id, str) or db.query_one("SELECT 1 FROM ImportSession WHERE session_id = ?",
                                                       (session_id,)) is None:
        raise ServiceError(ErrorCode.NOT_FOUND, "no such import session", {"kind": "import session"})
    ids = [r[0] for r in db.query(
        "SELECT DISTINCT s.photo_id FROM ImportStaging s WHERE s.session_id = ? AND s.photo_id IS NOT NULL "
        "AND s.media_kind = 'photo' AND EXISTS (SELECT 1 FROM Sidecars c WHERE c.staging_id = s.id "
        "AND c.kind IN ('iphone_render', 'myb') AND c.link_strength != 'none') ORDER BY s.photo_id", (session_id,))]
    out = keep(ctx, [p for p in ids if _waiting_ok(db, p)])
    files = [r[0] for r in db.query("SELECT id FROM ImportStaging WHERE session_id = ? AND photo_id IS NOT NULL",
                                    (session_id,))]
    edited = [e["file_id"] for e in copies.run_find_exported_copies(ctx, files) if e["kind"] == "edited_elsewhere"]
    if edited:
        back = _returned.approve(ctx, edited)
        out["changed"] += back["changed"]
        out["failed"] += back["failed"]
    return out


def run(job: JobHandle) -> dict[str, Any]:
    """Find edited versions (Utilities): every archived photo with an edited picture not yet kept."""
    db = runtime.db()
    ids = [r[0] for r in db.query(
        "SELECT DISTINCT COALESCE(c.photo_id, s.photo_id) FROM Sidecars c LEFT JOIN ImportStaging s ON s.id = c.staging_id "
        "WHERE c.kind IN ('iphone_render', 'myb') AND c.link_strength != 'none' "
        "AND COALESCE(c.photo_id, s.photo_id) IS NOT NULL ORDER BY 1")]
    ids = [p for p in ids if _waiting_ok(db, p)]
    changed, failed = 0, []
    for i in range(0, len(ids), 50):
        r = keep(job.ctx, ids[i:i + 50])
        changed += r["changed"]
        failed += r["failed"]
        job.progress(min(i + 50, len(ids)), len(ids), "Finding edited versions")
        if job.should_stop():
            break
    return {"changed": changed, "failed": failed}


def start(ctx: RequestContext) -> int:
    return runtime.jobs().submit(ctx, JOB_TYPE, {})
