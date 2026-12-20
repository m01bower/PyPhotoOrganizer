"""C10 stand-in: the ratings contract served from the shared sample library.

Follows every rule in service.py (toggle rule, unchanged values, per-photo
failures) but keeps its data in memory (core.shared.fakes) and does not
write files or audit rows.
"""
from __future__ import annotations

from typing import Literal

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, ColourLabel, Failure, Page, PhotoId
from core.ratings.service import PhotoTag, RedXList, TagCount, ToggleResult
from core.shared import fakes

COLOURS = ("Red", "Yellow", "Green", "Blue", "Purple")
MAX_IDS = 10_000


def _check_ids(photo_ids: list[PhotoId]) -> None:
    if not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")


def _apply(photo_ids: list[PhotoId], change) -> BatchResult:  # type: ignore[no-untyped-def]
    _check_ids(photo_ids)
    changed, failed = 0, []
    undo: list[tuple[int, str, object]] = []
    with fakes.lock():
        for pid in dict.fromkeys(photo_ids):
            p = fakes.library().photos.get(pid)
            if p is None:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
                continue
            before = change(p)
            if before is not None:
                changed += 1
                undo.append((pid, *before))
        if undo:
            fakes.library().applies.append({"undo": undo})
    return {"changed": changed, "failed": failed}


def set_rating(ctx: RequestContext, photo_ids: list[PhotoId], rating: int) -> BatchResult:
    if not isinstance(rating, int) or isinstance(rating, bool) or not 0 <= rating <= 5:
        raise invalid("rating", "must be 0 to 5")

    def change(p):  # type: ignore[no-untyped-def]
        if p.rating == rating:
            return None
        old, p.rating = p.rating, rating
        return ("rating", old)
    return _apply(photo_ids, change)


def set_colour_label(ctx: RequestContext, photo_ids: list[PhotoId], label: ColourLabel | None) -> BatchResult:
    if label is not None and label not in COLOURS:
        raise invalid("label", "must be Red, Yellow, Green, Blue, Purple or None")

    def change(p):  # type: ignore[no-untyped-def]
        if p.colour_label == label:
            return None
        old, p.colour_label = p.colour_label, label
        return ("colour_label", old)
    return _apply(photo_ids, change)


def _check_tag(path: str) -> str:
    if not isinstance(path, str) or not path.strip() or any(not part.strip() for part in path.split("|")):
        raise invalid("tag_paths", "a tag and each of its levels must have text")
    if path.split("|")[0] == "Albums":
        raise invalid("tag_paths", "tags under Albums are written by albums")
    return path.strip()


def add_tags(ctx: RequestContext, photo_ids: list[PhotoId], tag_paths: list[str]) -> BatchResult:
    tags = [_check_tag(t) for t in tag_paths]
    if not tags:
        raise invalid("tag_paths", "at least one tag is needed")

    def change(p):  # type: ignore[no-untyped-def]
        new = set(tags) - p.tags
        if not new:
            return None
        old = set(p.tags)
        p.tags |= new
        return ("tags", old)
    return _apply(photo_ids, change)


def remove_tags(ctx: RequestContext, photo_ids: list[PhotoId], tag_paths: list[str]) -> BatchResult:
    tags = {t.strip() for t in tag_paths}

    def change(p):  # type: ignore[no-untyped-def]
        gone = tags & p.tags
        if not gone:
            return None
        old = set(p.tags)
        p.tags -= gone
        return ("tags", old)
    return _apply(photo_ids, change)


def run_set_red_x(ctx: RequestContext, photo_ids: list[PhotoId], on: bool) -> BatchResult:
    _check_ids(photo_ids)
    lib, changed, failed = fakes.library(), 0, []
    with fakes.lock():
        for p in dict.fromkeys(photo_ids):
            if p not in lib.photos:
                failed.append(Failure(id=p, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
            elif lib.photos[p].red_x != on:
                lib.photos[p].red_x = on
                changed += 1
    return {"changed": changed, "failed": failed}


def _toggle(photo_ids: list[PhotoId], attr: str) -> ToggleResult:
    _check_ids(photo_ids)
    lib = fakes.library()
    known = [lib.photos[p] for p in dict.fromkeys(photo_ids) if p in lib.photos]
    value = not (known and all(getattr(p, attr) for p in known))

    def change(p):  # type: ignore[no-untyped-def]
        if getattr(p, attr) == value:
            return None
        setattr(p, attr, value)
        return (attr, not value)
    result = _apply(photo_ids, change)
    return {"action": "added" if value else "removed", **result}  # type: ignore[typeddict-item]


def toggle_favourite(ctx: RequestContext, photo_ids: list[PhotoId]) -> ToggleResult:
    return _toggle(photo_ids, "favourite")


def toggle_red_x(ctx: RequestContext, photo_ids: list[PhotoId]) -> ToggleResult:
    return _toggle(photo_ids, "red_x")


def undo_last_apply(ctx: RequestContext, photo_ids: list[PhotoId] | None = None) -> BatchResult:
    with fakes.lock():
        applies = fakes.library().applies
        if not applies:
            raise ServiceError(ErrorCode.CONFLICT, "there is nothing to undo")
        if photo_ids is not None and not {u[0] for u in applies[-1]["undo"]} & set(photo_ids):
            raise ServiceError(ErrorCode.CONFLICT, "that change can no longer be undone; nothing was changed")
        last = applies.pop()
        for pid, attr, old in last["undo"]:
            setattr(fakes.library().photos[pid], attr, old)
        return {"changed": len(last["undo"]), "failed": []}


def _tag_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for p in fakes.library().photos.values():
        seen: set[str] = set()
        for t in p.tags:
            parts = t.split("|")
            for i in range(1, len(parts) + 1):
                seen.add("|".join(parts[:i]))
        for t in seen:
            counts[t] = counts.get(t, 0) + 1
    return counts


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def list_tags(ctx: RequestContext, parent_path: str | None = None, cursor: str | None = None,
              page_size: int | None = None) -> Page[TagCount]:
    counts = _tag_counts()
    depth = 0 if parent_path is None else len(parent_path.split("|"))
    rows = []
    for path, n in sorted(counts.items()):
        parts = path.split("|")
        if len(parts) != depth + 1 or (parent_path and not path.startswith(parent_path + "|")):
            continue
        rows.append({"tag_path": path, "name": parts[-1], "count": n,
                     "has_children": any(k.startswith(path + "|") for k in counts)})
    return _page(rows, cursor, page_size)


def find_tags(ctx: RequestContext, text: str, match: Literal["name", "path", "branch"] = "name",
              cursor: str | None = None, page_size: int | None = None) -> Page[TagCount]:
    if not text or not text.strip():
        raise invalid("text", "type something to search for")
    t = text.strip().lower()
    counts = _tag_counts()
    rows = []
    for path, n in sorted(counts.items()):
        name = path.split("|")[-1]
        ok = (match == "name" and t in name.lower()) or (match == "path" and t in path.lower()) or \
             (match == "branch" and (path.lower() == t or path.lower().startswith(t + "|")))
        if ok:
            rows.append({"tag_path": path, "name": name, "count": n,
                         "has_children": any(k.startswith(path + "|") for k in counts)})
    return _page(rows, cursor, page_size)


def list_photo_tags(ctx: RequestContext, photo_id: PhotoId) -> list[PhotoTag]:
    p = fakes.get_photo(photo_id)
    return [{"tag_path": t, "origin": "operator", "album_id": None} for t in sorted(p.tags)]


def get_colour_label_names(ctx: RequestContext) -> dict[str, str]:
    return dict(fakes.library().colour_label_names)


def set_colour_label_names(ctx: RequestContext, names: dict[str, str]) -> dict[str, str]:
    for k, v in names.items():
        if k not in COLOURS:
            raise invalid("names", f"{k} is not a colour label")
        if len(v) > 40:
            raise invalid("names", "a name can have at most 40 characters")
    lib = fakes.library()
    for k, v in names.items():
        if v.strip():
            lib.colour_label_names[k] = v.strip()
        else:
            lib.colour_label_names.pop(k, None)
    return dict(lib.colour_label_names)


def list_red_x_photos(ctx: RequestContext, cursor: str | None = None, page_size: int | None = None) -> RedXList:
    marked = sorted((p for p in fakes.library().photos.values() if p.red_x), key=lambda p: (p.taken or "", p.photo_id))
    page = _page([fakes.summary(p) for p in marked], cursor, page_size)
    reasons = [{"photo_id": p["photo_id"], "reason": "marked", "kept_photo_id": None, "kept_name": None,
                "title": None, "file_size": 3_100_000, "marked": None} for p in page["items"]]
    return {"photos": page, "count": len(marked), "total_bytes": 3_100_000 * len(marked), "reasons": reasons}


def delete_red_x_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    _check_ids(photo_ids)
    changed, failed = 0, []
    with fakes.lock():
        lib = fakes.library()
        for pid in dict.fromkeys(photo_ids):
            p = lib.photos.get(pid)
            if p is None:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
            elif not p.red_x:
                failed.append(Failure(id=pid, code=str(ErrorCode.CONFLICT), reason="the photo no longer has the red X"))
            else:
                p.stage = "in_vault"
                lib.vault[pid] = lib.photos.pop(pid)
                changed += 1
    return {"changed": changed, "failed": failed}


def set_photo_text(ctx: RequestContext, photo_ids: list[PhotoId], title: str | None = None,
                   caption: str | None = None) -> BatchResult:
    if title is None and caption is None:
        raise invalid("title", "give a title, a caption or both")
    for field, value, most in (("title", title, 200), ("caption", caption, 2000)):
        if value is not None and (not isinstance(value, str) or len(value.strip()) > most):
            raise invalid(field, f"text of at most {most} characters")
    _check_ids(photo_ids)
    new = {k: (v.strip() or None) for k, v in (("title", title), ("caption", caption)) if v is not None}
    changed, failed, undo = 0, [], []
    with fakes.lock():
        for pid in dict.fromkeys(photo_ids):
            p = fakes.library().photos.get(pid)
            if p is None:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
                continue
            before = [(pid, k, getattr(p, k)) for k, v in new.items() if getattr(p, k) != v]
            for _, k, _ in before:
                setattr(p, k, new[k])
            if before:
                changed += 1
                undo += before
        if undo:
            fakes.library().applies.append({"undo": undo})
    return {"changed": changed, "failed": failed}
