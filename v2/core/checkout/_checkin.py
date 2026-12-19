"""Check-in: read each checked-out copy back, compare it field by field, and approve or reject.

Each copy is read from where it was written (root + relative path) with the sidecars that
went out with it, and compared with what went out (the check-out's audit entry):
- image and sidecars byte for byte the same: Returned unchanged
- the picture itself changed (decoded pixels differ): pixels_changed, In review; approving
  it files the copy as a new revision (archive.run_add_revision, reason check_in). When the copy
  went out drawn with the photo's edits (CC-029), those edits are taken off the photo (they are
  in its new file) and its turn is set so it shows as it did, plus any turn made since
- the archive picture was replaced while the copy was out: conflict, In review
- Date, Keywords, Rating or Place changed: metadata_changed. A new value that disagrees
  with an approved archive value is a conflict. With a conflict, or with Review before
  archive on, it waits In review; otherwise each change goes in through its owner's
  call (C11 dates, C10 rating and tags, L3 places) and the check-out is Accepted.
- anything else changed (edit settings): edit_settings_only, Accepted.
Every sidecar that came back different is kept as a new Sidecars version (checked_in).
A copy that is clearly another picture (its document ID and pixels both differ) is not
checked in: it fails with EXTERNAL_FAILED, and a folder of such files is an import.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from core.checkout import _common as c
from core.checkout import _fields
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.contracts.shapes import BatchResult
from core.db.connection import Database, utc_now
from core.shared import audit_route, exiftool, features, runtime, sidecars, storage
from core.shared.jobs import JobHandle

JOB_TYPE = "check_in"
PICTURE = "Picture"


def start(ctx: RequestContext, check_out_ids: Any) -> int:
    ids = c.check_ids(check_out_ids, "check_out_ids")
    return runtime.jobs().submit(ctx, JOB_TYPE, {"check_out_ids": ids})


def run(h: JobHandle) -> dict[str, Any]:
    db = runtime.db()
    ids = h.params["check_out_ids"]
    cp = h.checkpoint or {"i": 0, "changed": 0, "failed": []}
    while cp["i"] < len(ids):
        if h.should_stop():
            h.save_checkpoint(cp)
            break
        cid = ids[cp["i"]]
        try:
            _check_in(h.ctx, db, cid)
            cp["changed"] += 1
        except c.ItemFailed as e:
            cp["failed"].append(e.failure(cid))
        cp["i"] += 1
        if cp["i"] % 25 == 0:
            h.save_checkpoint(cp)
        h.progress(cp["i"], len(ids))
    return {"changed": cp["changed"], "failed": cp["failed"]}


def _row(db: Database, cid: int) -> sqlite3.Row:
    row = db.query_one("SELECT * FROM CheckOuts WHERE id = ?", (cid,))
    if row is None:
        raise c.ItemFailed(ErrorCode.NOT_FOUND, "check-out not found")
    return row


def _sidecars_out(out: dict[str, Any] | None, image: Path) -> list[dict[str, Any]]:
    """The sidecars that went out with the copy; without a record, an .xmp beside it."""
    if out is not None:
        return list(out.get("sidecars") or [])
    names = {f"{image.stem}.xmp", f"{image.name}.xmp"}
    return [{"name": n, "kind": "xmp", "sha256": None} for n in sorted(names) if (image.parent / n).is_file()]


def _check_in(ctx: RequestContext, db: Database, cid: int) -> None:
    co = _row(db, cid)
    if co["status"] != "Out":
        raise c.ItemFailed(ErrorCode.CONFLICT, "it is not checked out")
    pid = co["photo_id"]
    image = c.resolve(db, co["root_id"], co["relative_path"])
    out = c.record(db, pid, "check_out", cid)
    try:
        returned_sha = c.sha256_file(image)
        sides = []
        for s in _sidecars_out(out, image):
            path = image.parent / s["name"]
            sides.append((s, path, sidecars.absorb(path, s["kind"]) if path.is_file() else None))
    except OSError as e:
        raise c.ItemFailed(ErrorCode.EXTERNAL_FAILED, f"the copy cannot be read: {e.strerror or e}") from e
    same_sidecars = all(m is not None and m.sha256 == s["sha256"] for s, _, m in sides)
    if returned_sha == co["checksum_out"] and same_sidecars:
        _finish(ctx, db, co, "Returned unchanged", {"outcome": "unchanged", "changes": []}, [])
        return
    xmps = [path for s, path, m in sides if s["kind"] == "xmp" and m is not None]
    try:
        tags = exiftool.read_tags([image, *xmps])
    except ServiceError as e:
        raise c.ItemFailed(ErrorCode.EXTERNAL_FAILED, f"the copy cannot be read: {e.message}") from e
    pixels_changed = returned_sha != co["checksum_out"] and c.pixel_hash(image) != _pixels_out(db, co, out)
    returned_id = _fields.document_id(tags)
    sent_id = out.get("document_id") if out else None
    if pixels_changed and sent_id and returned_id and returned_id != sent_id:
        raise c.ItemFailed(ErrorCode.EXTERNAL_FAILED, "the file there is another picture now; import it instead")
    approved = _fields.approved(db, pid)
    sent = out["fields"] if out else _fields.compared(approved)
    changes = diff(sent, _fields.read(tags), approved)
    if pixels_changed:
        changes.append({"field": PICTURE, "old": "as checked out", "new": "edited", "conflict": False})
    archive_changed = c.picture_changed_since(db, pid, co["file_hash"])
    if archive_changed:
        changes.append({"field": PICTURE, "old": "as checked out", "new": "changed in the archive while checked out",
                        "conflict": True})
    metadata = [ch for ch in changes if ch["field"] != PICTURE]
    outcome = ("conflict" if archive_changed else "pixels_changed" if pixels_changed
               else "metadata_changed" if metadata else "edit_settings_only")
    status = "Accepted" if outcome == "edit_settings_only" else "In review"
    if outcome == "metadata_changed" and not any(ch["conflict"] for ch in changes) \
            and not features.is_on(db, "review_before_archive"):
        try:
            apply(ctx, pid, metadata)
            status = "Accepted"
        except c.ItemFailed:
            status = "In review"          # what could not go in waits for the operator
    returned = [(s, m) for s, _, m in sides if m is not None and m.sha256 != s.get("sha256")]
    _finish(ctx, db, co, status, {"outcome": outcome, "changes": changes, "pixels_changed": pixels_changed,
                                  "returned_checksum": returned_sha}, returned)


def _pixels_out(db: Database, co: sqlite3.Row, out: dict[str, Any] | None) -> str | None:
    if out is not None:
        return out.get("pixels")
    row = c.current_file(db, co["photo_id"])    # no record: the archive file, if it is still the one exported
    if row is None or row["file_hash"] != co["file_hash"]:
        return None
    try:
        return c.pixel_hash(c.resolve(db, row["root_id"], row["relative_path"]))
    except c.ItemFailed:
        return None


def diff(sent: dict[str, Any], back: dict[str, Any], approved: dict[str, Any]) -> list[dict[str, Any]]:
    """Field by field: what changed between what went out and what came back; a new value that
    disagrees with an approved archive value is a conflict (for keywords: one taken away)."""
    out = []
    for f in _fields.FIELDS:
        old, new, now = sent.get(f), back.get(f), approved.get(f)
        if old == new:
            continue
        if f == "Keywords":
            conflict = bool(_fields.split(now) - _fields.split(new))
        else:
            conflict = now is not None and now != new
        out.append({"field": f, "old": old, "new": new, "conflict": conflict})
    return out


def apply(ctx: RequestContext, pid: int, changes: list[dict[str, Any]]) -> None:
    """Each change becomes the archive's value through its owner's call. ItemFailed on the first refusal."""
    import core.places.service as places
    import core.ratings.service as ratings
    import core.review.service as review
    for ch in changes:
        f, old, new = ch["field"], ch["old"], ch["new"]
        if f == "Date" and new:
            precision = ("year", "month", "day")[min(new.count("-"), 2)]
            _ok(review.set_taken_date, ctx, [pid], date={"value": new, "precision": precision})
        elif f == "Rating":
            _ok(ratings.set_rating, ctx, [pid], int(new or 0))
        elif f == "Keywords":
            added = sorted(_fields.split(new) - _fields.split(old))
            gone = sorted(_fields.split(old) - _fields.split(new))
            if added:
                _ok(ratings.add_tags, ctx, [pid], added)
            if gone:
                _ok(ratings.remove_tags, ctx, [pid], gone)
        elif f == "Place" and new:
            lat, lon = _fields.parse_place(new)
            _ok(places.set_photo_place, ctx, [pid], {"how": "drag", "latitude": lat, "longitude": lon})


def _ok(fn: Any, *args: Any, **kwargs: Any) -> None:
    try:
        result: BatchResult = fn(*args, **kwargs)
    except ServiceError as e:
        raise c.ItemFailed(e.code, e.message) from e
    if result["failed"]:
        f = result["failed"][0]
        raise c.ItemFailed(ErrorCode(f["code"]), f.get("reason") or "the change was refused")


def _finish(ctx: RequestContext, db: Database, co: sqlite3.Row, status: str, result: dict[str, Any],
            returned: list[tuple[dict[str, Any], sidecars.Absorbed]]) -> None:
    now = utc_now()

    def write(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE CheckOuts SET status = ?, checked_in_timestamp = ? WHERE id = ?", (status, now, co["id"]))
        for s, a in returned:                     # absorbed like any sidecar (CC-058)
            conn.execute("INSERT INTO Sidecars (photo_id, source_path, kind, link_strength, version_kind, content, "
                         "sha256, size, read_timestamp, dropped) "
                         "VALUES (?, ?, ?, 'locked', 'checked_in', ?, ?, ?, ?, ?)",
                         (co["photo_id"], s["name"], s["kind"], a.content, a.sha256, a.size, now, a.dropped))
        audit_route.record_change(ctx, conn, "photo", co["photo_id"], "check_in", None,
                                  {"check_out_id": co["id"], "status": status, **result})

    db.write(write)


# -- approve and reject ---------------------------------------------------------------------

def decide(ctx: RequestContext, check_out_ids: Any, approve: bool) -> BatchResult:
    ids = c.check_ids(check_out_ids, "check_out_ids")
    db = runtime.db()
    changed, failed = 0, []
    for cid in ids:
        try:
            co = _row(db, cid)
            if co["status"] != "In review":
                raise c.ItemFailed(ErrorCode.CONFLICT, "it is not waiting in review")
            rec = c.record(db, co["photo_id"], "check_in", cid) or {}
            if approve:
                if rec.get("pixels_changed"):
                    _add_revision(ctx, co)
                    _take_off_drawn(ctx, db, co)
                apply(ctx, co["photo_id"], [ch for ch in rec.get("changes", []) if ch["field"] != PICTURE])
            _set_status(ctx, db, co, "Accepted" if approve else "Returned changed")
            changed += 1
        except c.ItemFailed as e:
            failed.append(e.failure(cid))
    return {"changed": changed, "failed": failed}  # type: ignore[typeddict-item]


def _add_revision(ctx: RequestContext, co: sqlite3.Row) -> None:
    """The edited copy becomes the photo's new archive file; the old one goes to the Prior Revision Archive."""
    import core.archive.service as archive
    try:
        archive.run_add_revision(ctx, co["photo_id"], co["root_id"], co["relative_path"], "check_in")
    except ServiceError as e:
        raise c.ItemFailed(e.code, e.message) from e


_CYCLE = [1, 6, 3, 8]                  # the orientation flag after each clockwise quarter turn from 1


def _take_off_drawn(ctx: RequestContext, db: Database, co: sqlite3.Row) -> None:
    """After an edited copy came back as the new file: remove the edits drawn into it, and turn the
    photo so its new file (upright, flag 1) shows with only the turns made since it went out."""
    take_off_drawn(ctx, db, co["photo_id"], c.record(db, co["photo_id"], "check_out", co["id"]) or {})


def take_off_drawn(ctx: RequestContext, db: Database, pid: int, out: dict[str, Any]) -> None:
    """The same for any copy the app drew (out: {edits_drawn, orientation_drawn}, as recorded when it was
    written; also an exported copy kept as a new version, CC-080)."""
    import core.edits.service as edits
    if "edits_drawn" not in out:
        return
    try:
        active = {r[0] for r in db.query("SELECT id FROM PhotoEdits WHERE photo_id = ? AND state = 'active'", (pid,))}
        for edit_id in out["edits_drawn"]:
            if edit_id in active:
                edits.remove_edit(ctx, pid, edit_id)
        row = db.query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (pid,))
        now, sent = (int(row[0]) if row and row[0] else 1), int(out.get("orientation_drawn") or 1)
        if now in _CYCLE and sent in _CYCLE:
            since = (_CYCLE.index(now) - _CYCLE.index(sent)) % 4
            turns = (since - _CYCLE.index(now)) % 4
            if turns:
                edits.update_orientation(ctx, [pid], turns)
    except ServiceError as e:
        raise c.ItemFailed(e.code, f"the new file is in, but its edits could not be taken off: {e.message}") from e


def _set_status(ctx: RequestContext, db: Database, co: sqlite3.Row, status: str) -> None:
    def write(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE CheckOuts SET status = ? WHERE id = ?", (status, co["id"]))
        audit_route.record_change(ctx, conn, "photo", co["photo_id"], "check_out_status",
                                  {"check_out_id": co["id"], "status": co["status"]},
                                  {"check_out_id": co["id"], "status": status})

    db.write(write)
