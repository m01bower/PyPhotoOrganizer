"""C1 Import scan and sidecars, and the import job: the contract.

What: the import itself (start, preview, history), the import sources, the
import settings (file endings, sidecar endings, speed, folder names to skip),
and the evidence read at import: every tag value, every sidecar and the event
clues of a photo.
Why: the Import window (Spec 7: Start an import, Running, Import history) and
the evidence panel need one way to start an import, follow it and look back at
it; Spec 3 steps 1 and 2 keep every value read so nothing is lost. C1 owns the
import job, which runs steps 1 to 10 in order through C2, C3, C4 and C5 (D-31).
Outcome: one call starts an import from any number of sources; every file found,
whatever became of it, is listed in Import history with its status, and the
raw evidence behind every photo can be shown.

Rules every function here follows:
- An import is one job (type "import"). It makes one import session per
  source, because each session records one source device (ImportSession).
  Pause, Stop and progress go through core.jobs.service; the session's totals
  through get_import_session.
- Every file found gets a row with a status (D-02): Unpaired (sidecar with no
  photo), Skipped (not a type the app reads, or a video with Skip videos),
  Filtered (failed the photo filter, C2), Staged (read and hashed, being
  processed), NotKept (another copy of its group was kept), Queued (waiting
  for approval, review on), Approved, Archived, Rejected. A file the import
  could not finish keeps its status and has a problem; it is "failed".
- A file is referred to by file_id (its ImportStaging row) until it has a
  photo; a photo by photo_id. Photo IDs exist from the moment a copy group is
  formed (D-01), so photos waiting for approval have one.
- Paths: only add_import_source takes a folder, as text from the folder
  picker (D-30). It is checked and stored as a source root and never comes
  back out. Everything else uses root_id, session_id, file_id and photo_id.
  original_folder in results is the folder as it was read, for history only.
- Originals: Copy (default) leaves them; Move deletes an original only after
  its archive copy has been read back and matches, and only after the whole
  import has finished. Failed, skipped and waiting files, locked cards and
  read-only folders are only copied.
- Review before archive is chosen per source for each import and defaults to
  the Features page value. Asking for review while the feature is off is
  NOT_AVAILABLE.
- Evidence is raw: written once at import and never changed.
- Settings: setting a value it already has is not a change.
- Folder-tree albums (CC-008, opt-in since CC-064): an album is made from a
  source's folders only when its make_album choice is on; it is off until
  the operator ticks it. It is one album, named after the source, with no
  sub-albums: its photos show under folder headings (filters group level
  "folder"), as the tree on the drive. Importing the source again adds to
  the same album. Each photo is tagged with its folder path from the top
  folder, every level, dates too ("Xmas|2025", "My Homes|NH"). With it off no album is made and no folder name becomes
  a tag; folder words are still kept as event clues. When another album
  already has the name (D-23), preview says so (album_clash) and
  start_import refuses with CONFLICT until the operator renames the source
  or chooses add_to_album.
- Import is one-time (CC-077): after an import a source is never looked at
  again by itself. Watched folders are chosen one by one
  (add_watched_folder), each with its own album, Copy or Move, owner, wait
  for approval and schedule choice; start_watched_folders looks only at them.
- Owners (CC-004, D-39): each source records whose photos it holds (a
  person from settings.list_people; the operator by default). The archive
  gives each photo it files its source's owner; changing a source's owner
  later changes only photos imported after that.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import BatchResult, JobId, MediaKind, Page, PersonId, PhotoId, RootId, SessionId, StepProgress
from core.shared.runtime import contract

FileId = int
"""One file found by an import (an ImportStaging row)."""

FileStatus = Literal["Unpaired", "Skipped", "Filtered", "Staged", "NotKept", "Queued", "Approved",
                     "Archived", "Rejected"]
ExportedKind = Literal["exported_copy", "edited_elsewhere", "new_version"]
"""A file an import found that this library exported (CC-080, its birth certificate): exported_copy (bytes
or pixels as the app wrote them), edited_elsewhere (changed in another program since: "Keep as a new
version of this photo" is offered, checkout.approve_new_version), new_version (kept as that)."""
OriginalsMode = Literal["copy", "move"]
ImportSpeed = Literal["background", "normal", "full"]
"""Background about 25% of the cores, Normal about 50% (default), Full all but one; all at low
priority. A scheduled overnight import uses the whole machine (a schedule option, D-22)."""
SourceKind = Literal["card", "folder", "phone"]
SessionState = Literal["running", "paused", "waiting_for_approval", "finished", "failed", "cancelled",
                       "interrupted"]
EvidenceOrigin = Literal["file", "sidecar", "filename", "folder", "os"]
SidecarKind = Literal["xmp", "aae", "dop", "cos", "on1", "pp3", "takeout_json", "picasa_ini", "myb", "iphone_render",
                      "other"]
"""iphone_render: Apple's edited copy IMG_E1234.* beside IMG_1234.*, used only for the edits (CC-058)."""
ClueType = Literal["folder_word", "keyword", "xmp_event", "album", "picasa_event"]


class ImportSource(TypedDict):
    """A camera card, folder or phone the operator imports from (a source root, D-09)."""
    root_id: RootId
    name: str
    kind: SourceKind
    is_reachable: bool             # found on this machine now
    last_imported: str | None      # when the last import from it started
    new_photo_count: int | None    # files not seen before; None when not reachable
    review_first: bool             # the Wait for my approval tick's starting value (the Features page)
    owner_id: PersonId             # whose photos it holds (CC-004); 1, the operator, by default
    make_album: bool               # "Make an album from its folders", as chosen at its last import; off until the
                                   # operator ticks it (CC-064)
    not_imported_count: NotRequired[int | None]  # files its last import could not import (failed, or not a picture)
                                   # and no import brought in: never counted in new_photo_count (CC-103); None when
                                   # not reachable
    skipped_last_time_count: NotRequired[int | None]  # files the photo filter left out last time (What to skip, size
                                   # rules): not in new_photo_count; each import checks them again (CC-103)
    last_problems: NotRequired[LastProblems | None]  # its newest ended import's problems; None when it had none


class LastProblems(TypedDict):
    """A source's newest ended import and how many problems it had (CC-103): "Last time: 5 problems · Show them"."""
    session_id: SessionId
    count: int


class SourceChoice(TypedDict):
    root_id: RootId
    review_first: NotRequired[bool]          # default: the Features page value
    make_album: NotRequired[bool]            # make an album from its folders (CC-064); default: the source's
                                             # make_album. start_import remembers the value given.
    add_to_album: NotRequired[int]           # the album_clash album the operator chose to add these photos to
                                             # (CC-064); without it a clash is CONFLICT before anything is read


class ImportRequest(TypedDict):
    """What the Start an import view sends."""
    sources: list[SourceChoice]
    originals: NotRequired[OriginalsMode]    # default "copy"
    skip_videos: NotRequired[bool]           # default False
    include_subfolders: NotRequired[bool]    # default True
    skip_folder_names: NotRequired[list[str]]  # default: the skipped_folder_names setting
    min_file_size: NotRequired[int | None]   # bytes; default: the photo filter's minimum (C2)
    speed: NotRequired[ImportSpeed]          # default: the import_speed setting


class SourcePreview(TypedDict):
    root_id: RootId
    name: str
    photos: int
    videos: int
    sidecars: int
    unpaired_sidecars: int
    skipped: int                   # not photos or videos (documents, Thumbs.db, RAW), and videos with Skip videos
    already_imported: int          # brought in from this place before; an estimate until the files are hashed
    not_imported_before: NotRequired[int]  # files its last import could not import (CC-103): not in photos, videos
                                   # or to_import; passed by while unchanged (Try again in Import history)
    skipped_before: NotRequired[int]  # files the photo filter left out last time: not in photos, videos or
                                   # to_import; checked again with this import's settings, imported if they pass
    straight_to_archive: int
    waiting_for_approval: int
    new_album: str | None          # the folder-tree album the import will make; None when make_album is off (CC-064)
    album_folders: int             # folders below the source, shown as the tree inside new_album (CC-008, CC-064);
                                   # counted whether or not make_album is on
    make_album: bool               # the "Make an album from its folders" choice in effect (CC-064)
    album_name: str                # what that album is called: the source's name, or the name of the album
                                   # an earlier import of this source made (found by its folder) (CC-064)
    album_clash: AlbumClash | None  # another album already has that name (D-23): ask before importing (CC-064)
    bytes: int                     # the size of the photos and videos to import (CC-008)


class AlbumClash(TypedDict):
    """An album, not made from this source, that already has the name its album would get (CC-064)."""
    album_id: int
    name: str
    kind: Literal["hand_picked", "filter"]   # its photos are added (hand-picked) or its rules widened (smart)


WatchedAlbumMode = Literal["none", "album", "folder_tree"]
"""none: no album. album: into the album picked (album_id). folder_tree: an album with the folder's name, its
new subfolders becoming the album's folders with path tags (CC-064's rules)."""
WatchedWhen = Literal["schedule", "manual"]
"""schedule: looked at by the Watched folders schedules and by Run now. manual: only by Run now."""


class WatchedFolder(TypedDict):
    """A folder chosen under Utilities › Watched folders, with its own settings (CC-077)."""
    watch_id: int
    root_id: RootId                # its import source: its history is the import history
    name: str
    folder: str | None             # the folder chosen, as on this computer (D-30 exception: the operator chose it)
    is_reachable: bool
    new_photo_count: int | None    # files not seen before; None when not reachable
    album_mode: WatchedAlbumMode
    album_id: int | None           # album: the album picked; folder_tree: its album once made (or the clash album
                                   # the operator chose to add to)
    album_name: str | None         # the album new photos go to; folder_tree: the folder's name until it is made
    album_clash: AlbumClash | None  # folder_tree: another album already has the name (D-23)
    originals: OriginalsMode       # copy (default) or move
    owner_id: PersonId             # the source's owner (set_source_owner)
    review_first: bool             # True: new photos wait for approval
    run_when: WatchedWhen
    enabled: bool                  # False: paused, settings kept
    last_run: str | None           # ISO 8601 UTC, when a run last looked at it
    last_run_words: str | None     # "12 new photos from 'Xmas/2026' added to Old Bower Pictures › Xmas › 2026."


class WatchedFolderChanges(TypedDict, total=False):
    """Any of a watched folder's settings; keys left out are not changed."""
    name: str
    album_mode: WatchedAlbumMode
    album_id: int | None
    originals: OriginalsMode
    owner_id: PersonId
    review_first: bool             # True needs Waiting for approval on (NOT_AVAILABLE otherwise)
    run_when: WatchedWhen
    enabled: bool


class WatchedFolders(TypedDict):
    """The Watched folders utility's list and its last run."""
    folders: list[WatchedFolder]
    review_available: bool         # Waiting for approval is on (Settings › Features)
    last_job_id: JobId | None      # the last auto_import job
    last_run: str | None
    last_run_words: list[str]      # one line per folder looked at, in plain words


class ImportPreview(TypedDict):
    """The Ready to import panel."""
    sources: list[SourcePreview]
    straight_to_archive: int
    waiting_for_approval: int
    already_imported: int
    not_imported_before: NotRequired[int]   # CC-103: the sources' not_imported_before
    skipped_before: NotRequired[int]        # CC-103: the sources' skipped_before
    skipped: int
    to_import: int                 # the number on the button: "Import 272 photos"
    bytes: int                     # the size of everything to import, for "about 3.2 GB needed" (CC-008)


class ImportTotals(TypedDict):
    """The totals of an import, as Running and Import history show them.

    found, filtered, skipped, unpaired and failed count files; the others count photos as the grid shows
    them: a Live Photo (a still and its clip) is one (CC-085)."""
    found: int
    added: int                     # filed in the archive
    waiting: int                   # Queued, waiting for approval
    already_in_archive: int
    copies_in_import: int          # NotKept copies of photos found twice in this import
    similar_shots: int
    looks_like_archived: int       # a different-pixel copy of an archived photo
    filtered: int
    skipped: int
    unpaired: int
    failed: int
    rejected: int
    favourites_found: int
    dates_to_check: int            # this import's photos that Needs review lists now for their date: in the
                                   # archive, not decided yet (CC-008, counted as Needs review does: CC-088)
    dates_to_check_waiting: int    # its photos not in the archive yet (being imported, or waiting for approval)
                                   # whose date needs a look, level 2 or worse (CC-088)
    live_clips: int                # of found: the short videos of Live Photos, which are part of their photo (CC-089)
    iphone_edited_copies: int      # Apple's edited copies (IMG_E1234.*, FullSizeRender in a .myb): not photos of
                                   # their own, used for the edits (CC-058)
    iphone_edits_updated: int      # photos already in the archive whose iPhone edits this import updated
    iphone_edits_to_check: int     # photos whose iPhone edits wait for a question in Needs review
    iphone_edited_kept: NotRequired[int]  # of iphone_edited_copies: kept as their photo's edited version by the
                                   # import's last step (Keeping edited versions, CC-093) (CC-103)


class LeftOut(TypedDict):
    """Files an import left out, and folders it passed over (CC-089): no copy of them is in the archive, so the
    originals are never "safe to delete" while there are any (CC-091). list_left_out_files gives them all."""
    count: int
    names: list[str]               # the first few, as found; a folder ends with "/"


LeftOutWhy = Literal["filtered", "not_photo", "video", "notes", "big_notes", "edited_copy", "folder"]
"""filtered: too small or one of the kinds under What to skip; video: videos were skipped; notes: a notes file that
belongs to no photo here; big_notes: a notes file too large to keep whole; edited_copy: Apple's edited copy
(IMG_E1234), used for the edits; folder: a folder that was not looked into."""


class LeftOutFile(TypedDict):
    """One file of an import's folders that has no copy in the archive (CC-091)."""
    file_name: str                  # a folder ends with "/"
    original_folder: str            # where it was found; history only
    why: LeftOutWhy


class ImportSession(TypedDict):
    session_id: SessionId
    job_id: JobId | None
    source_root_id: RootId | None
    source_name: str
    started: str
    finished: str | None
    state: SessionState
    originals: OriginalsMode
    review_before_archive: bool
    speed: ImportSpeed | Literal["overnight"]
    skip_videos: bool
    totals: ImportTotals
    photos_all_copied: bool         # every photo is in the archive, its copy checked, and nothing is a problem
                                    # (CC-088); with files in left_out the folder still holds files with no copy
    safe_to_delete_originals: bool  # Copy imports: photos_all_copied, and nothing was left out (CC-091)
    left_out: LeftOut
    originals_deleted: int          # Move imports: originals deleted after their copy was checked, so far: also
                                    # while it runs and after it was interrupted (CC-091)
    originals_deleted_damaged: int  # of those: files with a problem that were copied exactly as they were (CC-091)
    originals_left: int             # Move imports: files found whose original was not deleted (CC-091); 0 for Copy
    album_id: int | None            # the folder-tree album made by the import
    recent_photo_ids: list[PhotoId]  # the photos just copied, newest first (at most 12)


class ImportFile(TypedDict):
    """One file found by an import, as the Import history file list shows it."""
    file_id: FileId
    session_id: SessionId
    file_name: str                  # the name as found
    original_folder: str            # history only, never used to find the file
    media_kind: MediaKind | None    # None for sidecars and skipped files
    file_size: int | None
    status: FileStatus
    status_time: str
    photo_id: PhotoId | None
    is_kept: bool
    keep_reason: Literal["best_own_date", "most_metadata", "only_copy", "operator"] | None
    own_date_score: int | None
    already_in_archive: bool
    filter_reason: str | None       # Filtered: which check it failed
    problem: str | None             # why it could not be read, opened or decoded to the end, in plain words; also set
                                    # for a damaged file that was imported as it is (CC-089)
    can_try_again: bool             # it was not imported; Try again reads it once more (CC-089)
    went_to: str | None             # the folder its photo is in now: "2026/11/28" in the archive, or the staging
                                    # folder while it waits; None when it was not copied (CC-008)
    exported: ExportedKind | None   # CC-080: a copy this library exported, filed with its photo


# Folder names never walked into until the operator changes the list (the ImportStart board): system,
# thumbnail and preview folders. * stands for any letters, ? for one. Spec 3 gives no list of its own.
DEFAULT_SKIPPED_FOLDERS: tuple[str, ...] = (
    "@eaDir", ".git", "node_modules", "$RECYCLE.BIN", "Thumbnails", ".thumbnails", "__MACOSX",
    "System Volume Information", ".Trash*", "cache", "tmp", "Previews", "Lightroom Previews.lrdata",
    ".picasaoriginals", "Backup*")


class ImportSettings(TypedDict):
    file_endings: list[str]          # media files, lower case with the dot: ".jpg"
    sidecar_extensions: list[str]
    import_speed: ImportSpeed
    skipped_folder_names: list[str]  # folder names never walked into


class EvidenceLine(TypedDict):
    """One value read at import, verbatim (MetadataEvidence)."""
    evidence_id: int
    origin: EvidenceOrigin
    tag_group: str | None           # ExifTool -G1 group: "EXIF", "XMP-xmp", "QuickTime"
    tag_name: str
    value: str | None               # None for binary values
    binary_length: int | None
    binary_sha256: str | None
    sidecar_id: int | None
    file_id: FileId | None          # which copy it was read from
    file_name: str
    session_id: SessionId
    read: str


class SidecarInfo(TypedDict):
    sidecar_id: int
    kind: SidecarKind
    file_name: str
    link_strength: Literal["locked", "probable", "weak", "none"]
    is_stale: bool                  # disagrees on many fields: counts neither way
    version_kind: Literal["original", "exported", "checked_in"]
    size: int
    sha256: str
    session_id: SessionId | None
    read: str
    not_kept: str | None            # what was not kept of a large sidecar: "3 pictures, 8.8 MB, not kept" (CC-058);
                                    # None for Apple's edited copy kept as the photo's edited version (CC-103)
    kept_as_version: NotRequired[bool]  # its edited picture is kept as the photo's edited version (CC-093, CC-103)


class EventClue(TypedDict):
    clue_type: ClueType
    value: str
    origin: EvidenceOrigin | None
    photo_id: PhotoId | None
    file_id: FileId | None


# -- the import ------------------------------------------------------------------


@contract
def start_import(ctx: RequestContext, request: ImportRequest) -> JobId:
    """Start an import from one or more sources (Import 272 photos, Ctrl+Enter).

    Why: one press runs steps 1 to 10 for every ticked source: scan and read
    (C1), filter and group (C2), score (C3), choose and merge (C4), file or
    stage (C5).
    Outcome: a job of type "import" that makes one import session per source;
    its result holds session_ids and the totals. Pause and Stop go through
    core.jobs.service; with Move, originals are deleted only at the end.
    Errors: INVALID_INPUT (no sources, a source twice, unknown key or value,
    negative min_file_size), NOT_FOUND (unknown root_id), PRECONDITION_FAILED
    (a source is not reachable on this machine, no archive disk with room,
    ExifTool missing), NOT_AVAILABLE (review_first asked while Review before
    archive is off), CONFLICT (an import is already running; or a ticked
    make_album whose album name another album has, without add_to_album naming
    it: details root_id, album_id, name, CC-064).
    """
    from core.imports import _job
    return _job.start(ctx, request)


@contract
def preview_import(ctx: RequestContext, request: ImportRequest) -> ImportPreview:
    """What an import with these choices would find, without importing (Ready to import).

    Why: the panel updates as ticks change, so the operator sees what goes
    straight in, what waits for approval and what is already there first.
    Outcome: counts per source from a quick walk of the folders. Nothing is
    read with ExifTool or hashed, so "already imported" is an estimate from
    files seen at the same place before.
    Errors: as start_import, except CONFLICT.
    """
    from core.imports import _sources
    return _sources.preview(ctx, request)


@contract
def start_retry_import_files(ctx: RequestContext, session_id: SessionId, file_ids: list[FileId],
                             which: Literal["failed", "filtered"] = "failed") -> JobId:
    """Run the import again for failed files of a session (Try again in Import history).

    Why: a file that failed (disk full, card pulled out, ExifTool error) stays
    where it was and can be tried again without a new import. C2's
    start_import_anyway passes which="filtered" to take Filtered files past
    the photo filter (the override is C2's decision; screens call C2).
    Outcome: a job of type "import" for this session; each file that is now
    imported counts as changed. Its result is a BatchResult: per file
    NOT_FOUND (not in this session) or CONFLICT (not a failed file, or with
    "filtered" not a Filtered one).
    Errors: NOT_FOUND (no such session), INVALID_INPUT (empty list, unknown
    which), CONFLICT (the session's import is still running).
    """
    from core.imports import _job
    return _job.start_retry(ctx, session_id, file_ids, which)


@contract
def get_import_session(ctx: RequestContext, session_id: SessionId) -> ImportSession:
    """One import: its choices, state, totals and the "Safe to delete the originals" line.

    Outcome: for Copy imports safe_to_delete_originals is True only once the
    import has finished and every photo it found is in the archive, its copy
    read back and checked: never while a photo waits for approval, was
    rejected, deleted since, or could not be read (CC-088), nor while any
    file or folder was left out, which has no copy (CC-091: then
    photos_all_copied says the photos are in and left_out what to keep); for
    Move imports originals_deleted counts the originals removed after their check.
    Errors: NOT_FOUND.
    """
    from core.imports import _query
    return _query.get_session(ctx, session_id)


@contract
def list_import_sessions(ctx: RequestContext, state: SessionState | None = None,
                         source_root_id: RootId | None = None, cursor: str | None = None,
                         page_size: int | None = None) -> Page[ImportSession]:
    """Past and running imports, newest first (Import history; tabs in Waiting for approval).

    Outcome: optionally only one state ("waiting_for_approval" for the tabs)
    or one source.
    Errors: INVALID_INPUT (bad cursor or page size).
    """
    from core.imports import _query
    return _query.list_sessions(ctx, state, source_root_id, cursor, page_size)


@contract
def list_import_files(ctx: RequestContext, session_id: SessionId, status: FileStatus | None = None,
                      text: str | None = None, failed_only: bool = False, cursor: str | None = None,
                      page_size: int | None = None) -> Page[ImportFile]:
    """Every file an import found, whatever became of it (the Import history file list).

    Why: skipped, filtered and unpaired files are listed, not silently dropped;
    copies, failures and the photos waiting can each be shown on their own.
    Outcome: files in the order found, optionally one status, those whose
    name or folder contains text, or only failed ones. With a status, a Live
    Photo is one line (its still), as the totals count it; without one every
    file is listed, its clip too (CC-085).
    Errors: NOT_FOUND (no such session), INVALID_INPUT (unknown status, bad
    cursor or page size).
    """
    from core.imports import _query
    return _query.list_files(ctx, session_id, status, text, failed_only, cursor, page_size)


@contract
def list_left_out_files(ctx: RequestContext, session_id: SessionId, cursor: str | None = None,
                        page_size: int | None = None) -> Page[LeftOutFile]:
    """Every file of an import's folders that has no copy in the archive because it was left out, and why (CC-091).

    Why: before a folder is deleted its owner must be able to see all of them, not only the first few of left_out.
    Outcome: as many lines as left_out.count, in the same order.
    Errors: NOT_FOUND (no such session), INVALID_INPUT (bad cursor or page size).
    """
    from core.imports import _query
    return _query.list_left_out(ctx, session_id, cursor, page_size)


# -- import sources (D-30) ---------------------------------------------------


@contract
def list_import_sources(ctx: RequestContext, cursor: str | None = None,
                        page_size: int | None = None) -> Page[ImportSource]:
    """The sources on the Start an import view, in name order, with when each was last
    imported and how many new photos it has."""
    from core.imports import _sources
    return _sources.list_sources(ctx, cursor, page_size)


@contract
def add_import_source(ctx: RequestContext, folder: str, name: str | None = None,
                      kind: SourceKind = "folder") -> ImportSource:
    """Add a folder, card or phone to import from, as chosen in the folder picker.

    Why: each source folder is a storage root (D-09), so later imports and
    history refer to it by root_id; this is one of the three calls that take
    a place on disk (D-30).
    Outcome: the new source, named after the folder unless a name is given.
    Errors: INVALID_INPUT (not an absolute path, not a folder, empty name),
    CONFLICT (already a source, or inside an archive or other storage root).
    """
    from core.imports import _sources
    return _sources.add_source(ctx, folder, name, kind)


@contract
def remove_import_source(ctx: RequestContext, root_id: RootId) -> None:
    """Take a source off the list. Its past imports and their history stay.

    Errors: NOT_FOUND, CONFLICT (an import from it is running).
    """
    from core.imports import _sources
    _sources.remove_source(ctx, root_id)


@contract
def set_source_owner(ctx: RequestContext, root_id: RootId, person_id: PersonId) -> ImportSource:
    """Say whose photos a source holds, such as a partner's phone (CC-004, D-39).

    Why: photos are owned by that person from the moment they are filed, so a
    filter album of "her photos" stays right as imports go on.
    Outcome: the source with its new owner, recorded through the audit route;
    the same owner again records nothing. Photos already imported keep their
    owner (archive.set_photo_owner changes those).
    Errors: NOT_FOUND (no such source, or no such person).
    """
    from core.imports import _sources
    return _sources.set_owner(ctx, root_id, person_id)


@contract
def set_damaged_files_kept(ctx: RequestContext, photo_ids: list[PhotoId], kept: bool = True) -> BatchResult:
    """Needs review › Damaged files: Keep it as it is (stop asking), or with kept false ask again (its Undo) (CC-103).

    Why: a photo or video copied as it is although part of its file is damaged is asked about once; the owner
    keeps it or moves it to Trash (the vault's own flow). Its Details line and thumbnail mark stay: the file is
    still damaged.
    Outcome: the photos' 'damaged_file' question goes (or comes back), recorded through the audit route; a photo
    already answered that way counts as neither changed nor failed. Engine start never asks again about a photo
    the owner answered.
    Errors: INVALID_INPUT (no list of photo IDs, kept not true or false); per photo in failed: NOT_FOUND (its file
    is not damaged).
    """
    from core.imports import _damaged
    return _damaged.keep(ctx, photo_ids, kept)


@contract
def start_watched_folders(ctx: RequestContext, scheduled: bool = False) -> JobId:
    """Import what is new in each watched folder that is on and can be reached now (Watched folders utility).

    Why: Import is one-time (CC-077): a source is looked at again by itself only when it is a watched folder.
    Outcome: an auto_import job; it makes one session per watched folder with new files, each with that
    folder's settings (album, Copy or Move, owner, wait for approval). scheduled: only the folders set to run
    on the schedule (the Utilities scheduler); otherwise every folder that is on. A folder that cannot be
    reached, waits for approval while Waiting for approval is off, or whose album clashes is skipped and listed
    in the result's failed. Its result is a BatchResult plus session_ids and words (one line per folder, in
    plain words, also kept on each folder as last_run_words).
    Errors: CONFLICT (an import is already running), INVALID_INPUT (scheduled not true or false).
    """
    from core.imports import _job
    return _job.start_watched(ctx, scheduled)


@contract
def list_watched_folders(ctx: RequestContext) -> WatchedFolders:
    """The watched folders, in name order, with their settings and the last run's result (CC-077)."""
    from core.imports import _watched
    return _watched.list_folders(ctx)  # type: ignore[return-value]


@contract
def add_watched_folder(ctx: RequestContext, folder: str, changes: WatchedFolderChanges | None = None) -> WatchedFolder:
    """Watch a folder chosen in the folder picker (Add a watched folder), with its settings.

    Outcome: the folder becomes an import source (or the source it already is) and is watched: Copy, no
    album, the operator as owner, wait for approval when Waiting for approval is on, on the schedule, on;
    changes set any of these at once. Nothing is imported until a run.
    Errors: INVALID_INPUT (not a full path, not a folder, a bad change), CONFLICT (already watched, inside a
    storage root, or a folder-tree album name clash: details root_id, album_id, name), NOT_FOUND (album or
    person), NOT_AVAILABLE (wait for approval while Waiting for approval is off).
    """
    from core.imports import _watched
    return _watched.add(ctx, folder, changes)  # type: ignore[return-value]


@contract
def update_watched_folder(ctx: RequestContext, watch_id: int, changes: WatchedFolderChanges) -> WatchedFolder:
    """Change a watched folder's settings; each change is recorded through the audit route.

    Errors: NOT_FOUND (watched folder, album or person), INVALID_INPUT, CONFLICT (folder-tree album name clash:
    details root_id, album_id, name; give album_id to add to that album), NOT_AVAILABLE (wait for approval
    while Waiting for approval is off).
    """
    from core.imports import _watched
    return _watched.change(ctx, watch_id, changes)  # type: ignore[return-value]


@contract
def remove_watched_folder(ctx: RequestContext, watch_id: int) -> None:
    """Stop watching a folder. Its import source, past imports and history stay.

    Errors: NOT_FOUND.
    """
    from core.imports import _watched
    _watched.remove(ctx, watch_id)


# -- settings (Settings, Import page) -----------------------------------------


@contract
def get_import_settings(ctx: RequestContext) -> ImportSettings:
    """The import settings: media file endings, sidecar endings, speed and folder names to skip."""
    from core.imports import _settings
    return _settings.get(ctx)


@contract
def set_file_endings(ctx: RequestContext, endings: list[str]) -> list[str]:
    """Which file endings are media (D-21). Endings are stored lower case with the dot.

    Errors: INVALID_INPUT (empty list, an ending that is also a sidecar
    ending, a RAW ending: RAW stays for a later version).
    """
    from core.imports import _settings
    return _settings.set_file_endings(ctx, endings)


@contract
def set_sidecar_extensions(ctx: RequestContext, endings: list[str]) -> list[str]:
    """Which file endings the folder walk treats as sidecars (default: every supported type).

    Errors: INVALID_INPUT (an ending that is also a media ending, an empty ending).
    """
    from core.imports import _settings
    return _settings.set_sidecar_extensions(ctx, endings)


@contract
def set_import_speed(ctx: RequestContext, speed: ImportSpeed) -> ImportSpeed:
    """The default speed: Background, Normal or Full.

    Errors: INVALID_INPUT (any other value).
    """
    from core.imports import _settings
    return _settings.set_import_speed(ctx, speed)


@contract
def set_skipped_folder_names(ctx: RequestContext, names: list[str]) -> list[str]:
    """Folder names the walk never goes into (What to skip). Blank names are dropped.

    Errors: INVALID_INPUT (a name with a slash).
    """
    from core.imports import _settings
    return _settings.set_skipped_folder_names(ctx, names)


# -- evidence read at import ----------------------------------------------------


@contract
def list_metadata_evidence(ctx: RequestContext, photo_id: PhotoId, origin: EvidenceOrigin | None = None,
                           sidecar_id: int | None = None, text: str | None = None,
                           cursor: str | None = None, page_size: int | None = None) -> Page[EvidenceLine]:
    """Every value read for a photo, from every copy and sidecar, verbatim (the evidence panel).

    Why: raw evidence is kept so a later rule can use it and the operator can
    see where a date or a field came from.
    Outcome: lines in tag-group and tag-name order, optionally one origin,
    one sidecar, or tags whose name or value contains text.
    Errors: NOT_FOUND (no such photo, or no such sidecar for it).
    """
    from core.imports import _query
    return _query.list_evidence(ctx, photo_id, origin, sidecar_id, text, cursor, page_size)


@contract
def list_sidecars(ctx: RequestContext, photo_id: PhotoId) -> list[SidecarInfo]:
    """Every sidecar of a photo with its link strength and stale flag, and each version
    written on export or read on check-in (never more than a few dozen).

    Errors: NOT_FOUND.
    """
    from core.imports import _query
    return _query.list_sidecars(ctx, photo_id)


@contract
def list_event_clues(ctx: RequestContext, photo_id: PhotoId | None = None,
                     session_id: SessionId | None = None, clue_type: ClueType | None = None,
                     cursor: str | None = None, page_size: int | None = None) -> Page[EventClue]:
    """Folder words, keywords, XMP events and album names found at import, for one photo or
    one import (used by album suggestions).

    Errors: INVALID_INPUT (give exactly one of photo_id and session_id),
    NOT_FOUND.
    """
    from core.imports import _query
    return _query.list_clues(ctx, photo_id, session_id, clue_type, cursor, page_size)


# --- Engine-only functions (CC-001) -----------------------------------------
# Called by other engine modules, never by screens: C17 does not publish run_ functions.


@contract
def run_read_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    """Step 2 for files already listed in a session (status Staged, step 'found'): read each file and its sidecars into MetadataEvidence and EventClues with the import's read code, setting step 'read' (CC-014).

    Each file is opened through its source root and relative path and only read; the work runs on
    the lent worker pool (core.shared.workers). A row without file times takes them, and its size,
    from the file. Folder words come from source_path, where the file was first found.
    Engine-only. Errors: NOT_FOUND (session); per file failures in failed (the file is not there).
    """
    from core.imports import _job
    return _job.read_step(session_id, limit)


@contract
def run_read_siblings(ctx: RequestContext, photo_ids: list[PhotoId]) -> list[PhotoId]:
    """Read the display copy beside each photo's imported files, for photos imported before such copies were read (CC-057); returns the photos (of those asked) that now have dates from such a copy.

    A display copy is "<name>_display.jpeg" (or .jpg, any case) in the same folder as the file
    the photo was imported from (Mylio keeps one beside an Apple Photos original whose EXIF is
    gone). Its EXIF dates are added to the file's MetadataEvidence (origin sidecar, group
    "Sibling", tag SiblingFile its name) once; a file whose copy was read already is not read
    again. Source folders are only read; a folder that is not reachable (a disk not plugged in)
    gives nothing. The copy itself is never filed by this call.
    Engine-only. Errors: INVALID_INPUT (photo_ids not a list of whole numbers, or over 10,000).
    """
    from core.imports import _siblings
    return _siblings.read_for_photos(photo_ids)
