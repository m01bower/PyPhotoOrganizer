"""Shared data shapes, defined once (Spec 5, Data shapes).

What: typed dictionaries for everything that crosses more than one module's
contract. A module's own shapes live in its service.py.
Why: inputs and outputs are plain data that converts straight to JSON, so the
same contract serves the desktop, a browser, a phone and later MCP. The web
layer (C17) generates TypeScript types from these.
Outcome: one definition of a photo, an album, a date, a page and a job.

Rules:
- Only str, int, float, bool, None, list and dict (and these TypedDicts).
- Dates and times are ISO 8601 strings.
- IDs: photo_id, album_id, filter_id, job_id, root_id are ints; session_id is
  a str (it is today's ImportSession key).
- No database rows, file handles or file paths.
"""
from __future__ import annotations

from typing import Generic, Literal, NotRequired, TypedDict, TypeVar

T = TypeVar("T")

PhotoId = int
AlbumId = int
FilterId = int
JobId = int
RootId = int
SessionId = str
PersonId = int
"""A person whose photos the archive keeps (People, CC-004). 1 is the operator."""

Precision = Literal["year", "month", "day", "time"]
DateSource = Literal["camera", "iptc", "xmp", "video", "gps", "sidecar", "filename", "folder",
                     "neighbours", "os", "operator"]
DateUnknown = Literal["before_1900", "before_1950", "no_idea"]
"""A date a person decided is not known (CC-082): Before 1900, Old photo (before 1950), No idea at all."""
ColourLabel = Literal["Red", "Yellow", "Green", "Blue", "Purple"]
ReviewStatus = Literal["Pending", "Corrected", "Reorganized", "Approved", "NoDate", "Archived"]
PhotoStage = Literal["queued", "archived", "in_vault"]
"""Where a photo is: waiting for approval (review on), in the archive, or deleted to the vault."""
MediaKind = Literal["photo", "video"]
JobState = Literal["queued", "running", "paused", "cancelling", "succeeded", "failed", "cancelled",
                   "interrupted"]
Feature = Literal["review_before_archive", "date_names", "similar_photos", "map_places", "holidays",
                  "ratings_labels", "tags", "underwater_fix", "write_into_files", "google_photos_export"]
IssueKind = Literal[
    "no_date", "partial_date", "dates_disagree", "sidecar_conflict", "likely_duplicate", "similar_stack",
    "before_1900", "places_disagree", "midnight", "lone_date", "batch_stamped_time", "stale_sidecar",
    "sidecar_date_from_modified", "unset_clock", "impossible_date", "outlier", "metadata_conflict",
    "underwater_check", "iphone_edits", "small_picture",
    "damaged_file"]                # CC-103: a photo or video copied as it is, part of its file damaged
"""The PhotoIssues kinds (D-05). Each module adds and clears only its own."""
ImageSize = Literal["phone", "small", "medium", "large", "screen", "full"]
"""Thumbnail sizes (phone is the ~10 KB WebP for phones, SD-13), the screen-size
preview, and full size (made on demand when zooming in, SD-16)."""


class Page(TypedDict, Generic[T]):
    """One page of a list. next_cursor is '' on the last page; total is given when cheap to count."""
    items: list[T]
    next_cursor: str
    total: NotRequired[int | None]


class Failure(TypedDict):
    """One item a batch could not change, and why."""
    id: int | str
    code: str            # an ErrorCode value
    reason: str


class BatchResult(TypedDict):
    """Result of every batch change: how many changed, plus any that failed and why.
    Items that already had the value count as neither changed nor failed."""
    changed: int
    failed: list[Failure]


class TakenDate(TypedDict):
    """A taken date. value is ISO 8601 at its precision: '2019', '2019-06', '2019-06-14',
    '2019-06-14T18:32:05'. It is camera local time; utc_offset is given when known.
    is_limit means the date is only an upper limit ("before <value>")."""
    value: str
    precision: Precision
    utc_offset: NotRequired[str | None]
    source: DateSource
    is_limit: NotRequired[bool]


class PhotoSummary(TypedDict):
    """What a grid cell needs. Used in every grid and list of photos."""
    photo_id: PhotoId
    file_name: str                 # the current file name in the archive (or the original name while queued)
    media_kind: MediaKind
    taken: TakenDate | None        # None: no date
    rating: int                    # 0 to 5; 0 = no stars
    colour_label: ColourLabel | None
    favourite: bool
    red_x: bool
    review_status: ReviewStatus | None   # None: not in Needs review
    date_level: int | None         # 1 to 5
    stage: PhotoStage
    thumbnail_version: int         # part of the thumbnail address, with the file hash
    file_hash: str                 # the current revision's hash (thumbnail address; SD-13)
    has_issue: bool                # at least one open PhotoIssues row: the grid's issue badge (CC-004); a date
                                   # question is open only until the date is settled (CC-068)
    is_edited: bool                # has edits: an active edit instruction, or a turn or flip of its own (CC-040)
    stack_id: int | None           # its open similar group (stack); None when not in a stack (CC-004)
    title: NotRequired[str | None]    # the photo's title (XMP-dc:Title, IPTC ObjectName), shown under the
                                      # thumbnail when asked for; given by every grid list (CC-071)
    caption: NotRequired[str | None]  # its caption (description), so several photos' captions compare (CC-071)
    date_unknown: NotRequired[DateUnknown | None]  # a person decided the date is not known (CC-082); taken is
                                                   # then 1900 (year) for the two eras, None for no_idea
    live_motion_id: NotRequired[PhotoId | None]  # a Live Photo: its motion clip, played by holding the photo
                                      # (videoPlayPath); the grid's LIVE badge (CC-075)
    duration_seconds: NotRequired[float | None]  # a video's length, "▶ 0:42" on its thumbnail (CC-075)
    motion_without_photo: NotRequired[bool]  # a Live Photo's motion whose photo was never found (CC-075)
    damaged: NotRequired[bool]     # its file was copied as it is, part of it damaged: the thumbnail's warning mark
                                   # (CC-103); stays after Keep, as the file is still damaged


class DateFound(TypedDict):
    """One date found for a photo, as the evidence panel shows it."""
    value: str
    precision: Precision
    family: DateSource
    label: str
    role: Literal["candidate", "limit", "ignored"]
    points: float | None
    is_conflict: bool
    note: str | None


class PlaceInfo(TypedDict):
    latitude: float | None
    longitude: float | None
    precision: Literal["exact", "estimated", "area", "operator"]
    method: Literal["camera", "neighbour", "track", "place_name", "saved_place", "area", "operator"]
    country: str | None
    region: str | None
    city: str | None


class CopyInfo(TypedDict):
    """Another copy of this photo found at import."""
    original_folder: str
    original_filename: str
    session_id: SessionId
    kept: bool


class PhotoDetail(TypedDict):
    """The summary plus everything the details and evidence panels show."""
    summary: PhotoSummary
    dates_found: list[DateFound]
    date_score: int | None
    tags: list[str]                # tag paths, '|' between levels
    albums: list[AlbumId]
    place: PlaceInfo | None
    original_folder: str | None    # the folder as it was read at import (history, never used to find a file)
    also_found_in: list[str]
    session_id: SessionId | None
    camera: str | None
    lens: str | None
    width: int | None
    height: int | None
    title: str | None
    caption: str | None
    edits: list[str]               # names of the active edit instructions, in order
    copies: list[CopyInfo]
    issues: list[IssueKind]        # PhotoIssues kinds (CC-004)
    damage: NotRequired[str | None]  # Details' "Damaged file" line: what is wrong with its file, in plain words, as
                                     # the import said it (core.shared.damage); None when whole (CC-103)


class Album(TypedDict):
    album_id: AlbumId
    name: str
    parent_id: AlbumId | None
    membership: Literal["hand_picked", "filter"]   # "filter" is a smart album: it owns its rules (CC-018)
    group_by: list[str]
    write_tags: bool
    is_protected: bool
    is_pinned: bool
    export_enabled: bool
    export_shape: Literal["one_folder", "tree"]
    target_type: Literal["folder", "meural", "google_photos"] | None
    owner_id: int
    photo_count: int
    shared_with: list[PersonId]    # who can see it besides the operator (CC-019); stored only until 4.0


class Person(TypedDict):
    """Someone whose photos the archive keeps (CC-004, D-39). No logins in version 2: a person is a
    name that import sources, photos and the filters' owner rule point at."""
    person_id: PersonId
    name: str
    is_operator: bool              # person 1, the archive's operator
    created: str


class JobStatus(TypedDict):
    job_id: JobId
    type: str
    state: JobState
    progress_done: int
    progress_total: int | None
    message: str | None
    result: dict | None            # for batch jobs: a BatchResult plus job-specific totals
    errors: list[Failure]
    created: str
    started: str | None
    finished: str | None


class FeatureState(TypedDict):
    feature: Feature
    on: bool


class StepProgress(TypedDict):
    """One call of an import step (CC-001): files moved on to the next step, files still
    waiting for this step, and files that failed it (their step becomes 'failed')."""
    done: int
    remaining: int
    failed: list[Failure]
