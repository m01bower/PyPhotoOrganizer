"""C7 Thumbnails and images: the contract.

What: thumbnails at grid, strip and phone sizes, the screen-size and
full-size image of a photo, the address a browser caches them under, the
Rebuild thumbnails utility, and the size of this machine's thumbnail cache.
Why: browsers cannot show HEIC or TIFF, and a grid of 38,000 photos must
scroll smoothly on a desktop, in a browser and on a phone (Spec 5, Data
shapes; Stack decisions SD-12, SD-13, SD-16; Spec 7, Grid and Utilities).
Outcome: every screen gets images the same way: bytes in a format every
browser shows, with edit instructions already applied, never the original
file.

Rules every function here follows:
- Images are always WebP or JPEG, keeping the colour profile; the phone size
  is a WebP of about 10 KB (SD-13). Original files never cross the contract.
- Edit instructions (C12) and the orientation flag are applied; badges (red X,
  stars, colour, favourite, edited, stack, review level) are not drawn in:
  screens draw them from PhotoSummary.
- A thumbnail's address is the file hash plus the thumbnail version (D-12), so
  a browser may keep it for ever; any edit or turn raises the version.
- ImageData.data is raw bytes: the one non-JSON value in a contract. The web
  layer (C17) sends it as the response body with media_type as its type and
  etag as its ETag, never inside JSON.
- The live edit preview, drawn while a slider moves, belongs to C12.
- The thumbnail cache is per machine (D-09): it is rebuilt, never migrated.
- Images are core: no Features page switch.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import ImageSize, JobId, PhotoId
from core.shared.runtime import contract
from core.contracts.shapes import BatchResult  # CC-001


def _impl():  # type: ignore[no-untyped-def]
    """The real code (imported on first use: it imports the shapes below)."""
    from core.images import _images
    return _images


class LiveFinding(TypedDict):
    """One thing Check my library found about Live Photos (CC-084): dates.LibraryFinding without check."""
    finding_id: str
    kind: str                       # live_motion_alone, live_video_missing, live_photo_missing
    title: str
    detail: str
    count: int
    photo_ids: list[PhotoId]
    examples: list[str]             # up to 5 file names
    fix: str | None                 # None: the app cannot fix it itself
    what_to_do: str | None


class ImageData(TypedDict):
    """An image ready to send to a browser. data is the only bytes value in any contract."""
    data: bytes
    media_type: Literal["image/webp", "image/jpeg"]
    width: int
    height: int
    etag: str                # file hash, thumbnail version and size: unchanged image, unchanged etag


class ThumbnailAddress(TypedDict):
    """What a screen needs to build a thumbnail address it can cache for ever."""
    photo_id: PhotoId
    file_hash: str
    thumbnail_version: int
    sizes: list[ImageSize]   # the sizes get_thumbnail serves


class VideoFile(TypedDict):
    """A video's own file, for the web layer to stream with range requests (CC-070).

    path is an absolute path on this machine: the web layer serves it at GET/HEAD /video/<photo_id>
    and it is never stored or shown (the CC-004a exception for files the web layer serves)."""
    path: str
    size: int                # bytes
    media_type: str          # "video/mp4", "video/quicktime", "video/webm", ... from the file's type


VideoSize = Literal["small", "full"]
"""A converted video's size (CC-075): small is at most 720 pixels on its shorter side (hold-to-play, the
grid); full keeps the video's own size (the large view)."""


class VideoPlayback(TypedDict):
    """How a video can play (CC-075). media_type is the file's type with its codecs
    ('video/mp4; codecs="hvc1.1.6.L120.90, mp4a.40.2"'), for the screen to ask its browser (canPlayType,
    MediaCapabilities); plays_in_app says whether the desktop app's own Chromium plays it (never HEVC, AVI
    or WMV); can_convert whether a playable copy can be made here (the computer's ffmpeg can), served at
    videoPlayPath(photo_id, size) with converted_media_type. Codecs are ffmpeg's names ("hevc", "h264");
    None when unknown (no ffmpeg)."""
    photo_id: PhotoId
    media_type: str
    video_codec: str | None
    audio_codec: str | None
    width: int | None
    height: int | None
    duration_seconds: float | None
    plays_in_app: bool
    can_convert: bool
    converted_media_type: str


VideoConverterState = Literal["ready", "not_found", "no_hevc", "no_h264", "no_aac"]
"""The computer's ffmpeg (CC-075): ready; not on this computer; or there but unable to read HEVC, or to write
H.264, or AAC sound."""


class VideoConverter(TypedDict):
    """The video converter: the computer's own ffmpeg (nothing is bundled). platform says which computer
    the engine runs on ("linux", "windows", "mac", "other"), so the screen gives the right way to get it."""
    state: VideoConverterState
    platform: Literal["linux", "windows", "mac", "other"]


class ConvertedVideo(TypedDict):
    """A video converted to H.264/AAC MP4 for playing (CC-075), for the web layer only: whole is the
    finished clip from memory (served with range requests), else chunks streams it as it is made
    (a fragmented MP4, so playback starts at once)."""
    media_type: str
    whole: bytes | None
    chunks: Iterator[bytes] | None


class LivePairing(TypedDict):
    """What pairing Live Photos found this time (CC-075): new pairs by Apple's content identifier and
    by name and time, clips whose photo was not found (all of them), and identifiers or names that could
    mean more than one pair, left unpaired."""
    identifier: int
    name_and_time: int
    not_found: int
    ambiguous: int


class FileInfoRow(TypedDict):
    """One field of a file, as All file information shows it (CC-072): ExifTool's field name and its value
    in words (binary data as "(binary data, N bytes)", never its bytes)."""
    name: str
    value: str


class FileInfoGroup(TypedDict):
    """The fields of one family under a plain heading ("Camera (EXIF)", "GPS", "Sidecar: IMG_1.xmp ...").
    family is ExifTool's family name ("EXIF", "GPS", "IPTC", "XMP", "MakerNotes", "QuickTime", "File",
    "Composite", ...) or "Sidecar"."""
    heading: str
    family: str
    rows: list[FileInfoRow]


class FileInfo(TypedDict):
    """Every metadata field of a photo's or video's file (CC-072). from_file: read just now from the file;
    False when the file could not be read (its disk not connected) and the groups are what was read at import,
    with note saying why in plain words. No path of the file or its folder is ever given."""
    photo_id: PhotoId
    file_name: str
    from_file: bool
    note: str | None
    groups: list[FileInfoGroup]


class ThumbnailCacheInfo(TypedDict):
    """This machine's thumbnail cache."""
    used_bytes: int
    files: int
    limit_mb: int            # the oldest-used thumbnails are dropped past this size


@contract
def get_thumbnail(ctx: RequestContext, photo_id: PhotoId, size: ImageSize) -> ImageData:
    """A photo's thumbnail at a grid, strip or phone size.

    Why: grids, film strips and single photos on the map show thumbnails; the
    phone size keeps a phone grid fast on a slow connection.
    Outcome: the thumbnail from this machine's cache, made first if missing or
    out of date. Videos give a frame. Photos in the delete vault still have one
    until the vault is purged.
    Errors: INVALID_INPUT (size screen or full: use get_image; unknown size),
    NOT_FOUND (no such photo, or its file was purged), EXTERNAL_FAILED (the file
    could not be read), PRECONDITION_FAILED (its storage root has no location
    on this machine).
    """
    return _impl().get_thumbnail(ctx, photo_id, size)


@contract
def get_image(ctx: RequestContext, photo_id: PhotoId, size: Literal["screen", "full"] = "screen") -> ImageData:
    """A photo drawn at screen size for the large view, or at full size when zooming in.

    Why: the large view and the zoom need more than a thumbnail, in a format
    the browser shows (SD-16); full size is made on demand.
    Outcome: a JPEG or WebP with the edit instructions applied.
    Errors: INVALID_INPUT (unknown size), NOT_FOUND (no such photo, or its file
    was purged), EXTERNAL_FAILED (the file could not be read),
    PRECONDITION_FAILED (its storage root has no location on this machine).
    """
    return _impl().get_image(ctx, photo_id, size)


@contract
def get_thumbnail_address(ctx: RequestContext, photo_id: PhotoId) -> ThumbnailAddress:
    """The hash and thumbnail version a photo's thumbnail address is built from.

    Why: a screen that holds only a photo ID (a map pin, a link) needs the
    address before asking for the image; grids get it in PhotoSummary.
    Outcome: the current file hash and thumbnail version.
    Errors: NOT_FOUND.
    """
    return _impl().get_thumbnail_address(ctx, photo_id)


@contract
def get_video(ctx: RequestContext, photo_id: PhotoId) -> VideoFile:
    """A video's current file, to play in the large view and in its own window (CC-070).

    Why: a video in the grid must play with normal controls; the browser seeks
    by asking for parts of the file, so the web layer serves it with range
    requests at GET/HEAD /video/<photo_id>, never under /api.
    Outcome: the file the photo's images are drawn from (the archive copy, the
    delete vault copy, or the staging copy while it waits for approval), read
    only, as it is: no conversion. Whether the browser can decode it (HEVC on
    Linux often not) is for the screen to find out and explain.
    Errors: NOT_FOUND (no such photo, or erased), INVALID_INPUT (not a video),
    PRECONDITION_FAILED (its storage root has no location on this machine),
    EXTERNAL_FAILED (the file is not there now: its disk is not connected).
    """
    return _impl().get_video(ctx, photo_id)


@contract
def get_video_playback(ctx: RequestContext, photo_id: PhotoId) -> VideoPlayback:
    """What a video's file holds and how it can play (CC-075).

    Why: the app's Chromium cannot play HEVC (newer iPhones), AVI or WMV; a browser such as Safari
    can play some of them itself. The screen asks its browser with media_type and plays the original
    when it can, else the converted copy.
    Outcome: read only (ffmpeg reads the file's description); nothing is converted here.
    Errors: as get_video (NOT_FOUND, INVALID_INPUT, PRECONDITION_FAILED, EXTERNAL_FAILED).
    """
    return _impl().get_video_playback(ctx, photo_id)


@contract
def get_converted_video(ctx: RequestContext, photo_id: PhotoId, size: VideoSize = "small") -> ConvertedVideo:
    """A video, or a Live Photo's motion, converted on play to H.264/AAC MP4 (CC-075).

    Why: so every video plays inside the app, and a Live Photo's motion plays on a press and hold.
    Outcome: served by the web layer at GET videoPlayPath(photo_id, size), streaming while ffmpeg
    converts (playback starts before the conversion ends). Converted clips are kept in memory only, the
    most recently used first, up to about 300 MB, while the engine runs; nothing is written to disk; the
    original is never changed.
    Errors: as get_video; NOT_AVAILABLE (the computer's own ffmpeg is missing or cannot convert:
    "Open in my video player", and how to get ffmpeg; see get_video_converter),
    EXTERNAL_FAILED (ffmpeg could not read the file).
    """
    return _impl().get_converted_video(ctx, photo_id, size)


@contract
def get_video_converter(ctx: RequestContext) -> VideoConverter:
    """Whether this computer's own ffmpeg can convert videos for playing (CC-075): Settings › General.

    Why: nothing is bundled; a person without ffmpeg is told what it is and how to get it, and one
    installed while the app runs is used without a restart.
    Outcome: read only; judged by what ffmpeg lists (`-decoders`, `-encoders`: reads HEVC, writes H.264
    with libx264, libopenh264 or a working hardware encoder, and AAC), not by its version; looked for again
    on every call until found, and again when the program file changes.
    Errors: none.
    """
    return _impl().get_video_converter(ctx)


@contract
def get_file_info(ctx: RequestContext, photo_id: PhotoId) -> FileInfo:
    """Every metadata field in a photo's or video's file: All file information (Ctrl+I, CC-072).

    Why: the details panel shows the dates and a few fields; the operator also
    wants to inspect everything a file says (EXIF, IPTC, XMP, GPS, maker notes,
    QuickTime) and what its sidecars said.
    Outcome: the photo's current file (the archive copy, the delete vault copy,
    or the staging copy while it waits) read now with ExifTool, strictly read
    only (nothing is written, its dates are left alone), grouped by family under
    plain headings, then one group per sidecar as read at import. When the file
    cannot be read (its disk not connected, no location on this computer,
    ExifTool missing) the groups are what was read from it at import, and note
    says so. Never a path.
    Errors: NOT_FOUND (no such photo, or erased), INVALID_INPUT (not a photo ID).
    """
    return _impl().get_file_info(ctx, photo_id)


@contract
def start_rebuild_thumbnails(ctx: RequestContext, photo_ids: list[PhotoId] | None = None) -> JobId:
    """Rebuild thumbnails for some photos, or for the whole archive when photo_ids is None.

    Why: the Rebuild thumbnails utility (Archive maintenance) remakes a cache
    that was cleared, damaged, or made before a change in how thumbnails look.
    Outcome: a job that remakes every size for each photo, in batches; photos
    whose file cannot be read are listed in the job's failed.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs).
    """
    return _impl().start_rebuild_thumbnails(ctx, photo_ids)


@contract
def get_thumbnail_cache(ctx: RequestContext) -> ThumbnailCacheInfo:
    """How much space this machine's thumbnail cache uses, and its limit."""
    return _impl().get_thumbnail_cache(ctx)


@contract
def set_thumbnail_cache_limit(ctx: RequestContext, limit_mb: int) -> ThumbnailCacheInfo:
    """Set this machine's thumbnail cache limit in megabytes (100 to 1,000,000).

    Outcome: past the limit, the thumbnails used longest ago are dropped; they
    are made again when next needed.
    Errors: INVALID_INPUT (outside 100..1,000,000).
    """
    return _impl().set_thumbnail_cache_limit(ctx, limit_mb)


# --- Engine-only functions (CC-001) -----------------------------------------
# Called by other engine modules, never by screens: C17 does not publish run_
# functions. Import steps work on one session in batches of `limit` files:
# they take files whose ImportStaging.step is the step before theirs, and set
# it to their own, so a step can be called again after a restart and simply
# continues. The import job (C1) calls each step until remaining is 0.


@contract
def run_make_thumbnails(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Make the thumbnail sizes of newly filed or changed photos now, so the grid shows them at once (C5 calls this after filing; C12 after an edit).

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    return _impl().run_make_thumbnails(ctx, photo_ids)


@contract
def run_get_edit_state(ctx: RequestContext, photo_id: PhotoId, upright: bool = False) -> str:
    """What a photo's exported copy must show: "" when the photo shows exactly as its file (no edit
    instruction and no turn of its own: a copy is the file's bytes), otherwise a short fingerprint of
    its turn and edit instructions that changes whenever they change (CC-029). upright (CC-080, Turn
    photos upright for old photo frames): a photo with neither whose file is shown by a camera
    orientation flag other than 1 gives "upright:<flag>", since its copy is drawn upright.

    Why: album export (L1) tells a copy made before an edit from one made after it, as it does for revisions.
    Engine-only. Errors: NOT_FOUND, EXTERNAL_FAILED (the file could not be read),
    PRECONDITION_FAILED (its storage root has no location on this machine).
    """
    return _impl().run_get_edit_state(ctx, photo_id, upright)


@contract
def run_pair_live_photos(ctx: RequestContext) -> LivePairing:
    """Pair Live Photos not paired yet: a still and its motion clip become one item (CC-075).

    Why: called by the import after filing (stage "Pairing Live Photos") and once at engine start for
    photos imported before; safe to run again (only new pairs are added).
    Engine-only. Errors: none of its own.
    """
    return _impl().run_pair_live_photos(ctx)


@contract
def run_check_live_photo_pairs(ctx: RequestContext) -> list[LiveFinding]:
    """What Check my library (dates.start_check_archive, part Live Photos are paired) finds about Live
    Photos, as dates.LibraryFinding without its check: [] when every one is whole (CC-084).

    Why: a Live Photo is two files; the operator is told when the still or its short video is not there.
    Outcome: nothing changes. live_motion_alone: short videos whose photo was never imported;
    live_video_missing: Live Photos whose short video is in the delete vault or gone while the photo is not;
    live_photo_missing: the other way round.
    Engine-only. Errors: none of its own.
    """
    return _impl().run_check_live_photo_pairs(ctx)


@contract
def run_forget_thumbnails(ctx: RequestContext, file_hashes: list[str]) -> int:
    """Drop the cached thumbnails of these files: their rows on every machine and this machine's
    files. Returns how many cache rows went.

    Why: a photo forgotten completely (vault.start_forget_deleted_photos, CC-041) leaves no record,
    so a file imported again later is drawn afresh as a new photo.
    Engine-only (CC-041). Errors: INVALID_INPUT (not a list of hashes).
    """
    return _impl().run_forget_thumbnails(ctx, file_hashes)


@contract
def run_write_edited_copy(ctx: RequestContext, photo_id: PhotoId, destination: str, upright: bool = False) -> str:
    """Write the photo at full size exactly as the app shows it to destination, an absolute file path (CC-029).

    Why: every copy handed outside the app (export, check-out, album and photo-frame copies, Google
    Photos) must look as the photo does in the app; the original file is never changed.
    Outcome: with edits or a turn, the full-size file is decoded, every instruction drawn (turns, crop,
    straighten, red-eye, sliders, Quick Fix, Auto Enhance, underwater fix) and written in the file's own
    format (JPEG quality 95) upright with orientation flag 1, keeping its EXIF (dates, GPS, camera) and
    colour profile; its embedded XMP is left out. Without (and for videos and RAW files) the file's bytes
    are copied; with upright (CC-080) a photo without them whose file has a camera orientation flag
    other than 1 is drawn upright with flag 1 too, for picture frames that ignore the flag. Returns
    run_get_edit_state's value for what was written.
    Engine-only. Errors: INVALID_INPUT (destination not absolute), NOT_FOUND, EXTERNAL_FAILED (the file
    could not be read or the copy written), PRECONDITION_FAILED (no location on this machine).
    """
    return _impl().run_write_edited_copy(ctx, photo_id, destination, upright)
