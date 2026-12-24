"""Finishing, settling and undoing merges.

What: approve one merge, settle many duplicate groups in a job, and undo either as one action.
Why: finishing is one action with one Undo; photos not kept go to the delete vault with their
details on record (Spec 3, Metadata merge; Settling duplicates together; D-36).
Outcome: every change is in ChangeLog under the request, starting at the merge record whose ID
is the merge_id.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.shapes import Failure
from core.db.connection import utc_now
import core.filewriter.service as filewriter
from core.merge import _apply, _details, _rules, _view
from core.shared import runtime, similar_log

MAX_IDS = 10_000


def _apply_plan(ctx: RequestContext, conn: sqlite3.Connection, moves: _apply.FileMoves, t: _view.Target,
                v: dict[str, Any], choices: dict[str, str], link: bool) -> tuple[int, int]:
    """Make the planned changes. Returns (fields filled, folders added)."""
    p, det, kept = v["_plan"], v["_details"], v["kept_photo_ids"]
    archived = {k: _details.current_revision(conn, k) is not None for k in kept}
    queue: dict[int, set[str]] = {}
    res_ids: list[int] = []

    def take(pid: int, f: str, value: Any, rule: str, source: str | None) -> None:
        res_ids.append(_apply.add_resolution(conn, pid, f, value, rule, source))
        if archived[pid] and _apply.set_detail(ctx, conn, pid, f, det[pid].get(f), value):
            det[pid][f] = value
            if f in _apply.FILE_WRITE_FIELDS:
                queue.setdefault(pid, set()).add(_apply.FILE_WRITE_FIELDS[f])

    for x in p["fills"]:
        take(x["photo_id"], x["field"], x["value"], x["rule"], x["source"])
    for d in p["diffs"]:
        raw = next(o["_raw"] for o in d["options"] if o["source"] == choices[d["field"]])
        take(kept[0], d["field"], raw, "operator", choices[d["field"]])
    if p["folders"]:
        take(kept[0], "also_found_in", sorted(set(det[kept[0]].get("also_found_in") or []) | set(p["folders"])),
             "fill_blank", f"photo:{p['others'][0]}")
    _apply.set_detail(ctx, conn, kept[0], "metadata_resolutions", None, res_ids or None)
    places = _apply.carried_album_places(ctx, conn, kept[0], p["others"]) if archived[kept[0]] else None
    if places is not None:          # its places in folder-tree albums' folders come along (CC-083)
        _apply.set_detail(ctx, conn, kept[0], "album_places", *places)
    for o in p["others"]:
        _apply.send_to_vault(ctx, conn, moves, o)
    if link:
        original, edited = kept
        _apply.set_detail(ctx, conn, edited, "linked_edit", None, original)
        if archived[edited] and det[original].get("taken") and det[edited].get("taken") != det[original]["taken"]:
            take(edited, "taken", det[original]["taken"], "operator", f"photo:{original}")
    if t.group is not None:
        old = {str(r[0]): r[1] for r in conn.execute(
            "SELECT photo_id, decision FROM SimilarGroupMembers WHERE group_id = ?", (t.target_id,))}
        keep = "linked_edit" if link else "separate" if len(kept) > 1 else "keep"
        # members already in the delete vault keep their decision (CC-046: a settled stack decided again)
        new = {m: (keep if int(m) in kept else "reject" if int(m) in t.members else old[m] or "reject")
               for m in old}
        status = "settled" if "reject" in new.values() else "kept_all"
        _log_corrections(ctx, conn, t, kept, link, status)
        _apply.set_detail(ctx, conn, kept[0], "group",
                          {"group_id": t.target_id, "status": t.group["status"],
                           "settled": t.group["settled_timestamp"], "decisions": old},
                          {"group_id": t.target_id, "status": status, "settled": utc_now(), "decisions": new})
    if t.kind == "sidecar_conflict":
        row = conn.execute("SELECT detail FROM PhotoIssues WHERE photo_id = ? AND issue = 'sidecar_conflict'",
                           (t.target_id,)).fetchone()
        old_flag = json.loads(row[0]) if row and row[0] else {}
        _apply.set_detail(ctx, conn, t.target_id, "sidecar_conflict", old_flag, None)
    for pid, fields in queue.items():
        filewriter.run_queue_writes(ctx, [pid], sorted(fields))
    return len(p["fills"]), len(p["folders"])


def _log_corrections(ctx: RequestContext, conn: sqlite3.Connection, t: _view.Target, kept: list[int], link: bool,
                     status: str) -> None:
    """CC-093: what the owner changed about the suggested group, with its numbers, for 4.0 learning."""
    gid, pick = t.target_id, t.group["pick_photo_id"]
    against = pick if pick is not None else kept[0]
    if link:
        similar_log.record(conn, ctx.request_id, gid, "linked_edit", kept[1], kept[0])
    elif status == "kept_all":
        for m in t.members:
            if m != against:
                similar_log.record(conn, ctx.request_id, gid, "keep_all", m, against)
    elif len(kept) > 1:
        for m in kept:
            if m != against:
                similar_log.record(conn, ctx.request_id, gid, "separate", m, against)
    if pick is not None and kept[0] != pick and pick in t.members:
        similar_log.record(conn, ctx.request_id, gid, "pick_change", kept[0], pick)


def approve(ctx: RequestContext, kind: str, target_id: int, kept: list[int], choices: dict[str, str],
            link: bool) -> dict[str, Any]:
    if not isinstance(kept, list) or not kept:
        raise invalid("kept_photo_ids", "keep at least one photo")
    rules = _rules.get()
    moves = _apply.FileMoves()

    def write(conn: sqlite3.Connection) -> dict[str, Any]:
        t = _view.target(conn, kind, target_id)
        v = _view.view(conn, t, kept, choices, rules)
        if link and (len(v["kept_photo_ids"]) != 2 or kind == "sidecar_conflict"):
            raise invalid("link_as_edit", "linking needs exactly two kept photos")
        if not v["can_finish"]:
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, f"Choose {v['choices_needed']} detail(s) above to finish",
                               {"fields": [d["field"] for d in v["differences"] if d["chosen"] is None]})
        merge_id = _apply.start_record(ctx, conn, v["kept_photo_ids"][0],
                                       {"kind": kind, "target_id": target_id, "kept": v["kept_photo_ids"],
                                        "to_vault": v["to_vault"]})
        filled, folders = _apply_plan(ctx, conn, moves, t, v, choices or {}, link)
        return {"merge_id": merge_id, "kept_photo_ids": v["kept_photo_ids"], "sent_to_vault": list(v["to_vault"]),
                "fields_filled": filled, "folders_added": folders}

    try:
        return runtime.db().write(write)
    except BaseException:
        moves.put_back()
        raise


def undo(ctx: RequestContext, merge_id: int) -> dict[str, Any]:
    moves = _apply.FileMoves()
    try:
        changed = runtime.db().write(lambda conn: _apply.undo(ctx, conn, moves, merge_id))
    except BaseException:
        moves.put_back()
        raise
    return {"changed": changed, "failed": []}


# -- settling duplicates together --------------------------------------------------------
def check_groups(group_ids: Any) -> list[int]:
    if not isinstance(group_ids, list) or not group_ids:
        raise invalid("group_ids", "tick at least one group")
    if len(group_ids) > MAX_IDS:
        raise invalid("group_ids", f"at most {MAX_IDS} groups per call")
    return list(dict.fromkeys(group_ids))


def settleable(conn: sqlite3.Connection, gid: int, rules: dict[str, Any]) -> tuple[dict[str, Any] | None,
                                                                                  Failure | None]:
    g = conn.execute("SELECT * FROM SimilarGroups WHERE id = ?", (gid,)).fetchone()
    if g is None:
        return None, Failure(id=gid, code=str(ErrorCode.NOT_FOUND), reason="group not found")
    if g["kind"] == "similar":
        return None, Failure(id=gid, code=str(ErrorCode.INVALID_INPUT),
                             reason="similar photos are only settled one group at a time")
    if not _view.listed(conn, g, rules):
        return None, Failure(id=gid, code=str(ErrorCode.CONFLICT), reason="the group is settled or no longer listed")
    s = _view.group_summary(conn, gid, rules)
    if s["list_kind"] != "nothing_to_choose":
        return None, Failure(id=gid, code=str(ErrorCode.CONFLICT), reason="the group needs you to choose")
    return s, None


def preview_settle(group_ids: list[int]) -> dict[str, Any]:
    ids = check_groups(group_ids)
    rules = _rules.get()
    conn = runtime.db().connection()
    groups, failed = [], []
    for gid in ids:
        s, f = settleable(conn, gid, rules)
        if s is not None:
            groups.append({k: x for k, x in s.items() if not k.startswith("_")})
        else:
            failed.append(f)
    return {"groups": groups, "photos_kept": len(groups), "blanks_filled": sum(g["blanks_filled"] for g in groups),
            "folders_added": sum(g["folders_added"] for g in groups),
            "copies_deleted": sum(len(g["to_vault"]) for g in groups), "failed": failed}


def settle_handler(handle) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    ctx, ids = handle.ctx, handle.params["group_ids"]
    db = runtime.db()
    rules = _rules.get()
    first = db.query_one("SELECT MIN(photo_id) FROM SimilarGroupMembers WHERE group_id = ?", (ids[0],))
    merge_id = db.write(lambda conn: _apply.start_record(ctx, conn, (first[0] if first else None) or 0,
                                                         {"settle_duplicates": ids}))
    totals = {"photos_kept": 0, "blanks_filled": 0, "folders_added": 0, "copies_deleted": 0}
    failed: list[Failure] = []
    changed = 0
    for n, gid in enumerate(ids):
        if handle.should_stop():
            break
        moves = _apply.FileMoves()

        def write(conn: sqlite3.Connection, gid: int = gid) -> Failure | None:
            s, f = settleable(conn, gid, rules)
            if f is not None:
                return f
            t = _view.target(conn, "duplicate_group", gid)
            v = _view.view(conn, t, [s["kept_photo_id"]], {}, rules)
            filled, folders = _apply_plan(ctx, conn, moves, t, v, {}, False)
            totals["photos_kept"] += 1
            totals["blanks_filled"] += filled
            totals["folders_added"] += folders
            totals["copies_deleted"] += len(v["to_vault"])
            return None

        try:
            f = db.write(write)
        except ServiceError as exc:
            moves.put_back()
            f = Failure(id=gid, code=str(exc.code), reason=exc.message)
        if f is None:
            changed += 1
        else:
            failed.append(f)
        handle.progress(n + 1, len(ids))
    return {"changed": changed, "failed": failed, "merge_id": merge_id, **totals}
