"""The similar groups (stacks): SimilarGroups rows of kind 'similar', whoever formed them (an
import with review on, through core.copies, or the Find similar photos job). Same-picture
duplicate groups share the table (D-18) and are never shown here."""
from __future__ import annotations

from typing import Any

from core.contracts.errors import invalid, not_found
from core.contracts.shapes import Page, PhotoId
from core.shared import runtime
from core.similar._common import page, summary

STATUSES = ("open", "settled", "kept_all")

_SQL = ("SELECT g.id, g.pick_photo_id, g.status, COUNT(m.photo_id) AS n, MIN(f.taken_local) AS first_taken "
        "FROM SimilarGroups g JOIN SimilarGroupMembers m ON m.group_id = g.id "
        "LEFT JOIN PhotoFields f ON f.photo_id = m.photo_id WHERE g.kind = 'similar' ")


def _shape(r: Any) -> dict[str, Any]:
    return {"group_id": r["id"], "pick_photo_id": r["pick_photo_id"], "status": r["status"], "count": r["n"],
            "first_taken": r["first_taken"]}


def list_groups(status: str | None, photo_id: PhotoId | None, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    if status is not None and status not in STATUSES:
        raise invalid("status", "must be open, settled or kept_all")
    sql, params = _SQL, []
    if status is not None:
        sql += "AND g.status = ? "
        params.append(status)
    if photo_id is not None:
        sql += "AND g.id IN (SELECT group_id FROM SimilarGroupMembers WHERE photo_id = ?) "
        params.append(photo_id)
    rows = [_shape(r) for r in runtime.db().query(sql + "GROUP BY g.id", params)]

    def key(g: dict[str, Any]) -> list[Any]:
        return [g["first_taken"] or "9999", g["group_id"]]

    rows.sort(key=key)
    return page(rows, key, cursor, page_size)


def get_group(group_id: int) -> dict[str, Any]:
    conn = runtime.db().connection()
    row = conn.execute(_SQL + "AND g.id = ? GROUP BY g.id", (group_id,)).fetchone()
    if row is None:
        raise not_found("similar group", group_id)
    members = conn.execute("SELECT photo_id, closeness_bits, decision FROM SimilarGroupMembers WHERE group_id = ? "
                           "ORDER BY closeness_bits, photo_id", (group_id,)).fetchall()
    return {**_shape(row), "members": [{"photo": summary(conn, m["photo_id"]), "closeness_bits": m["closeness_bits"],
                                        "decision": m["decision"]} for m in members]}
