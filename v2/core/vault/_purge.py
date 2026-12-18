"""Erasing vault files: Empty the vault and Permanently delete selected (Spec 3, Delete vault: purge keeps the record).

What: a purge_vault job that erases each file and sets its purged_timestamp.
Why: frees disk space without breaking history: the DeletedFiles record, the
photo's record and its import data all stay.
Outcome: a BatchResult plus bytes_freed. A file that cannot be erased is in
failed (EXTERNAL_FAILED) and stays restorable.

The record is marked inside the transaction and the file erased just before it
commits, so a file that will not go leaves the record untouched. A file already
missing from a vault disk that is there counts as erased (0 bytes freed).
"""
from __future__ import annotations

from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now
from core.shared import audit_route, runtime, storage
from core.shared.jobs import ACTIVE_STATES, JobHandle, JobRunner
import core.images.service as images
from core.vault import _forget
from core.vault._vault import active_record, check_ids, failure

CHECKPOINT_EVERY = 100


def _submit(ctx: RequestContext, photo_ids: list[int] | None, forget: bool = False) -> int:
    marks = ",".join("?" * len(ACTIVE_STATES))
    busy = runtime.db().query_one(f"SELECT id FROM Jobs WHERE type = 'purge_vault' AND state IN ({marks}) LIMIT 1",
                                  ACTIVE_STATES)
    if busy is not None:
        raise ServiceError(ErrorCode.CONFLICT, "the vault is already being purged", {"job_id": busy[0]})
    return runtime.jobs().submit(ctx, "purge_vault", {"photo_ids": photo_ids, "forget": forget})


def start_all(ctx: RequestContext) -> int:
    return _submit(ctx, None)


def start_selected(ctx: RequestContext, photo_ids: list[int]) -> int:
    return _submit(ctx, check_ids(photo_ids))


def start_forget(ctx: RequestContext, photo_ids: list[int]) -> int:
    """Erase and forget completely (CC-041): the same job type, so it never runs beside a purge."""
    return _submit(ctx, check_ids(photo_ids), forget=True)


def _erase(ctx: RequestContext, pid: Any) -> tuple[str, Any]:
    """Erase one photo's vault file: ('changed', bytes), ('skip', None) or ('failed', Failure)."""
    db = runtime.db()
    rec = active_record(db.connection(), pid)
    if rec is None:
        return "failed", failure(pid, ErrorCode.NOT_FOUND, "the photo is not in the vault")
    if rec["purged_timestamp"]:
        return "skip", None
    try:
        root = storage.root_location(db, rec["vault_root_id"])
        path = storage.resolve(db, rec["vault_root_id"], rec["relative_vault_path"])
    except ServiceError as exc:
        return "failed", failure(pid, ErrorCode.EXTERNAL_FAILED, exc.message)
    if not root.is_dir():
        return "failed", failure(pid, ErrorCode.EXTERNAL_FAILED, "the delete vault disk cannot be reached")

    def write(conn: Any) -> int:
        when = utc_now()
        conn.execute("UPDATE DeletedFiles SET purged_timestamp = ? WHERE id = ?", (when, rec["id"]))
        audit_route.record_change(ctx, conn, "photo", pid, "vault_purged", None,
                                  {"deleted_id": rec["id"], "purged": when})
        size = path.stat().st_size if path.is_file() else 0
        path.unlink(missing_ok=True)
        return size
    try:
        return "changed", db.write(write)
    except OSError as exc:
        return "failed", failure(pid, ErrorCode.EXTERNAL_FAILED, f"the file could not be erased: {exc}")


def _purge(handle: JobHandle) -> dict[str, Any] | None:
    state = handle.checkpoint
    if state is None:
        ids = handle.params["photo_ids"]
        if ids is None:
            ids = [r[0] for r in runtime.db().query(
                "SELECT photo_id FROM DeletedFiles WHERE COALESCE(is_restored, 0) = 0 AND purged_timestamp IS NULL "
                "AND photo_id IS NOT NULL ORDER BY id")]
        state = {"ids": ids, "next": 0, "changed": 0, "bytes_freed": 0, "failed": []}
    ids = state["ids"]
    forgetting = bool(handle.params.get("forget"))
    while state["next"] < len(ids):
        if forgetting:
            outcome, value = _forget.forget(handle.ctx, ids[state["next"]])
            if outcome == "changed":
                value, hashes = value
                images.run_forget_thumbnails(handle.ctx, hashes)
        else:
            outcome, value = _erase(handle.ctx, ids[state["next"]])
        state["next"] += 1
        if outcome == "changed":
            state["changed"] += 1
            state["bytes_freed"] += value
        elif outcome == "failed":
            state["failed"].append(value)
        if state["next"] % CHECKPOINT_EVERY == 0 or state["next"] == len(ids):
            handle.save_checkpoint(state)
            handle.progress(state["next"], len(ids))
            if handle.should_stop():
                return None
    if forgetting:
        _forget.record(handle.ctx, handle.job_id, state["changed"])
    return {"changed": state["changed"], "failed": state["failed"], "bytes_freed": state["bytes_freed"]}


def register(runner: JobRunner) -> None:
    runner.register("purge_vault", _purge, resumable=True)
