"""C12 Edits: the contract.

What: edits kept as a list of instructions on each photo (Quick Fix, Auto
Enhance, red-eye, straighten, crop, brightness, contrast, saturation), the
live preview while a slider moves, Undo and Redo, Back to the original,
quarter turns, and the Apply rotations utility.
Why: Picasa-style quick fixes are fast and safe; the archive file is never
changed, so any edit can be changed or removed later (Spec 3, Edits saved as
instructions; Spec 7, Edit view).
Outcome: every view, thumbnail and export shows the edited photo, while the
original file stays untouched.

Rules every function here follows:
- Edits are instructions (PhotoEdits rows, in order, D-06), kept in the
  database and written by the write job (C6) into the photo's private XMP
  section. They are never written into the archive file's pixels.
- Changes are saved as they are made; there is no Save button. Each change
  raises the photo's thumbnail version, so its small and medium thumbnails
  are rebuilt and browsers fetch the new ones.
- One call is one Undo step, however many photos it changed (its request
  ID). undo_edit on any of those photos takes the change back on all of them.
  A new change after Undo drops the steps that could be redone.
- Undo, Redo, remove and Back to the original only remove or bring back
  instructions.
- Quarter turns are not instructions: they set the photo's orientation flag
  (D-06), and are part of the same Undo steps. Small-angle straightening is
  an instruction (the angle).
- The underwater fix is the 'underwater' instruction, added and changed only
  through core.underwater, which calls run_set_underwater (CC-004: C16 no
  longer writes PhotoEdits); it shows in get_edits and Undo takes it back
  like any other instruction.
- The drawing maths for Quick Fix, Auto Enhance, red-eye and the underwater
  fix live in core/shared/edit_maths.py, so thumbnails (C7) match the preview.
- Videos cannot be edited: per photo INVALID_INPUT in failed.
- Batch calls never stop on one bad photo: each bad ID is returned in
  BatchResult.failed with its code (NOT_FOUND for an unknown photo).
- Edits have no Features page switch.

Instruction settings (params) by kind:
- quick_fix, auto_enhance: {} (no settings).
- red_eye: {"eyes": [{"x", "y", "radius"}]}, fractions 0..1 of the width and
  height; found by find_red_eyes plus any the operator clicked.
- straighten: {"angle": -45.0..45.0} degrees, clockwise positive; the angled
  edges are cropped away.
- crop: {"shape": free | as_taken | square | 4:3 | 3:2 | 7:5 | 16:9,
  "orientation": wide | tall, "left", "top", "right", "bottom"} with the
  edges as fractions 0..1 (left < right, top < bottom).
  A perspective crop (CC-049) also has "corners": [[x, y] x 4], fractions
  0..1 of the photo upright with nothing drawn, top left first and clockwise
  round a convex four-sided shape; that shape is drawn square and flat, as
  large as its longer top or bottom side by its longer left or right side.
  Its shape is "free" and its edges are the corners' bounds (set by the
  engine). Saving one (add_edit or update_edit) puts it first in the list
  and takes off the photo's straighten and any other crop, in the same Undo
  step: the squared print is level and is the crop. A straighten added later
  is drawn on the squared picture.
- brightness, contrast, saturation: {"amount": -100..100}.
- Edits made on an iPhone (CC-058): a straighten or crop the engine made from Apple's edit record
  (or the iPhone's edited copy) also has "source": "iphone", and is named "... · From iPhone".
  Changing one in the edit view makes it the operator's own. The iPhone's turn is part of the
  orientation flag; EditList.iphone says what else the iPhone did (looks only noted) and asks the
  question when the iPhone and the operator changed the same kind (set_iphone_edits_choice).

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Any, Literal, NotRequired, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import BatchResult, ImageSize, JobId, Page, PhotoId, PhotoSummary
from core.shared.runtime import contract

EditKind = Literal["quick_fix", "auto_enhance", "red_eye", "straighten", "crop", "brightness", "contrast",
                   "saturation", "underwater"]
"""'underwater' is listed so get_edits can show it; only core.underwater adds or changes it."""

RotationKind = Literal["quarter_turns", "straighten"]

CropSuggestionKind = Literal["corners", "border", "framing"]
CropShape = Literal["free", "as_taken", "square", "4:3", "3:2", "7:5", "16:9"]
CropOrientation = Literal["wide", "tall"]


class NewEdit(TypedDict):
    """An instruction to add, or one entry of a proposed list for preview_edit."""
    kind: EditKind
    params: dict[str, Any]         # by kind, see the module docstring


class Edit(TypedDict):
    edit_id: int
    kind: EditKind
    name: str                      # as the edit view lists it: "Crop 4:3", "Brightness +20",
                                   # "Crop free · From iPhone"
    position: int                  # 1 = applied first
    params: dict[str, Any]
    from_iphone: bool              # made from the photo's iPhone edits (CC-058)


IPhoneHow = Literal["record", "compared", "none"]
IPhoneAnswer = Literal["iphone", "mine"]


class IPhoneEdits(TypedDict):
    """What the photo's edits made on an iPhone became (CC-058)."""
    notes: list[str]               # looks the iPhone applied that are only noted: ["Vivid", "Light"]
    how: IPhoneHow                 # read from Apple's record, or worked out from the iPhone's edited copy
    question: str | None           # Needs review: the iPhone and you changed the same kind


class IPhoneOutcome(TypedDict):
    """run_apply_iphone_edits: photos whose iPhone edits changed, photos sent to Needs review, and
    photos whose iPhone edits were already as recorded."""
    changed: list[PhotoId]
    asked: list[PhotoId]
    same: list[PhotoId]


class EditList(TypedDict):
    """Everything the edit view's list needs for one photo."""
    photo_id: PhotoId
    edits: list[Edit]              # active instructions, in the order they are applied
    quarter_turns: int             # orientation flag: 0 to 3 clockwise quarter turns from the file as imported
    iphone: IPhoneEdits | None     # the photo's iPhone edits (CC-058); None when it has none
    can_undo: bool
    can_redo: bool
    undo_steps: int                # how many changes undo_edit can take back one after another: a screen that
                                   # remembers it knows whether the newest is still its own (CC-090)


class PreviewImage(TypedDict):
    """A drawn preview. The same shape as core.images.service ImageData, without the etag
    (a preview is never cached)."""
    data: bytes
    media_type: Literal["image/webp", "image/jpeg"]
    width: int
    height: int


class EyePosition(TypedDict):
    x: float                       # fractions 0..1 of the width and height
    y: float
    radius: float
    confidence: float              # 0..1


class StraightenAngle(TypedDict):
    angle: float                   # degrees, clockwise positive; 0.0 when the photo looks level
    confident: bool                # False: no clear horizon or edge was found


class CropParams(TypedDict):
    """A crop instruction's settings, ready for add_edit or update_edit (CC-028)."""
    shape: CropShape
    orientation: CropOrientation
    left: float                    # fractions 0..1 of the crop tool's picture (see find_crop_suggestions)
    top: float
    right: float
    bottom: float
    corners: NotRequired[list[list[float]]]   # a perspective crop (CC-049): four [x, y] fractions of the
                                   # photo upright with nothing drawn, top left first and clockwise; the
                                   # edges are then the corners' bounds


class CropSuggestion(TypedDict):
    """One "Crop for me" suggestion (CC-028)."""
    kind: CropSuggestionKind       # corners: empty corners after straightening; border: a scan's
                                   # border; framing: a better composition
    crop: CropParams
    angle: float | None            # border only: set the photo's straighten to this angle (0.0: none)
                                   # before the crop; None leaves the straighten as it is
    reason: str                    # plain words: "Finds the print and squares it"
    print_corners: NotRequired[list[list[float]]]   # border only (CC-044): the print's four corners, top
                                   # left first and clockwise, as [x, y] fractions of the photo upright
                                   # (before any straighten); it may be no rectangle (seen at an angle)


class CropSuggestions(TypedDict):
    photo_id: PhotoId
    angle: float                   # the straighten angle the corners and framing crops were worked out for
    suggestions: list[CropSuggestion]   # corners first, then border, then framing (own shape first)
    notes: list[str]               # what was looked for and not found, or cannot be done yet:
                                   # "No print with clear edges was found."


class RotationPreview(TypedDict):
    """What Apply rotations would do."""
    files: int                     # files that would be rewritten
    quarter_turns: int             # of them, files turned (JPEGs re-encoded at quality 100)
    straightens: int               # of them, files straightened and saved at maximum quality
    sample: list[PhotoSummary]     # up to 20 of the photos


@contract
def get_edits(ctx: RequestContext, photo_id: PhotoId) -> EditList:
    """The instructions on one photo, its quarter turns, and whether Undo and Redo can act.

    Why: the edit view lists every change by name, each with its own remove button.
    Errors: NOT_FOUND.
    """
    from core.edits import _edits
    return _edits.get_edits(ctx, photo_id)


@contract
def add_edit(ctx: RequestContext, photo_ids: list[PhotoId], edit: NewEdit) -> BatchResult:
    """Add one instruction to the end of each photo's list (key Q Quick Fix, or a tool in the edit view);
    a perspective crop goes first instead, in place of the straighten and any other crop (CC-049).

    Why: quick edits are one click on a photo or on a selection in the grid.
    Outcome: each photo has the instruction; thumbnails are rebuilt; the
    whole call is one Undo step.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs, unknown kind,
    the 'underwater' kind (use core.underwater), settings missing or out of
    range); per photo NOT_FOUND, or INVALID_INPUT for a video, in failed.
    """
    from core.edits import _edits
    return _edits.add_edit(ctx, photo_ids, edit)


@contract
def update_edit(ctx: RequestContext, photo_id: PhotoId, edit_id: int, params: dict[str, Any]) -> EditList:
    """Change one instruction's settings, such as a slider let go or a crop corner dropped.

    Why: while the slider moves the screen calls preview_edit; when it is let
    go the new value is saved here.
    Outcome: the instruction has the new settings (one Undo step); setting the
    values it already has changes nothing. Returns the photo's list.
    Errors: NOT_FOUND (photo, or an instruction not active on this photo),
    INVALID_INPUT (settings wrong for the kind), CONFLICT (an 'underwater'
    instruction: use core.underwater).
    """
    from core.edits import _edits
    return _edits.update_edit(ctx, photo_id, edit_id, params)


@contract
def remove_edit(ctx: RequestContext, photo_id: PhotoId, edit_id: int) -> EditList:
    """Take one instruction off a photo (its remove button in the list).

    Outcome: the instruction no longer applies (one Undo step). Returns the photo's list.
    Errors: NOT_FOUND (photo, or an instruction not active on this photo).
    """
    from core.edits import _edits
    return _edits.remove_edit(ctx, photo_id, edit_id)


@contract
def undo_edit(ctx: RequestContext, photo_id: PhotoId) -> BatchResult:
    """Undo the newest edit change on this photo (Ctrl+Z), on every photo that change touched.

    Why: a change to several photos is one Undo.
    Outcome: the instructions and turns are as they were before that change;
    "changed" counts the photos put back. The step can be redone with restore_edit.
    Errors: NOT_FOUND, CONFLICT (nothing to undo on this photo).
    """
    from core.edits import _edits
    return _edits.undo_edit(ctx, photo_id)


@contract
def restore_edit(ctx: RequestContext, photo_id: PhotoId) -> BatchResult:
    """Redo: bring back the newest undone change on this photo, on every photo it touched.

    Outcome: the change applies again; "changed" counts the photos.
    Errors: NOT_FOUND, CONFLICT (nothing to redo: none undone, or a newer
    change was made after the Undo).
    """
    from core.edits import _edits
    return _edits.restore_edit(ctx, photo_id)


@contract
def delete_edits(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Back to the original: remove every instruction and quarter turn from the photos.

    Outcome: each photo shows as its original file again; photos with no
    edits and no turns are not counted. The whole call is one Undo step.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs); per photo NOT_FOUND in failed.
    """
    from core.edits import _edits
    return _edits.delete_edits(ctx, photo_ids)


@contract
def preview_edit(ctx: RequestContext, photo_id: PhotoId, edits: list[NewEdit],
                 size: ImageSize = "screen") -> PreviewImage:
    """Draw the photo with a proposed list of instructions, while a slider moves.

    Why: the picture updates as the slider moves, with no refresh button
    (about every 150 ms; only the newest request counts) (SD-12).
    Outcome: the image bytes, WebP or JPEG, at the size asked for (screen by
    default), with the photo's quarter turns applied. Nothing is saved.
    Errors: NOT_FOUND, INVALID_INPUT (a video, an unknown kind, settings out of
    range, size other than screen, medium or large), EXTERNAL_FAILED (the
    original file cannot be read).
    """
    from core.edits import _look
    return _look.preview_edit(ctx, photo_id, edits, size)


@contract
def find_red_eyes(ctx: RequestContext, photo_id: PhotoId, cursor: str | None = None,
                  page_size: int | None = None) -> Page[EyePosition]:
    """Find red eyes in a photo automatically (the red-eye tool).

    Why: aimed at older flash photos and scans; the operator then clicks any it missed.
    Outcome: the positions found, most certain first (an empty page when none).
    Nothing is saved: the screen adds a red_eye instruction with the positions kept.
    Errors: NOT_FOUND, INVALID_INPUT (a video).
    """
    from core.edits import _look
    return _look.find_red_eyes(ctx, photo_id, cursor, page_size)


@contract
def get_straighten_angle(ctx: RequestContext, photo_id: PhotoId) -> StraightenAngle:
    """Auto Straighten: the angle that levels the horizon or a crooked scan.

    Outcome: the suggested angle; nothing is saved (the screen adds or updates
    a straighten instruction with it).
    Errors: NOT_FOUND, INVALID_INPUT (a video).
    """
    from core.edits import _look
    return _look.get_straighten_angle(ctx, photo_id)


@contract
def find_crop_suggestions(ctx: RequestContext, photo_id: PhotoId, kinds: list[CropSuggestionKind] | None = None,
                          angle: float | None = None, shape: CropShape | None = None,
                          orientation: CropOrientation | None = None) -> CropSuggestions:
    """Crop for me: suggested crops the operator can accept or adjust (CC-028).

    Why: trimming the empty corners after straightening, cropping a photo of a print to the print,
    or framing the subject well by hand is slow (operator, 2026-12-17).
    Outcome: for one photo, suggestions of the kinds asked for (all three when kinds is None):
    corners (offered whenever the photo is straightened: the largest crop with no empty corner,
    in the photo's shape or the crop shape chosen; exact geometry, fast), border (a print lying
    on a desk or a scanner: the straight crop inside it, the angle that squares it and its four
    corners; none when no print has clear edges, never a guess, CC-044; a print that is turned or
    seen at an angle gets a perspective crop with its corners and angle 0.0 instead, CC-049) and
    framing (the faces, else the most eye-catching part, on the thirds or in the centre, never
    cutting a face, in the photo's own shape and 4:3, 3:2, 16:9 and square). Each crop is given
    as fractions of the crop tool's picture: the photo upright, drawn with every active
    instruction but its crop, straightened by angle (the photo's saved straighten angle when
    None; a border suggestion's own angle for that suggestion). Save it as the photo's crop after
    its straighten (a perspective crop puts itself first and takes the straighten off). shape and orientation are the crop shape chosen in
    the crop tool (the photo's crop's shape when None). Nothing is saved; no file is written.
    Errors: NOT_FOUND, INVALID_INPUT (a video, an unknown kind, shape or orientation, an empty
    kinds list, angle outside -45..45), EXTERNAL_FAILED (the file cannot be read).
    """
    from core.edits import _autocrop
    return _autocrop.find_crop_suggestions(ctx, photo_id, kinds, angle, shape, orientation)


@contract
def update_orientation(ctx: RequestContext, photo_ids: list[PhotoId], quarter_turns: int) -> BatchResult:
    """Turn photos by quarter turns clockwise from where each is now (key R: 1; left: 3; half: 2).

    Why: a 90 or 180 degree turn is lossless as the orientation flag (D-06);
    it is logged and written into the file by the write job (C6). With the
    Rotate the pixels setting on, the write job turns the picture itself
    losslessly instead, keeping the prior file.
    Outcome: each photo's flag is turned; the call is one Undo step; thumbnails rebuilt.
    Errors: INVALID_INPUT (quarter_turns not 1, 2 or 3, empty list, more than
    10,000 IDs); per photo NOT_FOUND in failed.
    """
    from core.edits import _edits
    return _edits.update_orientation(ctx, photo_ids, quarter_turns)


@contract
def preview_apply_rotations(ctx: RequestContext, kinds: list[RotationKind],
                            photo_ids: list[PhotoId] | None = None) -> RotationPreview:
    """What Apply rotations would write into the files: how many and a sample.

    Why: the utility (Archive maintenance, and right-click in the viewer)
    shows its effect first.
    Outcome: counts for the photos given, or the whole archive when photo_ids is None.
    Errors: INVALID_INPUT (no kind, an unknown kind, an empty list).
    """
    from core.edits import _rotations
    return _rotations.preview_apply_rotations(ctx, kinds, photo_ids)


@contract
def start_apply_rotations(ctx: RequestContext, kinds: list[RotationKind],
                          photo_ids: list[PhotoId] | None = None) -> JobId:
    """Write stored rotations into the files themselves (the Apply rotations utility).

    Why: some people want the files fixed for viewers that ignore the flag.
    Outcome: a job (type apply_rotations, can pause and resume) that turns
    the pixels and straightens them into a new revision (JPEGs re-encoded at
    quality 100), keeping each original in the Prior Revision Archive and logging each
    change so it can be undone. Applied instructions and turns are then
    cleared from the photos. Its result is a BatchResult with files that
    could not be written in failed.
    Errors: INVALID_INPUT (no kind, an unknown kind, an empty list).
    """
    from core.edits import _rotations
    return _rotations.start_apply_rotations(ctx, kinds, photo_ids)


# --- Engine-only functions (CC-004) --------------------------------------------------------------

@contract
def run_set_underwater(ctx: RequestContext, photo_ids: list[PhotoId], params: dict[str, Any] | None,
                       params_by_photo: dict[PhotoId, dict[str, Any] | None] | None = None) -> BatchResult:
    """Set, change or remove the 'underwater' instruction of photos (called by core.underwater, C16).

    Why: edits own PhotoEdits; the underwater fix is one of its instructions,
    so C16 hands its touch-ups (water type, strength, the touch-up settings)
    over rather than writing the table itself (CC-004 item 18).
    Outcome: with params, each photo has one active 'underwater' instruction
    with those params (added at the end of its list when it had none); with
    None, the instruction is removed. params_by_photo gives a photo its own
    params (or None) instead of params, so a fix measured per photo is still
    one call (CC-005 item 6). Each change raises the thumbnail version; one
    call is one Undo step. Photos already so are not counted.
    Engine-only. Errors: INVALID_INPUT (empty list, params not an object,
    params_by_photo not an object of objects or naming a photo not in
    photo_ids); per photo NOT_FOUND, INVALID_INPUT (a video) in failed.
    """
    from core.edits import _edits
    return _edits.set_underwater(ctx, photo_ids, params, params_by_photo)


@contract
def run_apply_iphone_edits(ctx: RequestContext, photo_ids: list[PhotoId], session_id: str | None = None
                           ) -> IPhoneOutcome:
    """Make each photo's edits made on an iPhone its own instructions, "From iPhone" (CC-058).

    Why: an iPhone keeps the original and records its edits beside it (Apple's .AAE, or the
    Adjustments.plist in Mylio's .myb); the archive keeps the original, so the edits become
    instructions and the file is never changed.
    Outcome: from the photo's newest iPhone edit record (else its edited copy, IMG_E1234.* or the
    FullSizeRender in the .myb, compared with the photo at a reduced size), its turn, straighten and
    crop become the photo's iPhone edits; looks are only noted. The same record again changes nothing;
    a newer one replaces only the iPhone's edits, never the operator's. When the iPhone changed a kind
    the operator also changed here (crop, straighten or turn), nothing changes and the photo goes to
    Needs review (issue 'iphone_edits') with a plain question. Photos without iPhone sidecars, or whose
    record and edited copy cannot be read, are in none of the lists. One Undo step. session_id: the
    import doing it (its outcome counts the photos). Called by the import and at engine start.
    Engine-only. Errors: INVALID_INPUT (not a list of at most 10,000 photo IDs).
    """
    from core.edits import _iphone_apply
    return _iphone_apply.apply(ctx, _iphone_apply.check_photo_ids(photo_ids), session_id)  # type: ignore[return-value]


@contract
def set_iphone_edits_choice(ctx: RequestContext, photo_ids: list[PhotoId], use: IPhoneAnswer) -> BatchResult:
    """Answer Needs review's question about iPhone edits (CC-058).

    Why: when the iPhone and the operator both changed the crop, straighten or turn of a photo, only the
    operator can say which stays.
    Outcome: "iphone" puts the iPhone's edits in place of the operator's of those kinds (one Undo step);
    "mine" keeps the operator's and leaves the iPhone's as they were. The question goes either way, and
    the same iPhone record never asks again.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs, use not iphone or mine); per photo NOT_FOUND
    (no question about iPhone edits) in failed.
    """
    from core.edits import _iphone_apply
    return _iphone_apply.answer(ctx, photo_ids, use)
