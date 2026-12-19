"""An exported copy that came back through an import, edited in another program (CC-080).

What: approve() keeps such a file as a new version of the photo its birth certificate names, by the
check-in revision path: archive.run_add_revision (reason check_in) puts it in as the photo's file, and
the edits drawn into the copy when it was exported come off the photo, its turn left as it was shown
(as _checkin does for a checked-out copy). What was drawn is the export's 'export_drawn' audit entry;
the export is the photo's ExportLog row written at the certificate's export time.
Why: a copy edited elsewhere is neither a new photo nor a copy to drop; the operator decides, in Import
history or the Copies view ("Keep as a new version of this photo").
Outcome: a BatchResult; the import's file is only read.
"""
from __future__ import annotations

import json
from typing import Any

from core.checkout import _common as c
from core.checkout._checkin import take_off_drawn
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.contracts.shapes import BatchResult
from core.db.connection import Database
from core.shared import runtime


def _drawn(db: Database, pid: int, exported: str | None) -> dict[str, Any]:
    """What the export at this time drew into the copy: {edits_drawn, orientation_drawn}, or {}."""
    if not exported:
        return {}
    row = db.query_one("SELECT id FROM ExportLog WHERE photo_id = ? AND timestamp = ? ORDER BY id DESC LIMIT 1",
                       (pid, exported))
    if row is None:
        return {}
    rec = db.query_one("SELECT new_value FROM ChangeLog WHERE target_type = 'photo' AND target_id = ? "
                       "AND field = 'export_drawn' AND json_extract(new_value, '$.export_id') = ? "
                       "ORDER BY id DESC LIMIT 1", (str(pid), row["id"]))
    value = json.loads(rec[0]) if rec and rec[0] else {}
    return value if isinstance(value, dict) else {}


def approve(ctx: RequestContext, file_ids: Any) -> BatchResult:
    import core.archive.service as archive
    import core.copies.service as copies
    ids = c.check_ids(file_ids, "file_ids")
    db = runtime.db()
    found = {e["file_id"]: e for e in copies.run_find_exported_copies(ctx, ids)}
    changed, failed = 0, []
    for fid in ids:
        try:
            row = db.query_one("SELECT source_root_id, source_relative_path FROM ImportStaging WHERE id = ?", (fid,))
            if row is None:
                raise c.ItemFailed(ErrorCode.NOT_FOUND, "no such import file")
            e = found.get(fid)
            if e is None or e["kind"] != "edited_elsewhere":
                raise c.ItemFailed(ErrorCode.CONFLICT, "already the photo's file" if e and e["kind"] == "new_version"
                                   else "not an exported copy edited in another program")
            if row["source_root_id"] is None or not row["source_relative_path"]:
                raise c.ItemFailed(ErrorCode.EXTERNAL_FAILED, "the file can no longer be read")
            pid = e["photo_id"]
            drawn = _drawn(db, pid, e["exported"])
            try:
                archive.run_add_revision(ctx, pid, row["source_root_id"], row["source_relative_path"], "check_in")
            except ServiceError as err:
                code = ErrorCode.EXTERNAL_FAILED if err.code is ErrorCode.NOT_FOUND else err.code
                raise c.ItemFailed(code, err.message) from err
            take_off_drawn(ctx, db, pid, drawn)
            changed += 1
        except c.ItemFailed as err:
            failed.append(err.failure(fid))
    return {"changed": changed, "failed": failed}  # type: ignore[typeddict-item]
