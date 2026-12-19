"""The Copies view and the Similar shots view, read from the database.

A copy group is every ImportStaging row with one photo_id. "Already in the archive"
means a UniquePhotos row of the photo was filed by another import (or migrated):
for one import, by an import other than it; across the archive, by an import other
than one of the copies' own.
"""
from __future__ import annotations

import posixpath
import sqlite3
from typing import TYPE_CHECKING, Any

from core.contracts.errors import invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page, PhotoId, SessionId
from core.copies import _exported
from core.copies._common import require_session
from core.db.connection import Database
from core.shared import features

if TYPE_CHECKING:
    from core.copies.service import CopyGroup, CopyMember, SimilarShotGroup

_WHY = {"best_own_date": "Kept: its own date is the best", "most_metadata": "Kept: it has the most metadata",
        "only_copy": "The only copy", "operator": "Kept by the operator"}

_IN_ARCHIVE_FOR_SESSION = ("EXISTS (SELECT 1 FROM UniquePhotos u WHERE u.photo_id = g.photo_id "
                           "AND (u.import_session_id IS NULL OR u.import_session_id <> :sid))")
_IN_ARCHIVE_ANYWHERE = ("EXISTS (SELECT 1 FROM UniquePhotos u JOIN ImportStaging m ON m.photo_id = u.photo_id "
                        "WHERE u.photo_id = g.photo_id "
                        "AND (u.import_session_id IS NULL OR m.session_id <> u.import_session_id))")


def _after(cursor: str | None, key: str) -> int:
    value = (decode_cursor(cursor) or {}).get(key, 0)
    if not isinstance(value, int) or isinstance(value, bool):
        raise invalid("cursor", "the page cursor is not valid")
    return value


def _members(db: Database, photo_id: int) -> list[sqlite3.Row]:
    return db.query("SELECT id, session_id, source_path, original_filename, file_size, file_hash, status, "
                    "is_kept, keep_reason, own_date_score FROM ImportStaging WHERE photo_id = ? "
                    "ORDER BY is_kept DESC, id", (photo_id,))


def _group(db: Database, photo_id: int, in_archive: bool) -> CopyGroup:
    rows = _members(db, photo_id)
    kept = rows[0] if rows and rows[0]["is_kept"] else None
    reason = (kept["keep_reason"] if len(rows) > 1 else "only_copy") if kept else None
    why = _WHY.get(reason or "", "The copy in the archive was kept")
    others = [r["own_date_score"] for r in rows[1:] if r["own_date_score"] is not None]
    if reason == "best_own_date" and kept["own_date_score"] is not None and others:  # type: ignore[index]
        why += f" ({kept['own_date_score']} against {max(others)})"  # type: ignore[index]
    if kept is not None:
        same = {kept["file_hash"]}
    else:
        same = {r[0] for r in db.query("SELECT file_hash FROM UniquePhotos WHERE photo_id = ?", (photo_id,))}
    exported = _exported.find(db.connection(), [r["id"] for r in rows])
    members: list[CopyMember] = [{
        "file_id": r["id"], "session_id": r["session_id"], "file_name": r["original_filename"],
        "original_folder": posixpath.dirname(r["source_path"].replace("\\", "/")), "file_size": r["file_size"],
        "status": r["status"], "is_kept": bool(r["is_kept"]),
        "keep_reason": r["keep_reason"] if r["is_kept"] else None, "own_date_score": r["own_date_score"],
        "same_file": r["file_hash"] is not None and r["file_hash"] in same,
        "exported": exported[r["id"]]["kind"] if r["id"] in exported else None} for r in rows]
    return {"photo_id": photo_id, "kept_file_id": kept["id"] if kept else None, "keep_reason": reason,
            "why": why, "already_in_archive": in_archive, "copy_count": len(members), "members": members}


def list_copy_groups(db: Database, session_id: SessionId | None, already_in_archive: bool | None,
                     cursor: str | None, page_size: int | None) -> Page[CopyGroup]:
    size = check_page_size(page_size)
    after = _after(cursor, "p")
    params: dict[str, Any] = {"sid": session_id, "after": after}
    where = ""
    if session_id is not None:
        require_session(db, session_id)
        where = "WHERE photo_id IN (SELECT photo_id FROM ImportStaging WHERE session_id = :sid)"
    arch = _IN_ARCHIVE_FOR_SESSION if session_id is not None else _IN_ARCHIVE_ANYWHERE
    picked = "" if already_in_archive is None else "AND arch = :want"
    params["want"] = int(bool(already_in_archive))
    base = (f"WITH g AS (SELECT photo_id, COUNT(*) AS n FROM ImportStaging {where} "
            f"{'AND' if where else 'WHERE'} photo_id IS NOT NULL GROUP BY photo_id), "
            f"a AS (SELECT photo_id, n, {arch} AS arch FROM g) "
            f"SELECT photo_id, arch FROM a WHERE (n >= 2 OR arch) {picked}")
    total = db.query_one(f"SELECT COUNT(*) FROM ({base})", params)[0]
    rows = db.query(f"{base} AND photo_id > :after ORDER BY photo_id LIMIT {size + 1}", params)
    items = [_group(db, r["photo_id"], bool(r["arch"])) for r in rows[:size]]
    nxt = encode_cursor({"p": rows[size - 1]["photo_id"]}) if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt, "total": total}


def get_copy_group(db: Database, photo_id: PhotoId) -> CopyGroup:
    if db.query_one("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (photo_id,)) is None:
        raise not_found("photo", photo_id)
    arch = db.query_one(f"SELECT {_IN_ARCHIVE_ANYWHERE} FROM (SELECT ? AS photo_id) g", (photo_id,))[0]
    return _group(db, photo_id, bool(arch))


def list_import_similar_groups(db: Database, session_id: SessionId, cursor: str | None,
                               page_size: int | None) -> Page[SimilarShotGroup]:
    features.require_feature(db, "similar_photos")
    session = require_session(db, session_id)
    size = check_page_size(page_size)
    after = _after(cursor, "g")
    if not session["review_before_archive"]:
        return {"items": [], "next_cursor": "", "total": 0}
    total = db.query_one("SELECT COUNT(*) FROM SimilarGroups WHERE kind = 'similar' AND session_id = ?",
                         (session_id,))[0]
    groups = db.query("SELECT id, pick_photo_id, status FROM SimilarGroups WHERE kind = 'similar' "
                      "AND session_id = ? AND id > ? ORDER BY id LIMIT ?", (session_id, after, size + 1))
    items: list[SimilarShotGroup] = []
    for g in groups[:size]:
        members = []
        for m in db.query(
                "SELECT m.photo_id, m.closeness_bits, m.decision, "
                "  (SELECT original_filename FROM ImportStaging s WHERE s.photo_id = m.photo_id "
                "   AND s.session_id = :sid ORDER BY is_kept DESC, id LIMIT 1) AS own_name, "
                "  (SELECT file_name FROM UniquePhotos u WHERE u.photo_id = m.photo_id "
                "   ORDER BY revision_timestamp DESC LIMIT 1) AS archived_name "
                "FROM SimilarGroupMembers m WHERE m.group_id = :gid ORDER BY m.closeness_bits, m.photo_id",
                {"sid": session_id, "gid": g["id"]}):
            name = m["own_name"] or posixpath.basename(str(m["archived_name"] or "").replace("\\", "/"))
            members.append({"photo_id": m["photo_id"], "file_name": name or f"photo {m['photo_id']}",
                            "in_archive": m["own_name"] is None, "closeness_bits": m["closeness_bits"],
                            "decision": m["decision"]})
        items.append({"group_id": g["id"], "session_id": session_id, "suggested_photo_id": g["pick_photo_id"],
                      "looks_like_archived": any(m["in_archive"] for m in members), "status": g["status"],
                      "members": members})
    nxt = encode_cursor({"g": groups[size - 1]["id"]}) if len(groups) > size else ""
    return {"items": items, "next_cursor": nxt, "total": total}
