"""C2 stand-in: filter settings, copy groups and similar shots from sample data.

Copy groups are built from the import stand-in's files through
core.imports.service (photo 2 was found twice on the Canon card; photo 1 was
sent again from the phone). The old laptop import (review on) has two
similar-shot groups. Import anyway hands the files to the import job (C1).
"""
from __future__ import annotations

import copy
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, JobId, Page, PhotoId, SessionId
from core.copies.service import (CopyGroup, CopyMember, ExportedCopy, PhotoFilterChanges, PhotoFilterSettings,
                                 SimilarShotGroup)
import core.imports.service as imports
from core.imports.service import FileId
from core.shared import fakes, features, runtime
from core.contracts.shapes import StepProgress  # CC-001

LAPTOP = "2024-03-02T12:00:00-laptop"   # the sample import made with review on

DEFAULT_FILTER: PhotoFilterSettings = {
    "enabled": True, "min_file_size": 20_480, "min_long_side": 400, "ask_long_side": 800, "max_width": 50_000,
    "max_height": 50_000, "smallest_square": 400, "require_exif": False,
    "excluded_name_patterns": ["favicon", "icon", "logo", "thumb", "button", "badge", "sprite"],
    "camera_overrides_size": True,
}
_INTS = ("min_file_size", "min_long_side", "ask_long_side", "max_width", "max_height", "smallest_square")
_BOOLS = ("enabled", "require_exif", "camera_overrides_size")

_state: dict[str, Any] = {}


def _reset() -> None:
    _state.clear()
    _state["filter"] = copy.deepcopy(DEFAULT_FILTER)
    _state["similar"] = [
        {"group_id": 1, "session_id": LAPTOP, "suggested_photo_id": 34, "looks_like_archived": False,
         "status": "settled", "members": [
             {"photo_id": 33, "closeness_bits": 4, "in_archive": False, "decision": "reject"},
             {"photo_id": 34, "closeness_bits": 0, "in_archive": False, "decision": "keep"},
             {"photo_id": 35, "closeness_bits": 6, "in_archive": False, "decision": "reject"}]},
        {"group_id": 2, "session_id": LAPTOP, "suggested_photo_id": 37, "looks_like_archived": True,
         "status": "open", "members": [
             {"photo_id": 37, "closeness_bits": 0, "in_archive": True, "decision": None},
             {"photo_id": 38, "closeness_bits": 3, "in_archive": False, "decision": None}]},
    ]


fakes.on_reset(_reset)
_reset()


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


# -- filter settings ------------------------------------------------------------------

def get_photo_filter_settings(ctx: RequestContext) -> PhotoFilterSettings:
    return copy.deepcopy(_state["filter"])


def update_photo_filter_settings(ctx: RequestContext, changes: PhotoFilterChanges) -> PhotoFilterSettings:
    if not isinstance(changes, dict):
        raise invalid("changes", "must be an object")
    new = copy.deepcopy(_state["filter"])
    for key, value in changes.items():
        if key in _INTS:
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise invalid(key, "must be a whole number, 0 or more")
        elif key in _BOOLS:
            if not isinstance(value, bool):
                raise invalid(key, "must be true or false")
        elif key == "excluded_name_patterns":
            if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
                raise invalid(key, "must be a list of name parts, none empty")
            value = list(dict.fromkeys(v.strip().lower() for v in value))
        else:
            raise invalid("changes", f"unknown setting {key}")
        new[key] = value  # type: ignore[literal-required]
    if new["min_long_side"] > max(new["max_width"], new["max_height"]):
        raise invalid("changes", "a minimum cannot be above its maximum")
    _state["filter"] = new
    return copy.deepcopy(new)


def set_small_pictures_kept(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    return {"changed": 0, "failed": [{"id": pid, "code": "NOT_FOUND",
                                      "reason": "this photo has no question about being small"}
                                     for pid in dict.fromkeys(photo_ids)]}


# -- copy groups ------------------------------------------------------------------------

def _all_pages(fetch) -> list[dict[str, Any]]:  # type: ignore[no-untyped-def]
    out, cursor = [], None
    while True:
        page = fetch(cursor)
        out += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return out


def _files(ctx: RequestContext, session_id: SessionId | None = None) -> list[dict[str, Any]]:
    if session_id is not None:
        sessions = [session_id]
    else:
        sessions = [s["session_id"] for s in _all_pages(
            lambda c: imports.list_import_sessions(ctx, cursor=c, page_size=1000))]
    return [f for sid in sessions
            for f in _all_pages(lambda c, sid=sid: imports.list_import_files(ctx, sid, cursor=c, page_size=1000))
            if f["photo_id"] is not None and f["status"] not in ("Filtered", "Skipped", "Unpaired")]


_WHY = {"best_own_date": "Kept: its own date is the best", "most_metadata": "Kept: it has the most metadata",
        "only_copy": "The only copy", "operator": "Kept by the operator"}


def _group(photo_id: int, files: list[dict[str, Any]]) -> CopyGroup:
    members = sorted(files, key=lambda f: (not f["is_kept"], f["file_id"]))
    kept = members[0] if members[0]["is_kept"] else None
    reason = (kept["keep_reason"] if len(members) > 1 else "only_copy") if kept else None
    why = _WHY.get(reason or "", "The copy in the archive was kept")
    if reason == "best_own_date" and len(members) > 1:
        others = [m["own_date_score"] for m in members[1:] if m["own_date_score"] is not None]
        if kept and kept["own_date_score"] is not None and others:
            why += f" ({kept['own_date_score']} against {max(others)})"
    out: list[CopyMember] = []
    for m in members:
        out.append({"file_id": m["file_id"], "session_id": m["session_id"], "file_name": m["file_name"],
                    "original_folder": m["original_folder"], "file_size": m["file_size"], "status": m["status"],
                    "is_kept": m["is_kept"], "keep_reason": m["keep_reason"] if m["is_kept"] else None,
                    "own_date_score": m["own_date_score"],
                    "same_file": kept is not None and m["file_size"] == kept["file_size"],
                    "exported": m.get("exported")})
    return {"photo_id": photo_id, "kept_file_id": kept["file_id"] if kept else None, "keep_reason": reason,
            "why": why, "already_in_archive": any(m["already_in_archive"] for m in members),
            "copy_count": len(members), "members": out}


def _groups(ctx: RequestContext) -> dict[int, list[dict[str, Any]]]:
    by_photo: dict[int, list[dict[str, Any]]] = {}
    for f in _files(ctx):
        by_photo.setdefault(f["photo_id"], []).append(f)
    return by_photo


def list_copy_groups(ctx: RequestContext, session_id: SessionId | None = None,
                     already_in_archive: bool | None = None, cursor: str | None = None,
                     page_size: int | None = None) -> Page[CopyGroup]:
    wanted: set[int] | None = None
    if session_id is not None:
        wanted = {f["photo_id"] for f in _files(ctx, session_id)}   # NOT_FOUND for an unknown session
    rows = []
    for pid, files in sorted(_groups(ctx).items()):
        if len(files) < 2 or (wanted is not None and pid not in wanted):
            continue
        g = _group(pid, files)
        if already_in_archive is None or g["already_in_archive"] == already_in_archive:
            rows.append(g)
    return _page(rows, cursor, page_size)


def get_copy_group(ctx: RequestContext, photo_id: PhotoId) -> CopyGroup:
    files = _groups(ctx).get(photo_id)
    if not files:
        raise not_found("photo", photo_id)
    return _group(photo_id, files)


def list_import_similar_groups(ctx: RequestContext, session_id: SessionId, cursor: str | None = None,
                               page_size: int | None = None) -> Page[SimilarShotGroup]:
    features.require_feature(runtime.db(), "similar_photos")
    session = imports.get_import_session(ctx, session_id)
    lib = fakes.library()
    rows: list[SimilarShotGroup] = []
    if session["review_before_archive"]:
        for g in _state["similar"]:
            if g["session_id"] != session_id:
                continue
            members = [{**m, "file_name": lib.photos[m["photo_id"]].file_name if m["photo_id"] in lib.photos
                        else f"photo {m['photo_id']}"} for m in g["members"]]
            rows.append({**g, "members": members})  # type: ignore[typeddict-item]
    return _page(rows, cursor, page_size)


def start_import_anyway(ctx: RequestContext, session_id: SessionId, file_ids: list[FileId]) -> JobId:
    imports.get_import_session(ctx, session_id)
    if not file_ids:
        raise invalid("file_ids", "at least one file is needed")
    return imports.start_retry_import_files(ctx, session_id, file_ids, which="filtered")


# --- Engine-only functions (CC-001): stand-ins do nothing and report nothing left. ---


def run_filter_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    return {"done": 0, "remaining": 0, "failed": []}  # type: ignore[return-value]


def run_hash_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    return {"done": 0, "remaining": 0, "failed": []}  # type: ignore[return-value]


def run_group_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    return {"done": 0, "remaining": 0, "failed": []}  # type: ignore[return-value]


def run_find_exported_copies(ctx: RequestContext, file_ids: list[FileId]) -> list[ExportedCopy]:
    """Stand-in (CC-080): the made-up imports found no exported copy."""
    return []
