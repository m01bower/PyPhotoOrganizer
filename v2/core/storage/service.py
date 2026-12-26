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
- First start (CC-059): get_setup, preview_setup and set_up_folders set up the four folders (photo
  archive, videos, prior revisions, delete vault) under one base folder, or each where the operator
  puts it. Their places are shown to the operator, who chose them (an exception to D-30 the
  operator asked for, like CC-026's tidy preview).

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import JobId, Page, PhotoId, RootId
from core.shared.runtime import contract
from core.storage import _dbplace, _defaults, _find, _layout, _roots, _setup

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


SetupKind = Literal["archive", "video", "prior_revision", "delete_vault"]
"""The four folders of the first-start setup (CC-059)."""


class SetupFolder(TypedDict):
    """One of the four folders as the operator chose it (CC-059)."""
    kind: SetupKind
    name: str                      # the folder's name, also the root's name: PhotoVault, VideoVault, ...
    path: str                      # its full path on this computer


class SetupFolderCheck(TypedDict):
    """What a chosen folder is like now; nothing is changed by looking (CC-059)."""
    kind: SetupKind
    name: str
    path: str
    exists: bool                   # the folder is there already
    files: int                     # files already in it, at any depth
    folders: int                   # folders already in it
    counted_all: bool              # false: counting stopped at 100,000, so "at least"
    free_bytes: int | None         # free room on its disk
    problem: str | None            # why it cannot be used, in plain words; None when it can
    in_use: bool                   # the folder this computer uses now (get_setup once set up)
    there: bool                    # the folder is found on this computer


class DatabasePlace(TypedDict):
    """Where the library's database file is, and where Setup suggests it (CC-059)."""
    path: str                      # the database file open now
    folder: str                    # the folder it is in
    suggested: str                 # a visible folder beside the base folder: <base>-DB (2026-12-18)
    can_move: bool                 # false when it was opened by name (--db, PYPHOTO_DB): it stays put
    why_not: str | None            # why it cannot be moved, in plain words


class VersionCopy(TypedDict):
    """The safety copy of the database made when a new version of the app first opens it (CC-091)."""
    problem: str | None            # why it could not be made at this start, in plain words; None: nothing to say
    folder: str                    # where the copies are: beside the database


class AboutDisk(TypedDict):
    """One of the library's folders for Help › About (CC-102)."""
    name: str
    kind: RootKind
    location: str | None           # where it is on this computer; None: this computer does not know yet
    there: bool                    # the folder can be opened now


class AboutInfo(TypedDict):
    """Help › About PyPhotoOrganizer (CC-102): what to give when reporting a problem; no photo data."""
    version: str                   # the app's version, e.g. 3.0.0-rc.1
    build_date: str | None         # YYYY-MM-DD the app was built; None: run from source
    database: str                  # the library's database file
    disks: list[AboutDisk]         # archive, video, revisions, delete vault and backup folders, in fill order
    settings_folder: str           # this computer's settings folder for the app
    log_folder: str | None         # where the app's log is (given by the desktop app)
    system: str                    # e.g. "Linux 6.17.0; Python 3.12.3"


class DatabaseCheck(TypedDict):
    """A folder chosen for the database, looked at without changing anything (CC-059)."""
    folder: str
    path: str                      # the database file it would be
    exists: bool                   # the folder is there already
    free_bytes: int | None
    problem: str | None            # inside a photo folder, a network share, a disk that can be unplugged,
                                   # a sync app's folder, cannot be written, a database already there
    same: bool                     # the database is there already


class DatabaseMove(TypedDict):
    path: str                      # the database file from the next start
    restarting: bool               # the app closes and opens again to move it


class SetupState(TypedDict):
    """Whether the first-start setup is needed, and the four folders (CC-059)."""
    needed: bool                   # no archive folder here and no archived file yet
    archived_files: int
    base: str                      # the base folder suggested, or the one given
    folders: list[SetupFolderCheck]  # needed: the four defaults under base; else the four in use
    database: DatabasePlace


FoundBy = Literal["marker", "files", "name"]
"""How a folder was recognised (CC-083): the library's own mark in it, the files this library recorded in it,
or (a folder with no recorded file yet, on the same disk as before) its name."""


class MissingFolder(TypedDict):
    """One of the four folders in use that this computer cannot find now (CC-083)."""
    root_id: RootId
    kind: SetupKind
    name: str                      # PhotoVault, VideoVault, PhotoRevisions, DeletedVault, or as the operator named it
    last_path: str | None          # where it was on this computer; None: never known here


class FolderFound(TypedDict):
    """A missing folder and what a search below the chosen folder found for it (CC-083)."""
    root_id: RootId
    kind: SetupKind
    name: str
    last_path: str | None
    found_path: str | None         # None: not found below the chosen folder
    found_by: FoundBy | None
    problem: str | None            # found, but not chosen (two folders could be it, ...), in plain words


class FolderSearch(TypedDict):
    folder: str                    # the folder the operator pointed to
    folders: list[FolderFound]     # every folder still missing before the search, in the order of the four
    found: int
    still_missing: int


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
def get_version_copy(ctx: RequestContext) -> VersionCopy:
    """Whether the safety copy of the database, made the first time a new version of the app opens it, went wrong.

    Why: the app opens all the same (a full disk must not shut anyone out of their photos), so it says so. The
    next start tries again.
    """
    from core.shared import runtime
    db = runtime.db()
    return {"problem": db.version_copy_problem, "folder": str(db.path.parent)}


@contract
def get_about(ctx: RequestContext) -> AboutInfo:
    """Help › About PyPhotoOrganizer (CC-102): the version, build date and where the library is.

    Why: the owner reports problems; the Copy details button copies this as plain text. Nothing about the photos.
    Outcome: the version and build date the desktop app gave the engine (else the engine package's own), the
    database file, each archive, video, revisions, delete vault and backup folder with where it is on this
    computer and whether it can be opened now, the settings and log folders and the system.
    """
    from core.storage import _about
    return _about.about()  # type: ignore[return-value]


@contract
def get_setup(ctx: RequestContext, base: str | None = None) -> SetupState:
    """Whether this library still needs its folders, and the four folders (CC-059).

    Why: on first start one screen asks for a base folder and makes PhotoVault, VideoVault,
    PhotoRevisions and DeletedVault under it; Settings, Archive and disks shows the four afterwards.
    Outcome: needed when no active archive folder is found on this computer and no file is archived
    yet. Then folders are the four defaults under base (the folder given, or PyPhotoOrganizer on the
    disk with the most free room, the home folder first), each checked as preview_setup does.
    Otherwise folders are the four in use with their places and whether each is there.
    Errors: INVALID_INPUT (base not the full path of a folder).
    """
    return _setup.state(base)


@contract
def preview_setup(ctx: RequestContext, folders: list[SetupFolder]) -> list[SetupFolderCheck]:
    """Look at four chosen folders without changing anything (CC-059).

    Outcome: for each, whether it is there, what it already holds, the free room on its disk, and the
    problem that stops it in plain words: not a full path, a file, a network share, cannot be written
    to, a bad name, the same folder as another, or inside another.
    Errors: INVALID_INPUT (not each of the four kinds once, or an unknown key).
    """
    return _setup.check(folders)


@contract
def set_up_folders(ctx: RequestContext, folders: list[SetupFolder], use_anyway: list[SetupKind]) -> list[StorageRoot]:
    """Make the four folders and use them from now on (CC-059).

    Outcome: each folder not there is made (with the folders above it), each is checked by writing to
    it, then the four become the active archive, video, prior revisions and delete vault roots of this
    computer, named as given; any earlier roots of those kinds are retired, videos are kept on their
    own disks. One transaction through the audit route. Returns the four new roots.
    Errors: INVALID_INPUT (as preview_setup, or any folder with a problem: details kind),
    PRECONDITION_FAILED with details {"needs": "confirm", kind, files, folders} (a folder that holds
    anything and is not in use_anyway), CONFLICT (the library is set up and its archive holds files),
    EXTERNAL_FAILED (a folder could not be made or written: every folder this call made is removed
    and nothing is recorded).
    """
    return _setup.run(ctx, folders, use_anyway)


@contract
def preview_database_place(ctx: RequestContext, folder: str, photo_folders: list[str] | None = None) -> DatabaseCheck:
    """Look at a folder chosen for the database without changing anything (CC-059).

    Why: the operator lost a database twice to a sync tool; it goes in a visible folder they choose.
    Outcome: the database file it would be, and the problem that stops it in plain words: inside a
    photo folder (the archive, video, prior revisions or delete vault folders in use, or
    photo_folders, the four chosen on the Setup screen), on a network share, on a disk that can be
    unplugged, in a sync app's folder, cannot be written to, or another database already there.
    Errors: INVALID_INPUT (not the full path of a folder; photo_folders not a list of paths).
    """
    return _dbplace.check(folder, photo_folders)


@contract
def set_database_place(ctx: RequestContext, folder: str) -> DatabaseMove:
    """Move the library's database into a folder, by a checked copy, then switch (CC-059).

    Outcome: the folder is made and checked by writing; the pointer file in this computer's settings
    folder (database-location.json) names the new file with the old one to move from; the engine then
    stops and the desktop app starts again. At that start, before anything opens it, the database is
    copied with SQLite's backup, read back and compared, and only then put in place; its backup
    journal follows it and the old file is kept as "<name>.moved". A failed copy leaves the database
    where it was, says why, and the pointer names the old file again. Choosing the folder it is in
    changes nothing (restarting false). Recorded through the audit route (setting database place).
    Errors: INVALID_INPUT (as preview_database_place, or a problem: details field folder),
    PRECONDITION_FAILED (the database was opened by name with --db or PYPHOTO_DB), EXTERNAL_FAILED
    (the folder cannot be made or written to).
    """
    return _dbplace.move(ctx, folder)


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


@contract
def list_missing_folders(ctx: RequestContext) -> list[MissingFolder]:
    """The photo archive, videos, prior revisions and delete vault folders in use that this computer cannot
    find now (CC-083): no place known here, or the place is not there (a renamed or moved base folder, a disk
    not connected). Empty when all are there.

    Why: at start the screens ask for them at once, with Find it.
    Errors: none.
    """
    return _find.missing()


@contract
def preview_find_folders(ctx: RequestContext, folder: str) -> FolderSearch:
    """Look for every missing folder below the one folder the operator points to, without changing anything
    (CC-083).

    Outcome: the folder itself and the folders inside it, three levels down, are looked at; each missing folder
    is recognised by the library's mark in it (written by set_up_folders), else by the files this library
    recorded in it, else (no recorded file yet, same disk) by its name; a folder that is another library's or
    another root's is never taken. Places are shown, as Setup shows them (an exception to D-30 the operator
    asked for).
    Errors: INVALID_INPUT (not the full path of a folder), EXTERNAL_FAILED (the folder is not there).
    """
    return _find.search(folder)


@contract
def set_found_folders(ctx: RequestContext, folder: str) -> FolderSearch:
    """Search as preview_find_folders does and use every folder found from now on (CC-083).

    Outcome: the place of each folder found is stored for this computer (recorded through the audit route, one
    transaction); a folder recognised by its mark or its files that is on another disk now takes that disk.
    Nothing is made, moved or written on disk. The folders still missing stay in list_missing_folders, to be
    pointed to one by one with the same call.
    Errors: as preview_find_folders.
    """
    return _find.record(ctx, folder)
