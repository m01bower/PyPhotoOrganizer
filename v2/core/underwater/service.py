"""C16 Underwater fix: the contract.

What: the underwater colour fix for scuba photos: the depth model download,
dives, turning the fix on for photos or a whole dive, touch-ups, Apply to the
rest of the dive, Reset, Remove, the depth map, and the photos to check.
Why: underwater colour correction takes the operator about 20 minutes per
photo in Photoshop today; a Sea-thru-style correction with a local depth
model makes it a quick review (Spec 3, Edits saved as instructions; Spec 7,
Underwater fix).
Outcome: one photo or a whole dive is corrected, each photo measured on its
own, with sliders for touch-ups and the original file untouched.

Rules every function here follows:
- The fix is the 'underwater' edit instruction (PhotoEdits, D-06): it shows in
  core.edits.get_edits and core.edits.undo_edit takes it back like any other
  instruction. Its per-photo state (recognised, the app's own measurement,
  touched by the operator, needs a check and why, the dive) lives in
  UnderwaterState (D-07); depth maps are cache files on each machine.
- Every change to several photos is one Undo (one call, one request ID).
- With several photos, touch-ups skip photos the operator touched up by hand
  (they keep their own settings), and say how many in kept_own. With one
  photo, the touch-ups apply and the photo counts as touched up.
- Each photo keeps its own measurement; touch-ups never copy crop,
  straighten or turn.
- It runs locally on the processor, with no language model doing pixel work.
  Only the Apache-2.0 Depth Anything V2 Small model is used; it is downloaded
  the first time the fix is used.
- Videos cannot have the fix: per photo INVALID_INPUT in failed.
- Batch calls never stop on one bad photo: each bad ID is returned in
  BatchResult.failed with its code (NOT_FOUND for an unknown photo).
- Every function needs the underwater_fix feature (NOT_AVAILABLE when off).

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import BatchResult, ImageSize, JobId, Page, PhotoId, PhotoSummary
from core.shared.runtime import contract


def _impl():  # type: ignore[no-untyped-def]
    """The real code (imported on first use: it imports the shapes below)."""
    from core.underwater import _fix
    return _fix


def _model():  # type: ignore[no-untyped-def]
    """The depth model on this machine (real code)."""
    from core.underwater import _model as model
    return model


WaterType = Literal["blue_ocean", "green_lake"]


class Touchups(TypedDict):
    water_type: WaterType          # the starting point, suggested from the photo; the wrong one looks purple
    depth: int                     # 0 to 100, standard 50: how much colour far things get back
    strength: int                  # 0 to 100 percent, standard 100: the whole correction
    warmth: int                    # -100 to 100, standard 0
    tint: int                      # -100 to 100, standard 0
    brightness: int                # -100 to 100, standard 0, on top of the fix
    contrast: int                  # -100 to 100, standard 0
    saturation: int                # -100 to 100, standard 0


class TouchupsChange(TypedDict, total=False):
    """Any subset of Touchups; keys left out are not changed."""
    water_type: WaterType
    depth: int
    strength: int
    warmth: int
    tint: int
    brightness: int
    contrast: int
    saturation: int


class UnderwaterModel(TypedDict):
    downloaded: bool
    name: str                      # "Depth Anything V2 Small"
    licence: str                   # "Apache-2.0"
    size_bytes: int                # about 100 MB
    download_job_id: JobId | None  # the download running now, if any


class Dive(TypedDict):
    """Underwater photos taken with no gap longer than the dive gap. Never more than a few hundred."""
    dive_key: str
    photo_ids: list[PhotoId]       # in taken order
    first_taken: str | None
    last_taken: str | None
    gap_minutes: int               # the dive gap used


class UnderwaterFix(TypedDict):
    photo_id: PhotoId
    on: bool                       # the fix is on this photo
    recognised: bool               # the app recognises the photo as underwater
    measured: Touchups | None      # the app's own values; None until measured
    touchups: Touchups | None      # the values in use; None while the fix is off
    touched_by_operator: bool
    needs_check: bool              # "Check this one"
    check_reason: str | None
    dive_key: str | None
    depth_map_ready: bool


class UnderwaterFixResult(BatchResult):
    """Photos given the fix, and the job working out depth maps not yet made (None when all were ready)."""
    job_id: JobId | None


class TouchupResult(BatchResult):
    kept_own: int                  # photos touched up by the operator that kept their own settings


class DepthMap(TypedDict):
    """The depth estimate as a picture: light near, dark far, with its scale."""
    data: bytes
    media_type: Literal["image/webp", "image/jpeg"]
    width: int
    height: int
    near: float                    # relative distance shown as white (0.0)
    far: float                     # relative distance shown as black (1.0)


class UnderwaterCheck(TypedDict):
    photo: PhotoSummary
    reason: str                    # "Mostly open water: the distance is a guess"


@contract
def get_underwater_model(ctx: RequestContext) -> UnderwaterModel:
    """Whether the depth model is on this computer, and its size and licence.

    Why: the model is an optional download, so the installer stays small.
    Errors: NOT_AVAILABLE (underwater_fix off).
    """
    _impl().need_feature()
    return _model().get_model()  # type: ignore[no-any-return]


@contract
def start_underwater_model_download(ctx: RequestContext) -> JobId:
    """Download the depth model, with a progress bar (the first time the fix is used).

    Outcome: a job (type underwater_model_download); when it succeeds the fix can be used.
    Errors: NOT_AVAILABLE, CONFLICT (already downloaded, or a download is running);
    the job fails with EXTERNAL_FAILED when the download fails.
    """
    _impl().need_feature()
    return _model().start_download(ctx)  # type: ignore[no-any-return]


@contract
def get_dive(ctx: RequestContext, photo_id: PhotoId) -> Dive:
    """The dive a photo belongs to (Whole dive).

    Why: Whole dive fixes every photo of the dive at once; photos taken above
    water are left out. A photo not recognised as underwater is a dive of its own.
    Errors: NOT_FOUND, NOT_AVAILABLE.
    """
    _impl().need_feature()
    return _impl().get_dive(photo_id)  # type: ignore[no-any-return]


@contract
def get_dive_gap(ctx: RequestContext) -> int:
    """The longest gap, in minutes, between photos of one dive (standard 45).

    Errors: NOT_AVAILABLE.
    """
    _impl().need_feature()
    return _impl().get_dive_gap()  # type: ignore[no-any-return]


@contract
def set_dive_gap(ctx: RequestContext, minutes: int) -> int:
    """Change the dive gap. Dives are worked out again with it at once.

    Errors: INVALID_INPUT (not a whole number from 5 to 720), NOT_AVAILABLE.
    """
    _impl().need_feature()
    return _impl().set_dive_gap(ctx, minutes)  # type: ignore[no-any-return]


@contract
def get_underwater_fix(ctx: RequestContext, photo_id: PhotoId) -> UnderwaterFix:
    """One photo's fix: on or off, its measurement and touch-ups, and whether it needs a check.

    Errors: NOT_FOUND, NOT_AVAILABLE.
    """
    _impl().need_feature()
    return _impl().get_fix(photo_id)  # type: ignore[no-any-return]


@contract
def add_underwater_fix(ctx: RequestContext, photo_ids: list[PhotoId]) -> UnderwaterFixResult:
    """Turn the fix on for photos: This photo, the selection, or a whole dive (key U).

    Why: each photo is measured on its own, since subject distance changes
    from shot to shot.
    Outcome: each photo gets the 'underwater' instruction with its own
    measured values; photos that already have it are not counted. Depth maps
    not yet worked out are made by a job (type underwater_fix, with a
    progress bar), whose ID is returned. The call is one Undo step.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs), NOT_AVAILABLE,
    PRECONDITION_FAILED (the depth model is not downloaded); per photo
    NOT_FOUND, or INVALID_INPUT for a video, in failed.
    """
    _impl().need_feature()
    return _impl().add_fix(ctx, photo_ids)  # type: ignore[no-any-return]


@contract
def set_underwater_touchups(ctx: RequestContext, photo_ids: list[PhotoId],
                            touchups: TouchupsChange) -> TouchupResult:
    """Move the sliders: water type, depth, strength, warmth, tint, brightness, contrast, saturation.

    Outcome: with one photo the values apply and the photo counts as touched
    up by the operator. With several, photos touched up by hand keep their
    own settings and are counted in kept_own. Photos that already have the
    values are not counted. The call is one Undo step.
    Errors: INVALID_INPUT (empty list or changes, an unknown key, a value out
    of range), NOT_AVAILABLE; per photo NOT_FOUND, or CONFLICT when the fix is
    not on the photo, in failed.
    """
    _impl().need_feature()
    return _impl().set_touchups(ctx, photo_ids, touchups)  # type: ignore[no-any-return]


@contract
def set_underwater_touchups_for_dive(ctx: RequestContext, photo_id: PhotoId) -> TouchupResult:
    """Apply these touch-ups to the rest of the dive.

    Outcome: this photo's water type, depth, strength, warmth, tint,
    brightness, contrast and saturation are copied to the other photos of its
    dive that have the fix on. Each keeps its own measurement, crop,
    straighten and turn; photos touched up by hand keep theirs (kept_own).
    One Undo step.
    Errors: NOT_FOUND, NOT_AVAILABLE, CONFLICT (the fix is not on this photo).
    """
    _impl().need_feature()
    return _impl().set_touchups_for_dive(ctx, photo_id)  # type: ignore[no-any-return]


@contract
def restore_underwater_touchups(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Reset this photo: put the touch-ups back to what the app worked out; the fix stays on.

    Outcome: the photos use their measured values and are no longer counted
    as touched up by hand; photos already at their measured values are not counted.
    Errors: INVALID_INPUT (empty list), NOT_AVAILABLE; per photo NOT_FOUND, or
    CONFLICT when the fix is not on the photo, in failed.
    """
    _impl().need_feature()
    return _impl().restore_touchups(ctx, photo_ids)  # type: ignore[no-any-return]


@contract
def remove_underwater_fix(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Take the fix off photos (Remove).

    Outcome: the 'underwater' instruction is gone; the measurement and depth
    map are kept, so turning it on again is instant. Photos without the fix
    are not counted. One Undo step.
    Errors: INVALID_INPUT (empty list), NOT_AVAILABLE; per photo NOT_FOUND in failed.
    """
    _impl().need_feature()
    return _impl().remove_fix(ctx, photo_ids)  # type: ignore[no-any-return]


@contract
def get_depth_map(ctx: RequestContext, photo_id: PhotoId, size: ImageSize = "screen") -> DepthMap:
    """Show depth map (key M): the app's distance estimate as a picture, with its scale.

    Errors: NOT_FOUND, NOT_AVAILABLE, INVALID_INPUT (size other than screen,
    medium or large), PRECONDITION_FAILED (the depth model is not downloaded,
    or this photo's depth map has not been worked out yet: add the fix first).
    """
    _impl().need_feature()
    return _impl().get_depth_map(photo_id, size)  # type: ignore[no-any-return]


@contract
def list_underwater_checks(ctx: RequestContext, cursor: str | None = None,
                           page_size: int | None = None) -> Page[UnderwaterCheck]:
    """Photos marked Check this one, with the reason, oldest first.

    Why: when the estimate is doubtful, such as mostly open water, the operator looks.
    Errors: INVALID_INPUT (bad cursor or page size), NOT_AVAILABLE.
    """
    _impl().need_feature()
    return _impl().list_checks(cursor, page_size)  # type: ignore[no-any-return]


@contract
def approve_underwater_checks(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Looks right: clear Check this one from photos.

    Outcome: the photos leave the list; photos without the mark are not counted.
    Errors: INVALID_INPUT (empty list), NOT_AVAILABLE; per photo NOT_FOUND in failed.
    """
    _impl().need_feature()
    return _impl().approve_checks(ctx, photo_ids)  # type: ignore[no-any-return]
