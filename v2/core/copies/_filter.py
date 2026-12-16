"""Step 3: the photo filter (Spec 3, Step 3), with today's checks in today's order.

Checks: name pattern, minimum file size, dimensions (minimum, then maximum),
small square, require EXIF. Width, height and camera come from the evidence read
at step 2 (MetadataEvidence); Pillow opens the file only when ExifTool gave no size.
Camera override: with camera_overrides_size on and an EXIF Make or Model, the
name, size, minimum dimension and small-square checks are skipped; a file the
override saved is logged as kept_by_camera. Videos always pass.
"""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from typing import Any

from PIL import Image

from core.contracts.context import RequestContext
from core.contracts.shapes import Failure, SessionId, StepProgress
from core.copies import _settings
from core.copies._common import INACTIVE_SQL, SOURCE_COLUMNS, fail_file, log_file, require_session, source_file
from core.db.connection import Database, utc_now

_EXIF_GROUPS = ("IFD0", "ExifIFD", "IFD1", "GPS", "InteropIFD")
_WANTED = ("Make", "Model", "ImageSize", "ImageWidth", "ImageHeight")


@dataclass
class _Facts:
    name: str
    size: int | None
    width: int | None
    height: int | None
    has_camera: bool
    has_exif: bool


def _int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _evidence(db: Database, ids: list[int]) -> dict[int, dict[str, Any]]:
    marks = ",".join("?" * len(ids))
    out: dict[int, dict[str, Any]] = {i: {"exif": False} for i in ids}
    for r in db.query(f"SELECT staging_id, tag_group, tag_name, value FROM MetadataEvidence "
                      f"WHERE staging_id IN ({marks}) AND origin = 'file' "
                      f"AND (tag_name IN ({','.join('?' * len(_WANTED))}) "
                      f"     OR tag_group IN ({','.join('?' * len(_EXIF_GROUPS))}))",
                      (*ids, *_WANTED, *_EXIF_GROUPS)):
        facts = out[r["staging_id"]]
        if r["tag_group"] in _EXIF_GROUPS:
            facts["exif"] = True
        if r["tag_name"] in _WANTED and r["value"] not in (None, ""):
            facts.setdefault(r["tag_name"], r["value"])
    return out


def _facts(row: sqlite3.Row, ev: dict[str, Any]) -> _Facts:
    width = height = None
    parts = str(ev.get("ImageSize", "")).replace("x", " ").split()
    if len(parts) == 2:
        width, height = _int(parts[0]), _int(parts[1])
    if width is None or height is None:
        width, height = _int(ev.get("ImageWidth")), _int(ev.get("ImageHeight"))
    if width is None or height is None:
        try:
            with Image.open(source_file(row)) as img:
                width, height = img.size
        except (OSError, ValueError):
            width = height = None
    size = row["file_size"]
    if size is None:
        size = os.path.getsize(source_file(row))
    camera = any(str(ev.get(k, "")).strip() for k in ("Make", "Model"))
    return _Facts(row["original_filename"], size, width, height, camera, bool(ev["exif"]))


def _check(f: _Facts, s: dict[str, Any], skip_overridable: bool) -> tuple[str, str] | None:
    """The first check the file fails as (code, words), or None when it passes."""
    if not skip_overridable:
        lower = f.name.lower()
        hit = next((p for p in s["excluded_name_patterns"] if p in lower), None)
        if hit:
            return "filename_pattern", f"File name '{f.name}' contains '{hit}'"
        if f.size is not None and f.size < s["min_file_size"]:
            return "file_size_too_small", f"File size {f.size:,} bytes is below {s['min_file_size']:,} bytes"
    if f.width is None or f.height is None:
        if skip_overridable:
            return None
        return "image_read_error", "The picture's size could not be read"
    if not skip_overridable and (f.width < s["min_width"] or f.height < s["min_height"]):
        return ("dimensions_out_of_range",
                f"Dimensions {f.width}x{f.height} are below {s['min_width']}x{s['min_height']}")
    if f.width > s["max_width"] or f.height > s["max_height"]:
        return ("dimensions_out_of_range",
                f"Dimensions {f.width}x{f.height} are above {s['max_width']}x{s['max_height']}")
    if not skip_overridable and f.width == f.height and f.width < s["smallest_square"]:
        return "small_square_icon", f"Small square {f.width}x{f.height}, likely an icon"
    if s["require_exif"] and not f.has_exif:
        return "missing_exif_data", "No EXIF camera data, and EXIF is required"
    return None


def run(ctx: RequestContext, db: Database, session_id: SessionId, limit: int) -> StepProgress:
    require_session(db, session_id)
    settings = dict(_settings.get_settings(db))
    rows = db.query(f"SELECT id, {SOURCE_COLUMNS}, original_filename, media_kind, file_size FROM ImportStaging "
                    f"WHERE session_id = ? AND step = 'read' AND status NOT IN {INACTIVE_SQL} "
                    f"ORDER BY id LIMIT ?", (session_id, limit))
    evidence = _evidence(db, [r["id"] for r in rows]) if rows else {}
    outcomes: list[tuple[sqlite3.Row, Any]] = []
    for r in rows:
        if r["media_kind"] == "video" or not settings["enabled"]:
            outcomes.append((r, None))
            continue
        try:
            f = _facts(r, evidence[r["id"]])
        except OSError as e:
            outcomes.append((r, e))
            continue
        override = settings["camera_overrides_size"] and f.has_camera
        failed = _check(f, settings, override)
        saved = override and failed is None and _check(f, settings, False) is not None
        outcomes.append((r, (f, failed, saved)))

    def write(conn: sqlite3.Connection) -> list[Failure]:
        failures: list[Failure] = []
        for r, outcome in outcomes:
            if isinstance(outcome, OSError):
                failures.append(fail_file(conn, r["id"], f"The file could not be read: {outcome}"))
                continue
            if outcome is not None:
                f, failed, saved = outcome
                details = f"W:{f.width or 0}xH:{f.height or 0}"
                if failed:
                    conn.execute("UPDATE ImportStaging SET status = 'Filtered', status_timestamp = ? WHERE id = ?",
                                 (utc_now(), r["id"]))
                    log_file(conn, session_id, r["source_path"], "skip_filtered", "skipped", file_size=f.size,
                             filter_reason=failed[0], filter_details=f"{failed[1]} ({details})")
                elif saved:
                    log_file(conn, session_id, r["source_path"], "kept_by_camera", "success", file_size=f.size,
                             filter_details=details)
            conn.execute("UPDATE ImportStaging SET step = 'filtered' WHERE id = ?", (r["id"],))
        return failures

    failures = db.write(write) if rows else []
    remaining = db.query_one(f"SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND step = 'read' "
                             f"AND status NOT IN {INACTIVE_SQL}", (session_id,))[0]
    return {"done": len(rows) - len(failures), "remaining": remaining, "failed": failures}
