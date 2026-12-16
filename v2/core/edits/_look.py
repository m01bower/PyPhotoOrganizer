"""The real C12 picture functions behind service.py: the live preview, red eyes and Auto Straighten."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import ImageSize, Page, PhotoId
from core.edits import _analyse, _draw, _rules, _store
from core.shared import runtime

if TYPE_CHECKING:  # service.py imports this module
    from core.edits.service import EyePosition, NewEdit, PreviewImage, StraightenAngle


def _active(photo_id: int) -> list[tuple[str, dict[str, Any]]]:
    return [(e["kind"], e["params"]) for e in _store.active(runtime.db().connection(), photo_id)]


def preview_edit(ctx: RequestContext, photo_id: PhotoId, edits: list[NewEdit], size: ImageSize = "screen") -> PreviewImage:
    proposed = _rules.check_proposed(edits)
    if size not in _draw.SIZES:
        raise invalid("size", "must be screen, medium or large")
    return _draw.preview(photo_id, proposed, size)  # type: ignore[return-value]


def find_red_eyes(ctx: RequestContext, photo_id: PhotoId, cursor: str | None = None,
                  page_size: int | None = None) -> Page[EyePosition]:
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    img = _draw.apply(_draw.base(photo_id), _active(photo_id))   # where a red_eye added now would apply
    eyes = _analyse.find_red_eyes(img)
    nxt = encode_cursor({"i": start + size}) if start + size < len(eyes) else ""
    return {"items": eyes[start:start + size], "next_cursor": nxt, "total": len(eyes)}  # type: ignore[typeddict-item]


def get_straighten_angle(ctx: RequestContext, photo_id: PhotoId) -> StraightenAngle:
    img = _draw.base(photo_id)
    active = _active(photo_id)
    first = next((i for i, (k, _) in enumerate(active) if k == "straighten"), len(active))
    return _analyse.straighten_angle(_draw.apply(img, active[:first]))  # type: ignore[return-value]
