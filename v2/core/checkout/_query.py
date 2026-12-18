"""Check-outs, their changes and the export log, newest first, paged by ID (keyset cursors)."""
from __future__ import annotations

import json
import os
import sqlite3
from typing import Any

from core.checkout import _common as c
from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.shared import runtime, storage


def _before(cursor: str | None) -> int | None:
    pos = decode_cursor(cursor)
    if pos is None:
        return None
    if not isinstance(pos.get("before"), int):
        raise invalid("cursor", "the page cursor is not valid")
    return int(pos["before"])


def _keyset(table: str, where: list[str], args: list[Any], cursor: str | None,
            page_size: int | None) -> tuple[list[sqlite3.Row], str, int]:
    size = check_page_size(page_size)
    before = _before(cursor)
    db = runtime.db()
    cond = " AND ".join(where) or "1"
    total = db.query_one(f"SELECT COUNT(*) FROM {table} WHERE {cond}", args)[0]
    page_cond = cond + (" AND id < ?" if before is not None else "")
    rows = db.query(f"SELECT * FROM {table} WHERE {page_cond} ORDER BY id DESC LIMIT ?",
                    [*args, *([before] if before is not None else []), size + 1])
    nxt = encode_cursor({"before": rows[size - 1]["id"]}) if len(rows) > size else ""
    return rows[:size], nxt, int(total)


def _summary(ctx: RequestContext, pid: int, file_name: str, file_hash: str) -> dict[str, Any]:
    import core.filters.service as filters
    try:
        return dict(filters.get_photo(ctx, pid)["summary"])
    except ServiceError:              # a photo since deleted: enough for a list row
        return {"photo_id": pid, "file_name": file_name, "media_kind": "photo", "taken": None, "rating": 0,
                "colour_label": None, "favourite": False, "red_x": False, "review_status": None, "date_level": None,
                "stage": "archived", "thumbnail_version": 1, "file_hash": file_hash}


def _outcome(row: sqlite3.Row, rec: dict[str, Any] | None) -> str | None:
    if row["status"] == "Out":
        return None
    if rec is not None:
        return rec.get("outcome")
    return "unchanged" if row["status"] == "Returned unchanged" else None


def _shape(ctx: RequestContext, row: sqlite3.Row) -> dict[str, Any]:
    db = runtime.db()
    rec = c.record(db, row["photo_id"], "check_in", row["id"]) if row["status"] != "Out" else None
    changes = (rec or {}).get("changes", [])
    return {"check_out_id": row["id"], "photo": _summary(ctx, row["photo_id"], row["relative_path"], row["file_hash"]),
            "status": row["status"], "mode": row["export_mode"], "checked_out": row["checked_out_timestamp"],
            "checked_in": row["checked_in_timestamp"], "destination_name": c.root_name(db, row["root_id"]),
            "outcome": _outcome(row, rec), "changes": len(changes),
            "has_conflict": any(ch.get("conflict") for ch in changes)}


CHECKED_OUT_BATCH = 500


def check_photo_ids(photo_ids: Any) -> list[int]:
    """The photo IDs in normal form (each once, in order), or INVALID_INPUT."""
    if not isinstance(photo_ids, list) or any(not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise invalid("photo_ids", "a list of photo IDs is needed")
    if len(photo_ids) > CHECKED_OUT_BATCH:
        raise invalid("photo_ids", f"at most {CHECKED_OUT_BATCH} photos at a time")
    return list(dict.fromkeys(photo_ids))


def list_checked_out(ctx: RequestContext, photo_ids: Any) -> list[int]:
    """The photos among photo_ids with a check-out still Out (CC-060)."""
    ids = check_photo_ids(photo_ids)
    out = {r[0] for r in runtime.db().query(
        "SELECT DISTINCT photo_id FROM CheckOuts WHERE status = 'Out' AND photo_id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),))}
    return [i for i in ids if i in out]


def list_check_outs(ctx: RequestContext, status: Any, photo_id: Any, cursor: str | None,
                    page_size: int | None) -> dict[str, Any]:
    if status is not None and status not in c.STATUSES:
        raise invalid("status", "unknown check-out status")
    where, args = [], []
    if status is not None:
        where.append("status = ?"); args.append(status)
    if photo_id is not None:
        where.append("photo_id = ?"); args.append(photo_id)
    rows, nxt, total = _keyset("CheckOuts", where, args, cursor, page_size)
    return {"items": [_shape(ctx, r) for r in rows], "next_cursor": nxt, "total": total}


def _get(check_out_id: int) -> sqlite3.Row:
    row = runtime.db().query_one("SELECT * FROM CheckOuts WHERE id = ?", (check_out_id,))
    if row is None:
        raise not_found("check-out", check_out_id)
    return row


def get_check_out(ctx: RequestContext, check_out_id: int) -> dict[str, Any]:
    return _shape(ctx, _get(check_out_id))


def list_check_in_changes(ctx: RequestContext, check_out_id: int, cursor: str | None,
                          page_size: int | None) -> dict[str, Any]:
    row = _get(check_out_id)
    size = check_page_size(page_size)
    pos = decode_cursor(cursor) or {}
    start = pos.get("i", 0)
    if not isinstance(start, int) or start < 0:
        raise invalid("cursor", "the page cursor is not valid")
    rec = c.record(runtime.db(), row["photo_id"], "check_in", check_out_id) or {}
    items = [{"field": ch["field"], "old": ch["old"], "new": ch["new"], "conflict": bool(ch["conflict"])}
             for ch in rec.get("changes", [])]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": items[start:start + size], "next_cursor": nxt, "total": len(items)}


def get_last_export(ctx: RequestContext) -> dict[str, Any] | None:
    """The newest export (CC-061): its folder by name and on this computer, and how many photos it wrote."""
    db = runtime.db()
    last = db.query_one("SELECT id, timestamp, job_id, destination_root_id FROM ExportLog ORDER BY id DESC LIMIT 1")
    if last is None:
        return None
    photos = 1
    if last["job_id"] is not None:
        photos = int(db.query_one("SELECT COUNT(DISTINCT photo_id) FROM ExportLog WHERE job_id = ?",
                                  (last["job_id"],))[0])
    folder: str | None = None
    if last["destination_root_id"] is not None:
        try:
            folder = str(storage.root_location(db, last["destination_root_id"]))
        except ServiceError:              # a root this computer does not know
            folder = None
    return {"exported": last["timestamp"], "destination_name": c.root_name(db, last["destination_root_id"]),
            "photos": photos, "folder": folder, "exists": bool(folder) and os.path.isdir(folder or "")}


def list_export_log(ctx: RequestContext, photo_id: Any, cursor: str | None, page_size: int | None) -> dict[str, Any]:
    where, args = ([], []) if photo_id is None else (["photo_id = ?"], [photo_id])
    rows, nxt, total = _keyset("ExportLog", where, args, cursor, page_size)
    db = runtime.db()
    items = [{"export_id": r["id"], "photo_id": r["photo_id"], "exported": r["timestamp"], "job_id": r["job_id"],
              "destination_name": c.root_name(db, r["destination_root_id"]), "mode": r["export_mode"],
              "sidecar_format": r["sidecar_format"], "file_hash": r["file_hash"]} for r in rows]
    return {"items": items, "next_cursor": nxt, "total": total}
