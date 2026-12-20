"""C10 Ratings, tags and flags: the contract.

What: star ratings, colour labels, tags, favourite and red X on photos, a
photo's title and caption (CC-004), and Delete marked photos.
Why: the operator rates, labels, tags and flags from the grid, the preview,
the evidence panel and phones, and every one of them must behave the same
(Spec 3, Filter bar: Ratings, colour labels, tags and flags; Spec 7, Keys).
Outcome: one set of functions for every screen. Each change is saved in the
database at once, recorded through the audit route, and written into the
photo's file later by the write job (C6).

Rules every function here follows:
- Ratings, labels, tags and flags belong to the photo (photo_id), so they
  survive new revisions.
- Batch calls never stop on one bad photo: each bad ID is returned in
  BatchResult.failed with its code (NOT_FOUND for an unknown photo).
- Setting a value a photo already has is not a change: it is neither
  counted nor recorded.
- The selection toggle rule (toggle_favourite, toggle_red_x): if every photo
  given already has the flag it is removed from all; otherwise it is added to
  all. There is no separate "clear".
- Ratings and colour labels need the ratings_labels feature; tags need the
  tags feature (NOT_AVAILABLE when off). Favourite and red X are core.
- One call is one Undo step (its request ID).
- A rating, label or tag change on up to filter_defaults.immediate_write_limit
  photos (200; videos excluded) starts the write job at once; larger changes
  wait for the scheduled write job.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import BatchResult, ColourLabel, Page, PhotoId, PhotoSummary
from core.contracts.errors import invalid
from core.ratings import _apply, _flags, _labels, _tree
from core.ratings._common import COLOURS
from core.shared import runtime
from core.shared.features import require_feature
from core.shared.runtime import contract


class ToggleResult(BatchResult):
    """A toggle's result: whether the flag was added to all or removed from all."""
    action: Literal["added", "removed"]


class TagCount(TypedDict):
    tag_path: str            # full hierarchy, '|' between levels: "Trips|Italy|Venice"
    name: str                # the last level: "Venice"
    count: int               # photos with this tag or a tag below it
    has_children: bool


class PhotoTag(TypedDict):
    tag_path: str
    origin: Literal["operator", "imported", "album"]
    album_id: int | None     # the album that wrote it, for album tags


class RedXReason(TypedDict):
    """Why one photo has the red X, for grouping the last look (CC-012)."""
    photo_id: PhotoId
    reason: Literal["similar", "copy", "marked"]   # a similar shot or copy whose group kept another photo; else marked with D
    kept_photo_id: PhotoId | None                  # the photo kept instead (similar, copy)
    kept_name: str | None                          # its title, else its file name
    title: str | None
    file_size: int | None                          # bytes of its archive file; None while it waits for approval
    marked: str | None                             # when it got the red X (ISO 8601)


class RedXList(TypedDict):
    """The last look before Delete marked photos."""
    photos: Page[PhotoSummary]
    count: int
    total_bytes: int
    reasons: list[RedXReason]   # one per photo of this page, in the same order (CC-012)


@contract
def set_rating(ctx: RequestContext, photo_ids: list[PhotoId], rating: int) -> BatchResult:
    """Give photos a star rating, 1 to 5, or 0 to remove the stars.

    Why: stars are the main way to pick the best photos (keys 1 to 5, 0).
    Outcome: each photo has the rating; changed photos are queued to have
    xmp:Rating written into the file.
    Errors: INVALID_INPUT (rating outside 0..5, empty list, more than 10,000
    IDs), NOT_AVAILABLE (ratings_labels off); per photo NOT_FOUND in failed.
    """
    if not isinstance(rating, int) or isinstance(rating, bool) or not 0 <= rating <= 5:
        raise invalid("rating", "must be 0 to 5")
    require_feature(runtime.db(), "ratings_labels")
    return _apply.apply(ctx, "rating", photo_ids, _apply.mark_plan("rating", rating))


@contract
def set_photo_text(ctx: RequestContext, photo_ids: list[PhotoId], title: str | None = None,
                   caption: str | None = None) -> BatchResult:
    """Give photos a title, a caption or both (CC-004 item 17).

    Why: titles and captions are typed in the details panel, and check-in
    (L5) compares them with what comes back from another program.
    Outcome: each photo has the text given; None leaves that field as it is,
    and "" clears it. Text is trimmed. Changed photos are queued to have
    their title and caption written into the file (C6); one call is one Undo
    step. Title and caption have no Features page switch.
    Errors: INVALID_INPUT (title and caption both None, a title over 200 or a
    caption over 2,000 characters, empty list, more than 10,000 IDs); per
    photo NOT_FOUND in failed.
    """
    if title is None and caption is None:
        raise invalid("title", "give a title, a caption or both")
    values: dict[str, str | None] = {}
    for field, value in (("title", title), ("caption", caption)):
        if value is None:
            continue
        if not isinstance(value, str) or len(value.strip()) > _apply.TEXT_FIELDS[field]:
            raise invalid(field, f"text of at most {_apply.TEXT_FIELDS[field]} characters")
        values[field] = value.strip() or None
    return _apply.apply(ctx, "text", photo_ids, _apply.text_plan(values))


@contract
def set_colour_label(ctx: RequestContext, photo_ids: list[PhotoId], label: ColourLabel | None) -> BatchResult:
    """Give photos a colour label (Red, Yellow, Green, Blue, Purple) or None to remove it.

    Why: labels mark working sets ("Red = To print"); their display names are
    a setting, the stored value is always the colour.
    Outcome: each photo has the label; changed photos are queued to have
    xmp:Label written.
    Errors: INVALID_INPUT (unknown label), NOT_AVAILABLE (ratings_labels off);
    per photo NOT_FOUND in failed.
    """
    if label is not None and label not in COLOURS:
        raise invalid("label", "must be Red, Yellow, Green, Blue, Purple or None")
    require_feature(runtime.db(), "ratings_labels")
    return _apply.apply(ctx, "colour_label", photo_ids, _apply.mark_plan("colour_label", label))


@contract
def add_tags(ctx: RequestContext, photo_ids: list[PhotoId], tag_paths: list[str]) -> BatchResult:
    """Add tags to photos. A tag path uses '|' between levels ("Family|Anna").

    Why: tags are keywords that travel with the file (IPTC Keywords, XMP
    dc:subject and lr:hierarchicalSubject).
    Outcome: each photo has every tag (origin operator); "changed" counts
    photos that gained at least one tag. Filter albums that use tags are
    re-checked by C9.
    Errors: INVALID_INPUT (empty tag, a level that is empty, a path starting
    with the reserved root "Albums|"), NOT_AVAILABLE (tags off); per photo
    NOT_FOUND in failed.
    """
    tags = _tag_list(tag_paths)
    return _apply.apply(ctx, "add_tags", photo_ids, _apply.add_plan(tags))


@contract
def remove_tags(ctx: RequestContext, photo_ids: list[PhotoId], tag_paths: list[str]) -> BatchResult:
    """Remove tags from photos.

    Outcome: the tags are gone from the photos in the app at once and from
    the files at the next write.
    Errors: NOT_AVAILABLE (tags off); per photo NOT_FOUND, or CONFLICT when the
    tag was written by a protected album (remove the photo from the album
    instead).
    """
    tags = _tag_list(tag_paths, adding=False)
    return _apply.apply(ctx, "remove_tags", photo_ids, _apply.remove_plan(ctx, tags))


@contract
def run_set_red_x(ctx: RequestContext, photo_ids: list[PhotoId], on: bool) -> BatchResult:
    """Set or clear the red X as part of something else the engine does (a restore, a rejection): audited, and
    never an Undo step of its own, so Ctrl+Z goes on with the operator's own last change (CC-090).

    Errors: INVALID_INPUT (empty list); per photo NOT_FOUND in failed.
    """
    return _flags.set_red_x(ctx, photo_ids, on)


@contract
def toggle_favourite(ctx: RequestContext, photo_ids: list[PhotoId]) -> ToggleResult:
    """Turn favourite on or off for photos, by the selection toggle rule (key F). One step of undo_last_apply (CC-090).

    Outcome: all photos have favourite on, or all have it off; action says which.
    Errors: INVALID_INPUT (empty list); per photo NOT_FOUND in failed.
    """
    return _flags.toggle(ctx, photo_ids, "favourite")  # type: ignore[return-value]


@contract
def toggle_red_x(ctx: RequestContext, photo_ids: list[PhotoId]) -> ToggleResult:
    """Turn the red X on or off for photos, by the selection toggle rule (key X). One step of undo_last_apply (CC-090).

    Why: the red X means "throw away"; nothing is deleted until Delete marked photos.
    Outcome: all photos have the red X, or none do; action says which.
    Errors: INVALID_INPUT (empty list); per photo NOT_FOUND in failed.
    """
    return _flags.toggle(ctx, photo_ids, "red_x")  # type: ignore[return-value]


@contract
def undo_last_apply(ctx: RequestContext, photo_ids: list[PhotoId] | None = None) -> BatchResult:
    """Undo the newest rating, colour label or tag change made by this user.

    Why: an Apply on a large selection is one action and can be taken back.
    Outcome: every value that change set is put back, recorded as a new
    change that undoes it.
    photo_ids: the photos the caller means; when the newest change touched
    none of them, nothing is changed (CC-089).
    Errors: CONFLICT (nothing to undo, not these photos, or a later change has
    touched the same photos and values).
    """
    return _apply.undo_last(ctx, photo_ids)


@contract
def list_tags(ctx: RequestContext, parent_path: str | None = None, cursor: str | None = None,
              page_size: int | None = None) -> Page[TagCount]:
    """The tag tree one level at a time: the top level when parent_path is None.

    Outcome: tags in name order with their photo counts.
    Errors: INVALID_INPUT (bad cursor or page size), NOT_AVAILABLE (tags off).
    """
    require_feature(runtime.db(), "tags")
    return _tree.list_level(parent_path, cursor, page_size)


@contract
def find_tags(ctx: RequestContext, text: str, match: Literal["name", "path", "branch"] = "name",
              cursor: str | None = None, page_size: int | None = None) -> Page[TagCount]:
    """Find tags as the operator types: by the last level's name, anywhere in the
    path, or everything under a branch.

    Errors: INVALID_INPUT (empty text), NOT_AVAILABLE (tags off).
    """
    require_feature(runtime.db(), "tags")
    return _tree.find(text, match, cursor, page_size)


@contract
def list_photo_tags(ctx: RequestContext, photo_id: PhotoId) -> list[PhotoTag]:
    """Every tag on one photo, for the details panel (never more than a few hundred).

    Errors: NOT_FOUND.
    """
    return _tree.photo_tags(photo_id)  # type: ignore[return-value]


@contract
def get_colour_label_names(ctx: RequestContext) -> dict[str, str]:
    """The operator's display name for each colour label ("Red": "To print"); colours with
    no name are left out."""
    return _labels.get_names()


@contract
def set_colour_label_names(ctx: RequestContext, names: dict[str, str]) -> dict[str, str]:
    """Name the colour labels. An empty name removes it.

    Errors: INVALID_INPUT (a key that is not a colour, a name over 40 characters).
    """
    return _labels.set_names(ctx, names)


@contract
def list_red_x_photos(ctx: RequestContext, cursor: str | None = None,
                      page_size: int | None = None) -> RedXList:
    """Every photo with the red X, for the last look before deleting (Delete marked photos).

    Outcome: the photos, oldest first, with their count and total size, and why each
    one is marked (CC-012).
    """
    return _flags.list_marked(cursor, page_size)  # type: ignore[return-value]


@contract
def delete_red_x_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Move photos that have the red X to the delete vault.

    Why: the operator unticks any photo to keep in the last look, so only the
    IDs given are deleted.
    Outcome: each photo is moved to the delete vault (restorable until the
    vault is purged); its record and history are kept.
    Errors: per photo NOT_FOUND, or CONFLICT when it no longer has the red X.
    """
    return _flags.delete_marked(ctx, photo_ids)


def _tag_list(tag_paths: list[str], adding: bool = True) -> list[str]:
    """Checked tag paths without repeats; INVALID_INPUT for none. Needs the tags feature.
    Only added tags are refused under the Albums root: an album tag may be removed (unless protected)."""
    if not isinstance(tag_paths, list) or not tag_paths:
        raise invalid("tag_paths", "at least one tag is needed")
    tags = list(dict.fromkeys(_apply.check_tag(t, adding) for t in tag_paths))
    require_feature(runtime.db(), "tags")
    return tags
