"""L7 Storage roots (several disks): the contract.

What: the storage roots the archive uses (archive disks, video disks, the
prior revision archive, the delete vault, backups, the favourites copy),
where each is on this machine, whether videos get their own disks, and the
Move into standard layout utility.
Why: a growing archive outgrows one disk; the same database must work on
Windows, Linux and a server, where the same disk sits at different places;
and a migrated archive keeps its old folder layout until the operator moves
it (Spec 3, Archive on several disks, Paths that work on any machine,
Migrated archives and Move into standard layout; Spec 7, Settings > Archive
and disks, Utilities).
Outcome: the Archive and disks settings page, the "where is this disk on
this computer?" question, and the layout utility all use these functions.

Rules every function here follows:
- A root is referred to by root_id. A place on disk crosses this contract in
  one call only, set_root_location (D-30): it is taken as text from the folder
  picker, checked, stored for this machine, and never comes back out.
- Archive and video disks are filled in order of position up to their fill
  limit (90% by default), then the next is used; a year already started stays
  on its disk, and files already stored are never moved by the app (except by
  Move into standard layout, which only renames within one disk).
- A root this machine has no location for is listed by
  list_missing_root_locations; the screens ask the operator once. Calls that
  need its files raise PRECONDITION_FAILED until it is set.
- Source roots are added with an import source (C1), album and export roots
  with an album or photo export (L1, L5); they are listed here but created
  there.
- Every change is recorded through the audit route (target storage_root or
  setting); setting a value a root already has is not a change.
- Storage is core: no Features page switch.
- Every archive has a delete vault and a prior revisions folder (CC-026): locating the first
  archive disk makes both beside its folder on the same disk, and get_root_in_use makes one when
  an older database lacks it. A place chosen by hand gets its own named folder inside it.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import JobId, Page, PhotoId, RootId
from core.shared.runtime import contract
from core.storage import _defaults, _layout, _roots

RootKind = Literal["archive", "video", "prior_revision", "delete_vault", "album", "export", "source", "backup"]
RootStatus = Literal["active", "full", "retired"]
"""active: in use (archive and video disks: may take new years); full: reached its
fill limit, still holds its years; retired: no longer used for anything new."""


class StorageRoot(TypedDict):
    root_id: RootId
    kind: RootKind
    name: str
    position: int | None           # fill order, archive and video disks only
    fill_limit_pct: int | None     # archive and video disks only
    status: RootStatus
    volume_label: str | None
    located_here: bool             # this machine knows where the root is
    used_bytes: int | None         # None when not located here or not reachable
    free_bytes: int | None
    first_year: int | None         # archive and video disks: the years they hold
    last_year: int | None


class StorageRootSpec(TypedDict):
    """A new root. kind is archive, video, prior_revision, delete_vault, backup or favourites."""
    kind: RootKind
    name: str
    position: NotRequired[int | None]          # archive and video: None puts it last
    fill_limit_pct: NotRequired[int | None]    # archive and video: 1 to 100, default 90


class StorageRootChanges(TypedDict, total=False):
    """Only the keys given are changed."""
    name: str
    position: int
    fill_limit_pct: int
    status: RootStatus


SpecialKind = Literal["delete_vault", "prior_revision"]
"""The kinds a core action needs and get_root_in_use keeps ready (CC-026)."""


class EnsuredRoot(TypedDict):
    """The root of a kind in use on this machine (CC-026)."""
    root: StorageRoot
    created: bool                  # made by this call
    folder_name: str | None        # the default's folder name beside the archive folder, when this call made it
    untidy: bool                   # a delete vault whose year folders sit straight in a folder chosen by hand


class TidyPreview(TypedDict):
    """Tidying a delete vault into its own folder (CC-026). place and folder are shown to the operator,
    who chose the place (an exception to D-30 the operator asked for)."""
    root_id: RootId
    needed: bool                   # false: the vault already has its own folder
    files: int                     # the vault's recorded files that move
    missing: int                   # recorded files not found there (left as they are)
    place: str                     # the folder the vault is in now
    folder: str                    # its own folder the files move into, inside place


class LayoutMove(TypedDict):
    """One sample file Move into standard layout would move. Folders are shown as text, relative to the disk."""
    photo_id: PhotoId
    file_name: str
    old_folder: str                # "2019/06-June/14"
    new_folder: str                # "2019/06/14"


class LayoutPreview(TypedDict):
    files_to_move: int
    files_in_place: int
    roots: list[RootId]            # the disks that hold files to move
    sample: list[LayoutMove]       # up to 20


@contract
def list_storage_roots(ctx: RequestContext, kind: RootKind | None = None, cursor: str | None = None,
                       page_size: int | None = None) -> Page[StorageRoot]:
    """Every storage root, or only one kind, archive and video disks in fill order.

    Why: Settings > Archive and disks shows each disk with its name, use, free
    space, status and whether this computer knows where it is.
    Errors: INVALID_INPUT (unknown kind, bad cursor or page size).
    """
    return _roots.list_roots(kind, cursor, page_size)


@contract
def get_storage_root(ctx: RequestContext, root_id: RootId) -> StorageRoot:
    """One storage root.

    Errors: NOT_FOUND.
    """
    return _roots.get_root(root_id)


@contract
def create_storage_root(ctx: RequestContext, spec: StorageRootSpec) -> StorageRoot:
    """Add a storage root, such as another archive disk.

    Why: the archive grows onto new disks; the operator lists them in order and
    never picks a disk for a photo.
    Outcome: the root exists with status active and no location yet: set it
    with set_root_location.
    Errors: INVALID_INPUT (empty name, a kind made elsewhere: source, album or
    export; a fill limit outside 1..100; position or fill limit on a kind that
    has none), CONFLICT (another root of that kind has the position).
    """
    return _roots.create_root(ctx, spec)


@contract
def update_storage_root(ctx: RequestContext, root_id: RootId, changes: StorageRootChanges) -> StorageRoot:
    """Rename a root, change its fill order or fill limit, or mark it full or retired.

    Outcome: the root as it now is; unchanged values are not recorded.
    Errors: NOT_FOUND, INVALID_INPUT (empty name, unknown key, fill limit
    outside 1..100, position on a kind that has none), CONFLICT (position
    taken; retiring the last active archive disk).
    """
    return _roots.update_root(ctx, root_id, changes)


@contract
def set_root_location(ctx: RequestContext, root_id: RootId, location: str) -> StorageRoot:
    """Say where a storage root is on this machine (D-30: the one path this module takes).

    Why: the same disk is D:\\Archive on one computer and /srv/photos/archive
    on another; each machine is asked once.
    Outcome: the location is checked (an absolute folder that exists and can
    be read) and stored for this machine only; located_here becomes true. An
    archive disk located while there is no delete vault or prior revisions root
    also gets them beside its folder (CC-026, as get_root_in_use; one that cannot be
    made is left for get_root_in_use to ask about).
    Errors: NOT_FOUND (no such root), INVALID_INPUT (not an absolute path),
    EXTERNAL_FAILED (the folder does not exist or cannot be read).
    """
    root = _roots.set_location(ctx, root_id, location)
    if root["kind"] == "archive":
        _defaults.make_missing(ctx)
    return root


@contract
def get_root_in_use(ctx: RequestContext, kind: SpecialKind) -> EnsuredRoot:
    """The delete vault or prior revisions root in use on this machine, made when there is none (CC-026).

    Why: Delete needs the delete vault and every new revision needs the prior revisions folder;
    a fresh install sets up only the archive.
    Outcome: the first active root of the kind this computer can write to; when the kind has no
    active root, a new one in a folder beside the first archive disk's folder on the same disk, named
    "<archive folder> - Delete vault" or "<archive folder> - Prior revisions" (created true,
    folder_name set).
    Errors: INVALID_INPUT (another kind), PRECONDITION_FAILED with details needs "choose_folder" (the
    default cannot be made beside the archive: no archive folder here, the top of a disk, another
    disk, read-only; or the root in use is missing or read-only, with its root_id) or "locate" (this
    computer does not know where the kind's root is: set_root_location for details root_id).
    """
    return _defaults.ensure(ctx, kind)


@contract
def set_root_place(ctx: RequestContext, kind: SpecialKind, location: str) -> EnsuredRoot:
    """Use a place chosen by hand for the delete vault or prior revisions from now on (CC-026).

    Outcome: the app's own folder inside the place, "Delete vault" or "Prior revisions" (the place
    itself when it is empty and already has that name, in any case), is made and becomes the root in
    use; the kind's other active roots are retired and their files stay where they are. Choosing the
    folder already in use changes nothing (created false).
    Errors: INVALID_INPUT (another kind; not an absolute folder, a file, a network share, or inside an
    archive or video disk), EXTERNAL_FAILED (the place cannot be found or written to).
    """
    return _defaults.choose(ctx, kind, location)


@contract
def preview_root_place(ctx: RequestContext, kind: SpecialKind, location: str) -> str:
    """The full folder set_root_place would use, to show before saving (CC-026).

    Errors: as set_root_place, but nothing is made.
    """
    return _defaults.folder_for(kind, location)


@contract
def preview_vault_own_folder(ctx: RequestContext, root_id: RootId) -> TidyPreview:
    """Whether a delete vault's files sit straight in the folder chosen for it, and what tidying moves (CC-026).

    Errors: NOT_FOUND, INVALID_INPUT (not a delete vault), PRECONDITION_FAILED (not located here).
    """
    return _defaults.tidy_preview(root_id)


@contract
def set_vault_own_folder(ctx: RequestContext, root_id: RootId) -> TidyPreview:
    """Move a delete vault's recorded files into its own "Delete vault" folder inside the chosen one (CC-026).

    Why: a vault set up by hand before CC-026 put its year folders among whatever the folder held.
    Outcome: only the files the vault recorded (still in it, not erased) move, keeping their relative
    paths; the root then points at the new folder; each move and the location are recorded through
    the audit route; year folders it emptied are removed, nothing else is touched. Restore keeps
    working. Returns the plan that was carried out.
    Errors: NOT_FOUND, INVALID_INPUT (not a delete vault), PRECONDITION_FAILED (not located here),
    CONFLICT (already in its own folder), EXTERNAL_FAILED (a move or the record failed: every file
    moved was put back).
    """
    return _defaults.tidy(ctx, root_id)


@contract
def list_missing_root_locations(ctx: RequestContext, cursor: str | None = None,
                                page_size: int | None = None) -> Page[StorageRoot]:
    """The roots in use (not retired) that this machine has no location for.

    Why: on a new computer, or after a disk is added elsewhere, the screens ask
    for each one once.
    Errors: INVALID_INPUT (bad cursor or page size).
    """
    return _roots.list_missing(cursor, page_size)


@contract
def get_videos_on_own_disks(ctx: RequestContext) -> bool:
    """Whether videos are stored on their own video disks (off by default)."""
    return _roots.get_videos_apart()


@contract
def set_videos_on_own_disks(ctx: RequestContext, on: bool) -> bool:
    """Store new videos on their own disks, or with the photos.

    Why: videos are big and often backed up on another schedule.
    Outcome: from the next import, videos go to the video disks in order, with
    the same date layout and fill limit; videos already stored stay where they
    are, and the app shows photos and videos together either way.
    Errors: PRECONDITION_FAILED (turning on with no active video disk).
    """
    return _roots.set_videos_apart(ctx, on)


@contract
def preview_move_into_standard_layout(ctx: RequestContext) -> LayoutPreview:
    """How many files Move into standard layout would move, with a sample.

    Why: a migrated archive keeps its old folder tree (month names and so on)
    until the operator chooses to move it into the number-folder layout.
    """
    return _layout.preview(ctx)


@contract
def start_move_into_standard_layout(ctx: RequestContext) -> JobId:
    """Move every file into the number-folder layout (year/month/day).

    Outcome: a pausable job that renames each file within its own disk (no
    extra space needed), updates its relative path, and records each move so
    the run can be undone. Its result is a BatchResult (changed = files moved).
    Errors: PRECONDITION_FAILED (a disk holding files to move has no location
    on this machine), CONFLICT (a layout move is already running).
    """
    return _layout.start(ctx)


@contract
def undo_move_into_standard_layout(ctx: RequestContext, job_id: JobId) -> JobId:
    """Undo a finished Move into standard layout run, putting each file back where it was.

    Outcome: a job that moves back every file that run moved.
    Errors: NOT_FOUND (no such job), CONFLICT (not a finished layout move, or
    already undone), PRECONDITION_FAILED (a disk has no location here).
    """
    return _layout.undo(ctx, job_id)
