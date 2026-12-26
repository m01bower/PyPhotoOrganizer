"""The similar groups (stacks): SimilarGroups rows of kind 'similar', whoever formed them (an
import with review on, through core.copies, or the Find similar photos job). Same-picture
duplicate groups share the table (D-18) and are never shown here."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.contracts.shapes import Page, PhotoId
from core.shared import runtime
from core.shared.audit_route import record_change
from core.similar._common import MEMBER_VAULTED, STACKED, facts, page, summary

STATUSES = ("open", "settled", "kept_all")

# count: the stack's photos still in the archive; members in the delete vault are not counted (CC-046).
_SQL = (f"SELECT g.id, g.pick_photo_id, g.status, SUM(CASE WHEN {MEMBER_VAULTED} THEN 0 ELSE 1 END) AS n, "
        "MIN(f.taken_local) AS first_taken "
        "FROM SimilarGroups g JOIN SimilarGroupMembers m ON m.group_id = g.id "
        "LEFT JOIN PhotoFields f ON f.photo_id = m.photo_id WHERE g.kind = 'similar' ")


def _shape(r: Any) -> dict[str, Any]:
    return {"group_id": r["id"], "pick_photo_id": r["pick_photo_id"], "status": r["status"], "count": r["n"],
            "first_taken": r["first_taken"]}


def list_groups(status: str | None, photo_id: PhotoId | None, cursor: str | None, page_size: int | None,
                keep: Callable[[list[int]], set[int]] | None = None) -> Page:  # type: ignore[type-arg]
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
    if keep is not None and rows:
        # The filter bar (CC-102): a stack stays when one of its photos still in the archive matches.
        members: dict[int, list[int]] = {}
        for gid, pid in runtime.db().query(f"SELECT m.group_id, m.photo_id FROM SimilarGroupMembers m WHERE NOT ({_VAULTED})"):
            members.setdefault(gid, []).append(pid)
        found = keep([pid for r in rows for pid in members.get(r["group_id"], [])])
        rows = [r for r in rows if any(pid in found for pid in members.get(r["group_id"], []))]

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
                                        "decision": m["decision"], "facts": facts(conn, m["photo_id"])} for m in members]}


_VAULTED = MEMBER_VAULTED


def keep_in_step(ctx: RequestContext) -> None:
    """Before a stack is listed or opened: restored photos rejoin their stack (CC-043), and the grid's
    stack flags (PhotoIssues 'similar_stack') match the open stacks' photos still in the archive
    (CC-046). A stack decision (made by the merge, C4), a Delete or a restore changes which photos
    are stacked without L4 being called, so the flags are put right here, before any screen shows them."""
    rejoin_restored(ctx)
    db = runtime.db()
    stale = db.query_one(f"SELECT EXISTS (SELECT photo_id FROM PhotoIssues WHERE issue = 'similar_stack' "
                         f"EXCEPT {STACKED}) OR EXISTS ({STACKED} EXCEPT SELECT photo_id FROM PhotoIssues "
                         f"WHERE issue = 'similar_stack')")[0]
    if stale:
        from core.similar._find import sync_issues
        db.write(sync_issues)


def rejoin_restored(ctx: RequestContext) -> int:
    """CC-043: a photo a stack decision sent to the delete vault and that was brought back rejoins its
    stack undecided. A settled stack with such a member opens again: every decision is cleared and the
    members still in the vault leave it (they are deleted photos; Find similar may group them again
    once they are back). A stack left with fewer than two photos stays as it is. Each change is
    recorded through the audit route, on the restored photo. Returns how many stacks opened again.

    Why here: the vault (which restores) does not write SimilarGroups; L4 puts its stacks in step
    whenever they are listed or opened, before the screens can see a stale one."""
    db = runtime.db()
    found = db.query("SELECT DISTINCT m.group_id FROM SimilarGroupMembers m JOIN SimilarGroups g ON g.id = m.group_id "
                     f"WHERE g.kind = 'similar' AND g.status = 'settled' AND m.decision = 'reject' AND NOT {_VAULTED}")
    if not found:
        return 0

    def write(conn: Any) -> int:
        from core.similar._find import sync_issues
        opened = 0
        for (gid,) in found:
            rows = conn.execute(f"SELECT m.photo_id, m.decision, {_VAULTED} AS vaulted FROM SimilarGroupMembers m "
                                "WHERE m.group_id = ?", (gid,)).fetchall()
            back = [r["photo_id"] for r in rows if not r["vaulted"]]
            if len(back) < 2:
                continue
            gone = [r["photo_id"] for r in rows if r["vaulted"]]
            if gone:
                conn.execute(f"DELETE FROM SimilarGroupMembers WHERE group_id = ? AND photo_id IN ({','.join('?' * len(gone))})",
                             (gid, *gone))
            conn.execute("UPDATE SimilarGroupMembers SET decision = NULL WHERE group_id = ?", (gid,))
            conn.execute("UPDATE SimilarGroups SET status = 'open', settled_timestamp = NULL WHERE id = ?", (gid,))
            pick = conn.execute("SELECT pick_photo_id FROM SimilarGroups WHERE id = ?", (gid,)).fetchone()[0]
            if pick not in back:
                conn.execute("UPDATE SimilarGroups SET pick_photo_id = NULL WHERE id = ?", (gid,))
            for r in rows:
                if r["decision"] == "reject" and not r["vaulted"]:
                    record_change(ctx, conn, "photo", r["photo_id"], "similar_group",
                                  {"group_id": gid, "status": "settled", "decision": "reject"},
                                  {"group_id": gid, "status": "open", "decision": None, "left_in_vault": gone})
            opened += 1
        sync_issues(conn)
        return opened

    return int(db.write(write))


def stack_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> dict[str, Any]:
    """CC-100 "Stack these": the chosen look-alikes join the open stack one of them is in, or form one.
    Each photo added is the person's correction (SimilarCorrections 'add', measured against the pick)."""
    from core.contracts.errors import ErrorCode, ServiceError
    from core.shared import similar_log
    from core.shared.image_hash import sharpness
    from core.similar._common import library_shots
    from core.similar._find import _path, _save, sync_issues

    if not isinstance(photo_ids, list) or any(not isinstance(p, int) or isinstance(p, bool) for p in photo_ids):
        raise invalid("photo_ids", "must be a list of photo IDs")
    ids = list(dict.fromkeys(photo_ids))
    if len(ids) < 2:
        raise invalid("photo_ids", "choose two or more photos to stack")
    db = runtime.db()
    conn = db.connection()
    marks = ",".join("?" * len(ids))
    shots = {s.photo_id: s for s in library_shots(conn, f"AND u.photo_id IN ({marks})", tuple(ids))}
    missing = [p for p in ids if p not in shots]
    if missing:
        raise invalid("photo_ids", f"photo {missing[0]} is not in the archive, is in the delete vault, "
                                   "or has not been compared yet (run Find similar photos in Utilities)")
    open_groups = {r[0] for r in conn.execute(
        f"SELECT DISTINCT g.id FROM SimilarGroups g JOIN SimilarGroupMembers m ON m.group_id = g.id "
        f"WHERE g.kind = 'similar' AND g.status = 'open' AND m.photo_id IN ({marks})", ids)}
    if len(open_groups) > 1:
        raise ServiceError(ErrorCode.CONFLICT, "Some of these photos are already in another stack. Open that "
                                               "stack and take them out first.", {"group_ids": sorted(open_groups)})
    before = {r[0] for r in conn.execute(f"SELECT photo_id FROM SimilarGroupMembers WHERE group_id = ?",
                                         (next(iter(open_groups)),))} if open_groups else set()
    sharp = {pid: sharpness(_path(db, s)) or -1.0 for pid, s in shots.items()}
    cluster = [shots[p] for p in ids]

    def write(c: Any) -> int:
        _save(c, cluster, shots, sharp)
        gid = int(c.execute(f"SELECT MIN(g.id) FROM SimilarGroups g JOIN SimilarGroupMembers m ON m.group_id = g.id "
                            f"WHERE g.kind = 'similar' AND g.status = 'open' AND m.photo_id IN ({marks})", ids
                            ).fetchone()[0])
        pick = c.execute("SELECT pick_photo_id FROM SimilarGroups WHERE id = ?", (gid,)).fetchone()[0]
        for pid in ids:
            if pid not in before:
                similar_log.record(c, ctx.request_id, gid, "add", pid, pick if pick != pid else None)
        sync_issues(c)
        return gid

    gid = db.write(write)
    row = db.query_one(_SQL + "AND g.id = ? GROUP BY g.id", (gid,))
    return _shape(row)
