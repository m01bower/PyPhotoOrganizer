"""L1 stand-in: album exports served from the shared sample library.

Album 2 (Tuscany 2019) starts with export on to a folder target named
"Frame SD card", with copies of photos 1-4 already made, so it shows 2 new.
Export settings, the copies each album made and the Google sign-in are kept
in module state; no files are copied and no keyring is touched, so a Refresh
preview never finds missing copies or files the album did not make (CC-025).
"""
from __future__ import annotations

import copy
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from core.albumexport.service import (AlbumExport, AlbumExportChange, CopyNameMode, CopyNamePreview,
                                      ExportPlan, GoogleAccount, GoogleSignInLink)
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import AlbumId, JobId, Page
from core.shared import fakes, features, runtime
from core.shared.jobs import JobHandle

PLACEHOLDERS = {"year", "month", "day", "hour", "minute", "second", "original_name", "original_name_no_ext",
                "ext", "counter", "order"}
KEYS = set(AlbumExportChange.__annotations__)


def _start() -> dict[str, Any]:
    return {
        "exports": {2: {"enabled": True, "target_type": "folder", "target_name": "Frame SD card", "shape": "one_folder",
                        "copy_name_mode": "archive", "copy_name_template": None, "sync_deletions": True,
                        "upright": False, "last_refresh": "2026-11-02T20:14:00Z", "last_rebuild": None,
                        "copies": {pid: f"{pid:064x}" for pid in (1, 2, 3, 4)}}},
        "google": {"signed_in": False, "email": None, "expires": None, "needs_sign_in_again": False},
        "sign_ins": {},
    }


_state: dict[str, Any] = _start()


def _reset() -> None:
    global _state
    _state = _start()


fakes.on_reset(_reset)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _album(album_id: AlbumId) -> dict[str, Any]:
    a = fakes.library().albums.get(album_id)
    if a is None:
        raise not_found("album", album_id)
    return a


def _members(album_id: AlbumId) -> list[int]:
    """The album's photos as the albums module has them (a smart album's own rules, CC-018; a
    hand-picked album's members), asked through its service."""
    _album(album_id)
    import core.albums.service as albums
    ctx, ids, cursor = RequestContext.new("job"), [], None
    while True:
        page = albums.list_album_photos(ctx, album_id, include_sub_albums=False, cursor=cursor, page_size=1000)
        ids += [p["photo_id"] for p in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            return ids


def _settings(album_id: AlbumId) -> dict[str, Any]:
    _album(album_id)
    return _state["exports"].setdefault(album_id, {
        "enabled": False, "target_type": None, "target_name": None, "shape": "one_folder",
        "copy_name_mode": "archive", "copy_name_template": None, "sync_deletions": True, "upright": False,
        "last_refresh": None, "last_rebuild": None, "copies": {}})


def _counts(album_id: AlbumId) -> tuple[int, int, int]:
    s, lib = _settings(album_id), fakes.library()
    members = set(_members(album_id))
    new = sum(1 for m in members if m not in s["copies"])
    changed = sum(1 for m, h in s["copies"].items() if m in members and lib.photos[m].file_hash != h)
    gone = sum(1 for m in s["copies"] if m not in members)
    return new, changed, gone


STANDIN_BYTES = 4_000_000                   # every made-up photo's file size, for the no-rules warning


def _no_rules(album_id: AlbumId) -> dict[str, int] | None:
    """A smart album with no rules holds every photo (D-47, CC-042)."""
    import core.albums.service as albums
    a = albums.get_album(RequestContext.new("job"), album_id)
    if a["membership"] != "filter" or ((a["rules"] or {}).get("root") or {}).get("items"):
        return None
    n = len(_members(album_id))
    return {"photos": n, "bytes": n * STANDIN_BYTES}


def _shape(album_id: AlbumId) -> AlbumExport:
    s = _settings(album_id)
    new, changed, gone = _counts(album_id)
    out = {k: v for k, v in s.items() if k != "copies"}
    return {"album_id": album_id, **out, "new": new, "changed": changed, "gone": gone,  # type: ignore[typeddict-item]
            "exported_count": len(s["copies"]), "no_rules": _no_rules(album_id)}


def _check_template(template: Any) -> None:
    if not isinstance(template, str) or not template.strip():
        raise invalid("copy_name_template", "a template is needed")
    for name in re.findall(r"\{([^}:]*)(?::[^}]*)?\}", template):
        if name not in PLACEHOLDERS:
            raise invalid("copy_name_template", f"unknown placeholder {name}")


def _google_ready() -> None:
    features.require_feature(runtime.db(), "google_photos_export")


def get_album_export(ctx: RequestContext, album_id: AlbumId) -> AlbumExport:
    with fakes.lock():
        return _shape(album_id)


def update_album_export(ctx: RequestContext, album_id: AlbumId, changes: AlbumExportChange) -> AlbumExport:
    with fakes.lock():
        s = _settings(album_id)
        if not isinstance(changes, dict):
            raise invalid("changes", "must be a dictionary")
        for key in changes:
            if key not in KEYS:
                raise invalid(key, "unknown setting")
        new = {**s, **{k: v for k, v in changes.items() if k not in ("folder", "google_album_title")}}
        if new["target_type"] not in (None, "folder", "meural", "google_photos"):
            raise invalid("target_type", "must be folder, meural or google_photos")
        if new["shape"] not in ("one_folder", "tree"):
            raise invalid("shape", "must be one_folder or tree")
        if new["copy_name_mode"] not in ("archive", "template"):
            raise invalid("copy_name_mode", "must be archive or template")
        if not isinstance(new.get("upright", False), bool):
            raise invalid("upright", "must be true or false")
        if new["copy_name_mode"] == "template" or "copy_name_template" in changes:
            _check_template(new["copy_name_template"])
        if new["target_type"] == "google_photos":
            _google_ready()
            if "google_album_title" in changes:
                if not str(changes["google_album_title"]).strip():
                    raise invalid("google_album_title", "a title is needed")
                new["target_name"] = changes["google_album_title"]
            elif s["target_type"] != "google_photos":
                new["target_name"] = _album(album_id)["name"]
        elif new["target_type"] in ("folder", "meural"):
            if "folder" in changes:
                folder = changes["folder"]
                if not isinstance(folder, str) or not (folder.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", folder)):
                    raise invalid("folder", "choose a folder (an absolute place on disk)")
                new["target_name"] = os.path.basename(folder.rstrip("/\\")) or folder
            elif s["target_type"] not in ("folder", "meural"):
                raise invalid("folder", "a folder or Meural target needs a folder")
        _state["exports"][album_id] = new
        return _shape(album_id)


def preview_copy_names(ctx: RequestContext, album_id: AlbumId, mode: CopyNameMode,
                       template: str | None = None) -> CopyNamePreview:
    with fakes.lock():
        members = _members(album_id)
        if mode not in ("archive", "template"):
            raise invalid("mode", "must be archive or template")
        if mode == "template":
            _check_template(template)
        lib, seen, clashes, names = fakes.library(), {}, 0, []
        for order, pid in enumerate(members, 1):
            p = lib.photos[pid]
            stem, ext = os.path.splitext(p.file_name)
            if mode == "archive":
                base = stem
            else:
                y, mo, d = ((p.taken or "0000-00-00")[:10].split("-") + ["00", "00"])[:3]
                base = re.sub(r"\{order(?::(\d+)d)?\}", lambda m: f"{order:0{int(m.group(1) or 1)}d}", template or "")
                base = base.replace("{year}", y).replace("{month}", mo).replace("{day}", d)
                base = re.sub(r"\{[^}]*\}", "", base) or stem
            n = seen.get(base, 0)
            seen[base] = n + 1
            if n:
                clashes += 1
                base = f"{base}_{n}"
            names.append({"photo_id": pid, "copy_name": base + ext})
        return {"sample": names[:20], "clashes": clashes}  # type: ignore[typeddict-item]


def _enabled(album_id: AlbumId) -> dict[str, Any]:
    s = _settings(album_id)
    if not s["enabled"]:
        raise ServiceError(ErrorCode.CONFLICT, "export is off for this album", {"album_id": album_id})
    return s


def preview_refresh_export(ctx: RequestContext, album_id: AlbumId) -> ExportPlan:
    with fakes.lock():
        s = _enabled(album_id)
        new, changed, gone = _counts(album_id)
        mirror = bool(s["sync_deletions"])
        return {"add": new, "replace": changed, "remove": gone if mirror else 0, "missing": 0, "extra_files": [],
                "left_alone": [], "mirror": mirror, "no_rules": _no_rules(album_id)}


def preview_rebuild_export(ctx: RequestContext, album_id: AlbumId) -> ExportPlan:
    with fakes.lock():
        s = _enabled(album_id)
        return {"add": len(_members(album_id)), "replace": 0, "remove": len(s["copies"]), "missing": 0,
                "extra_files": [], "left_alone": [], "mirror": False, "no_rules": _no_rules(album_id)}


def _check_target(album_id: AlbumId) -> dict[str, Any]:
    s = _enabled(album_id)
    if s["target_type"] == "google_photos":
        _google_ready()
        if not _state["google"]["signed_in"]:
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, "sign in to Google Photos first",
                               {"album_id": album_id})
    return s


def _refresh(album_id: AlbumId, rebuild: bool) -> dict[str, int]:
    with fakes.lock():
        s, lib = _settings(album_id), fakes.library()
        members = _members(album_id)
        added = replaced = removed = 0
        if rebuild:
            removed = len(s["copies"])
            s["copies"] = {}
        for pid in members:
            h = lib.photos[pid].file_hash
            if pid not in s["copies"]:
                added += 1
            elif s["copies"][pid] != h:
                replaced += 1
            s["copies"][pid] = h
        if s["sync_deletions"]:
            for pid in [p for p in s["copies"] if p not in members]:
                del s["copies"][pid]
                removed += 1
        s["last_rebuild" if rebuild else "last_refresh"] = _now()
        return {"added": added, "replaced": replaced, "removed": removed}


def _job(job_type: str) -> None:
    def handler(h: JobHandle) -> dict[str, Any]:
        total = {"changed": 0, "failed": [], "added": 0, "replaced": 0, "removed": 0, "recognised": 0,
                 "put_back": 0, "extra_removed": 0, "extra_kept": 0}
        for album_id in h.params["album_ids"]:
            try:
                _check_target(album_id)
            except ServiceError as exc:
                total["failed"].append({"id": album_id, "code": str(exc.code), "reason": exc.message})
                continue
            r = _refresh(album_id, h.params["rebuild"])
            for k, v in r.items():
                total[k] += v
            total["changed"] += sum(r.values())
        return total
    runtime.jobs().register(job_type, handler)


def start_refresh_export(ctx: RequestContext, album_id: AlbumId, remove_files: list[str] | None = None) -> JobId:
    if remove_files is not None and (not isinstance(remove_files, list)
                                     or not all(isinstance(f, str) and f for f in remove_files)):
        raise invalid("remove_files", "must be a list of file paths from the Refresh preview")
    with fakes.lock():
        _check_target(album_id)
    _job("export_album")
    return runtime.jobs().submit(ctx, "export_album", {"album_ids": [album_id], "rebuild": False})


def start_rebuild_export(ctx: RequestContext, album_id: AlbumId) -> JobId:
    with fakes.lock():
        _check_target(album_id)
    _job("rebuild_album")
    return runtime.jobs().submit(ctx, "rebuild_album", {"album_ids": [album_id], "rebuild": True})


def start_refresh_all_exports(ctx: RequestContext) -> JobId:
    with fakes.lock():
        ids = sorted(a for a, s in _state["exports"].items() if s["enabled"] and a in fakes.library().albums)
    _job("export_album")
    return runtime.jobs().submit(ctx, "export_album", {"album_ids": ids, "rebuild": False})


def list_exported_albums(ctx: RequestContext, cursor: str | None = None,
                         page_size: int | None = None) -> Page[AlbumExport]:
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    with fakes.lock():
        items = [_shape(a) for a in sorted(_state["exports"])
                 if _state["exports"][a]["enabled"] and a in fakes.library().albums]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": items[start:start + size], "next_cursor": nxt, "total": len(items)}


def get_google_account(ctx: RequestContext) -> GoogleAccount:
    _google_ready()
    return copy.deepcopy(_state["google"])


def create_google_sign_in(ctx: RequestContext) -> GoogleSignInLink:
    _google_ready()
    state = uuid.uuid4().hex
    expires = (datetime.now(timezone.utc) + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _state["sign_ins"][state] = expires
    return {"auth_url": f"https://accounts.google.com/o/oauth2/v2/auth?state={state}&scope=photoslibrary.appendonly",
            "state": state, "expires": expires}


def set_google_sign_in_code(ctx: RequestContext, state: str, code: str) -> GoogleAccount:
    _google_ready()
    if state not in _state["sign_ins"]:
        raise invalid("state", "unknown or expired sign-in")
    if not isinstance(code, str) or not code:
        raise invalid("code", "the code from Google is needed")
    if code == "refused":
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "Google refused the sign-in", {"service": "google"})
    del _state["sign_ins"][state]
    _state["google"] = {"signed_in": True, "email": "operator@example.com",
                        "expires": (datetime.now(timezone.utc) + timedelta(days=180)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "needs_sign_in_again": False}
    return copy.deepcopy(_state["google"])


def delete_google_sign_in(ctx: RequestContext) -> GoogleAccount:
    _google_ready()
    _state["google"] = {"signed_in": False, "email": None, "expires": None, "needs_sign_in_again": False}
    return copy.deepcopy(_state["google"])
