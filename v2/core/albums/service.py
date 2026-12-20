"""C9 Albums: the contract.

What: the album tree and everything done to it: list, create, change, move,
protect, pin, convert, merge and delete albums; add, remove and order photos
in hand-picked albums; the album tree editor's drafts (Write and Discard);
album history and Undo; filter albums (where they look, grouping into
generated sub-albums, Refresh, Save as album); suggestion filters; albums made
from groups, from a tag and from an imported folder tree; and an album's
export settings (running exports is L1's).
Why: there are two kinds of album: hand-picked (you put photos in) and smart
(membership "filter": it fills itself from its own rules), and every screen
and device changes the tree the same way (Spec 3, Viewer and albums; D-44,
the Albums tab that replaced the album tree editor and saved filters).
Outcome: one set of functions behind the sidebar, the Add to album picker, the
album tree editor and the phone, each change recorded through the audit route
and in AlbumHistory.

Rules every function here follows:
- One source per album: hand-picked or smart ("filter"), never both. A smart
  album OWNS its rules (a C8 Filter kept with the album, CC-018): no saved
  filter is involved, and changing one album's rules never changes another.
  It looks in the whole archive; to look only inside other albums its rules
  name them (an in_album rule, "Album Italy, and inside it"). Smart album
  members are worked out, never stored. A smart album with no rules (its
  rules' root holds no item) holds every photo, exactly Photos › All photos
  (filters.get_node_filter "library:all", photos in review too); each rule
  narrows it (D-47). A hand-picked album with no photos
  of its own that holds albums is how a "folder" of albums is made (the old
  third kind, "none", is gone).
- Nothing hand-picked may sit inside a smart album (CONFLICT); a smart album
  may sit under any album. An album cannot go inside itself or its own
  branch. A smart album's rules may name an album above it (with what is
  inside: the album itself is then left out), but not the album itself, an
  album inside it, or reach it through another smart album's rules (CONFLICT).
- Album names have text, no '|', at most 100 characters, and are unique among
  every other album, ignoring case (D-23 as changed by the operator: across
  the archive, so also among the albums of one parent; CONFLICT).
- Protect: a protected album, or any album inside a protected one, cannot be
  deleted, changed, moved, converted, merged or have photos removed (CONFLICT)
  until Protect is switched off. Adding photos, Pin and Protect itself are
  allowed. Pin only shows the album in the Pinned section and first on the
  phone.
- Add to album (CC-069) takes photos into every album that can hold them: a
  hand-picked album stores them; a folder-tree album puts them in a folder
  (its top, or the folder chosen with set_album_folder); a smart album whose
  rules tags can meet gives the photos those tags. Any other smart album
  refuses them (CONFLICT, with the reason in plain words);
  list_album_targets says beforehand how each album takes photos. Manual
  order exists only for hand-picked albums.
- Who can see it (CC-019): each album keeps the people it is shared with
  (shared_with); the operator always sees every album and is never listed.
  Stored only: sharing to other computers and phones starts with 4.0.
- Album tags: hand-picked albums always write tags (write_tags is always on
  for them); smart albums only with Write as tags on. The album's path goes
  under the Albums branch (or its custom tag_path) plus each level as a plain
  keyword, recorded as written by the album (C10 PhotoTags origin album); a
  plain keyword stays while anything else wants it. Rename or move retags the
  album's photos; the write job (C6) updates the files later.
- Batch calls never stop on one bad photo (NOT_FOUND in failed); a photo
  already in (or not in) the album counts as neither changed nor failed.
- Every move, rename, conversion, merge, protect and delete is kept in
  AlbumHistory with "previously"; undo_album_change reverses the newest one.
- Drafts: the album tree editor collects changes in a draft (AlbumDrafts);
  nothing changes until update_albums_from_draft (Write) applies them all in
  one transaction, or none if any breaks a rule.
- Albums are core: there is no feature switch.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Any, Literal, NotRequired, TypedDict

from core.albums import _drafts, _folders, _make, _ops, _preview, _read, _refresh, _targets, _undo
from core.albums import _store as _st
from core.contracts.context import RequestContext
from core.contracts.shapes import (Album, AlbumId, BatchResult, FilterId, JobId, Page, PersonId, PhotoId,
                                   PhotoSummary, RootId, SessionId)
from core.filters.service import Filter, GroupLevel, SortKey
from core.shared import live, runtime
from core.shared.runtime import contract

Membership = Literal["hand_picked", "filter"]     # "filter": a smart album (CC-018)
MAX_GROUP_LEVELS = 3
MAX_SHARED_WITH = 100


class AlbumNode(Album):
    """An album as the tree shows it."""
    has_children: bool
    path: list[str]                        # names from the top, ending with this album
    photo_count_with_sub_albums: int       # distinct photos of the album and every album inside it (CC-021)


class AlbumDetail(AlbumNode):
    """Everything the Albums tab shows for one album."""
    rules: Filter | None                   # a smart album's own rules (CC-018); None for hand-picked
    suggest_filter_id: FilterId | None
    sort: list[SortKey]                    # empty: manual order (hand-picked) or date taken
    tag_mode: Literal["album_path", "custom"]
    tag_path: str | None
    is_folder_tree: bool
    holiday_key: str | None                # "christmas-2025" for albums made from holiday groups
    export_root_id: RootId | None          # folder target: the export root (L7)
    target_ref: str | None                 # Meural device or Google Photos album ID
    copy_name_mode: Literal["archive", "template"]
    copy_name_template: str | None
    sync_deletions: bool
    last_refresh: str | None


class NewAlbum(TypedDict):
    name: str
    parent_id: NotRequired[AlbumId | None]
    membership: NotRequired[Membership]    # default hand_picked
    rules: NotRequired[Filter | None]      # a smart album's own rules: required for "filter", refused otherwise
    group_by: NotRequired[list[GroupLevel]]
    write_tags: NotRequired[bool]          # smart albums; default off
    suggest_filter_id: NotRequired[FilterId | None]
    sort: NotRequired[list[SortKey]]
    tag_mode: NotRequired[Literal["album_path", "custom"]]
    tag_path: NotRequired[str | None]
    is_protected: NotRequired[bool]
    is_pinned: NotRequired[bool]
    position: NotRequired[int | None]      # place among siblings; None = last


class AlbumChange(TypedDict, total=False):
    """Settings update_album changes; keys not given are kept. Parent, membership, Protect,
    Pin and who can see it have their own calls."""
    name: str
    rules: Filter                          # smart albums: replaces the album's own rules (CC-018)
    group_by: list[GroupLevel]
    write_tags: bool
    suggest_filter_id: FilterId | None
    sort: list[SortKey]
    tag_mode: Literal["album_path", "custom"]
    tag_path: str | None
    export_enabled: bool
    export_shape: Literal["one_folder", "tree"]
    target_type: Literal["folder", "meural", "google_photos"] | None
    export_root_id: RootId | None
    target_ref: str | None
    copy_name_mode: Literal["archive", "template"]
    copy_name_template: str | None
    sync_deletions: bool


class GeneratedAlbum(TypedDict):
    """A generated sub-album of a grouped smart album (shown in italics)."""
    keys: list[str]                        # the group keys down to this one (C8 PhotoGroup.keys)
    label: str
    count: int
    has_children: bool


class PhotoAlbum(TypedDict):
    """Why a photo is in an album, for the details panel."""
    album_id: AlbumId
    path: list[str]
    membership: Literal["hand_picked", "filter"]   # "filter": its rules matched the photo


class AlbumEffect(TypedDict):
    """What a change does to one album: "5 photos join (4 to 9)"."""
    album_id: AlbumId
    path: list[str]
    join: int
    leave: int
    before: int
    after: int


class AlbumMoveImpact(TypedDict):
    """"Moving My Homes (42 albums) under Family: 31 albums change, 6 become empty, 5 unchanged"."""
    albums_moved: int
    albums_changed: int
    become_empty: int
    unchanged: int
    effects: list[AlbumEffect]             # only the albums that change


class AlbumDeletePreview(TypedDict):
    albums: int                            # the album and every album below it
    photos_losing_tags: int
    keywords_kept: int                     # plain keywords that stay because something else wants them


class AlbumDeleteResult(TypedDict):
    albums_deleted: int
    photos_losing_tags: int                # queued for the write job


class AlbumMergeResult(TypedDict):
    photos_added: int                      # photos new to the target
    album_deleted: AlbumId


class RefreshPreview(TypedDict):
    album_id: AlbumId
    join: int
    leave: int
    before: int
    after: int


class FilterAlbumCheck(TypedDict):
    photos_checked: int
    albums_changed: int
    joined: int
    left: int


class AlbumsMade(TypedDict):
    created: list[AlbumId]
    updated: list[AlbumId]                 # found again by their grouping key; only new photos added
    photos_added: int


class TagAlbumsPreview(TypedDict):
    albums_to_create: int                  # "This creates 37 albums"
    names: list[str]                       # the first 50 paths, for the message


HistoryAction = Literal["create", "rename", "move", "convert", "delete", "merge", "protect", "unprotect",
                        "folders"]
"""folders (CC-067): a folder-tree album's folders changed; new_name says how ("moved 12 photos to 1958")."""


class AlbumFolder(TypedDict):
    """One folder of a folder-tree album (CC-067), as the album shows it."""
    folder: str                            # below the album's top folder, names joined with /; '' the top itself
    name: str                              # its own name ("(07) July"); the album's name for the top
    path: list[str]                        # the names from below the top down to it (["1957", "(07) July"])
    depth: int                             # 0 for the top, 1 for its folders...
    photo_count: int                       # photos directly in it
    total_count: int                       # photos in it and in every folder inside it
    cover_photo_id: PhotoId | None         # a photo in it or below it, for its tile; None when empty
    has_children: bool
    made_here: bool                        # made with New folder here (kept while empty)


class FolderMoveResult(BatchResult):
    """Move to folder: how many photos moved or joined (photos already there count as neither moved nor failed)."""
    added: int                             # of changed, the photos that were not in the album and joined it (CC-069)
    folder: str                            # the folder, as the album spells it
    name: str                              # its own name, for "Moved 12 photos to 1958"


AddBy = Literal["photos", "folder", "tags", "none"]
"""How an album takes photos (CC-069): photos (hand-picked: it stores them), folder (a folder-tree album: into
one of its folders), tags (a smart album: the photos get its tags), none (its rules decide; reason says why)."""


class AlbumTarget(TypedDict):
    """One album in the Add to album picker (CC-069)."""
    album_id: AlbumId
    name: str
    parent_id: AlbumId | None
    path: list[str]                        # names from the top, ending with this album
    depth: int                             # 0 at the top
    membership: Membership
    is_folder_tree: bool
    is_protected: bool
    add_by: AddBy
    tags: list[str]                        # add_by tags: the tag paths the photos get ("Family|Anna")
    reason: str | None                     # add_by none: why, in plain words


class AlbumHistoryEntry(TypedDict):
    album_id: AlbumId
    action: HistoryAction
    old_name: str | None
    new_name: str | None
    old_parent: AlbumId | None
    new_parent: AlbumId | None
    when: str                              # ISO 8601
    description: str                       # "previously the album NH Sunsets at the top level"


DraftChangeType = Literal["create", "rename", "move", "delete", "convert", "merge", "set_settings",
                          "add_photos", "remove_photos", "reorder"]


class NewDraftChange(TypedDict):
    """One change waiting in a draft. album_ref is an album ID as text, or "new:<n>" for an
    album created earlier in the same draft. payload by change_type:
    create: NewAlbum (its parent_id may be given as payload["parent_ref"]); rename: {name};
    move: {parent_ref: str | None, position}; delete: {}; convert: {membership, rules};
    merge: {into_ref}; set_settings: AlbumChange; add_photos / remove_photos: {photo_ids};
    reorder: {photo_ids}."""
    change_type: DraftChangeType
    album_ref: str | None
    payload: dict[str, Any]


class DraftChange(NewDraftChange):
    seq: int
    created: str


class AlbumDraft(TypedDict):
    draft_id: str
    changes: list[DraftChange]
    created: str


class DraftChangeEffect(TypedDict):
    seq: int
    description: str                       # "Move Rome under Italy"
    effect: str                            # "5 photos join (4 to 9)"
    knock_on: list[AlbumEffect]            # other albums a move or filter change affects
    problem: str | None                    # the rule this change breaks; Write refuses the draft while any is set


class DraftPreview(TypedDict):
    draft_id: str
    changes: list[DraftChangeEffect]
    can_write: bool
    photo_count: int                       # live preview: the selected album's count after the draft
    photo_ids: list[PhotoId]               # its first 50 photos, for the thumbnails


class DraftWriteResult(TypedDict):
    albums_changed: int
    created: dict[str, AlbumId]            # "new:<n>" -> the album ID given
    job_id: JobId | None                   # refresh of smart albums the draft affected


# --- Reading the tree ------------------------------------------------------------------------

@contract
def list_albums(ctx: RequestContext, parent_id: AlbumId | None = None, include_filter_albums: bool = True,
                cursor: str | None = None, page_size: int | None = None) -> Page[AlbumNode]:
    """One level of the album tree, in the operator's order: the top level when parent_id is None.

    Why: the Albums sidebar section, the Albums tab and, with
    include_filter_albums False, the Add to album picker (smart albums are left
    out because their rules decide what they hold).
    Errors: NOT_FOUND (unknown parent).
    """
    return _read.list_albums(ctx, parent_id, include_filter_albums, cursor, page_size)  # type: ignore[return-value]


@contract
def list_pinned_albums(ctx: RequestContext, cursor: str | None = None,
                       page_size: int | None = None) -> Page[AlbumNode]:
    """The Pinned section, also shown first on the phone, by name."""
    return _read.list_pinned(ctx, cursor, page_size)  # type: ignore[return-value]


@contract
def list_recent_albums(ctx: RequestContext, cursor: str | None = None,
                       page_size: int | None = None) -> Page[AlbumNode]:
    """Hand-picked albums photos were most recently added to, newest first (the top of the Add to album window)."""
    return _read.list_recent(ctx, cursor, page_size)  # type: ignore[return-value]


@contract
def find_albums(ctx: RequestContext, text: str, include_filter_albums: bool = True,
                cursor: str | None = None, page_size: int | None = None) -> Page[AlbumNode]:
    """Albums whose name contains the text, for the picker's search and phone search.

    Errors: INVALID_INPUT (empty text).
    """
    return _read.find(ctx, text, include_filter_albums, cursor, page_size)  # type: ignore[return-value]


@contract
def get_album(ctx: RequestContext, album_id: AlbumId) -> AlbumDetail:
    """One album with every setting and its counts.

    Errors: NOT_FOUND.
    """
    return _read.detail(ctx, album_id)  # type: ignore[return-value]


@contract
def list_album_photos(ctx: RequestContext, album_id: AlbumId, include_sub_albums: bool = False,
                      sort: list[SortKey] | None = None, cursor: str | None = None,
                      page_size: int | None = None) -> Page[PhotoSummary]:
    """The photos of an album: its own, or with everything below it (the view switch).

    Outcome: hand-picked albums in their manual order unless a sort is given or
    set; smart albums worked out now from their own rules, in their sort rule
    (date taken by default). Each photo once.
    Errors: NOT_FOUND, INVALID_INPUT (more than 3 sort keys, bad cursor).
    """
    return _read.photos(ctx, album_id, include_sub_albums, sort, cursor, page_size)  # type: ignore[return-value]


@contract
def list_generated_sub_albums(ctx: RequestContext, album_id: AlbumId, keys: list[str] | None = None,
                              cursor: str | None = None, page_size: int | None = None) -> Page[GeneratedAlbum]:
    """The generated sub-albums of a grouped smart album, one level at a time (keys None is the first).

    Why: "Spain 2025 > Nerja > July" builds itself from the album's grouping.
    A generated sub-album's photos are listed with C8 list_photos, using the
    filter "In album <album_id>" with the album's group_by and the keys.
    Errors: NOT_FOUND, CONFLICT (not a smart album, or it has no grouping),
    INVALID_INPUT (more keys than grouping levels).
    """
    return _read.generated(ctx, album_id, keys, cursor, page_size)  # type: ignore[return-value]


@contract
def list_photo_albums(ctx: RequestContext, photo_id: PhotoId) -> list[PhotoAlbum]:
    """Every album a photo is in and why (never more than a few hundred).

    Why: the details panel says which album put a photo there and whether a smart
    album's rules matched it; C11 uses albums as a date clue.
    Errors: NOT_FOUND.
    """
    return _read.photo_albums(ctx, photo_id)  # type: ignore[return-value]


@contract
def list_album_suggestions(ctx: RequestContext, album_id: AlbumId, cursor: str | None = None,
                           page_size: int | None = None) -> Page[PhotoSummary]:
    """The suggestions strip: photos that match the album's suggestion filter but are not in it yet.

    Outcome: candidates only; nothing is ever added on its own.
    Errors: NOT_FOUND, CONFLICT (not hand-picked, or no suggestion filter).
    """
    return _read.suggestions(ctx, album_id, cursor, page_size)  # type: ignore[return-value]


@contract
def list_album_history(ctx: RequestContext, album_id: AlbumId, cursor: str | None = None,
                       page_size: int | None = None) -> Page[AlbumHistoryEntry]:
    """An album's history, newest first, including after it was deleted.

    Errors: NOT_FOUND (no album with that ID ever existed).
    """
    return _read.history(ctx, album_id, cursor, page_size)  # type: ignore[return-value]


# --- Creating and changing albums ------------------------------------------------------------

@contract
def create_album(ctx: RequestContext, album: NewAlbum) -> AlbumDetail:
    """Make an album anywhere in the tree (New album, New smart album, + New album in the picker).

    Outcome: the album, recorded in its history. A smart album keeps its own
    copy of the rules and starts with the photos they match.
    Errors: INVALID_INPUT (bad name; a smart album without rules or with a bad
    filter; rules on a hand-picked album; write_tags False on a hand-picked
    album; tag_mode custom without tag_path; more than 3 group levels or sort
    keys), NOT_FOUND (parent, suggestion filter, an album its rules name is
    not an error: such a rule matches nothing), CONFLICT (name taken by another
    album; hand-picked inside a smart album; its rules refer to the album itself).
    """
    return get_album(ctx, _ops.run(ctx, lambda op: _ops.create(op, album)))


@contract
def create_album_from_filter(ctx: RequestContext, name: str, filter: Filter, parent_id: AlbumId | None,
                             group_by: list[GroupLevel] | None = None) -> AlbumDetail:
    """Save as smart album (from the filter bar): a smart album whose own rules are a copy of the filter.

    Outcome: the album; no saved filter is made (CC-018).
    Errors: INVALID_INPUT (bad name, a bad filter), CONFLICT (another album has
    the name), NOT_FOUND (parent).
    """
    return get_album(ctx, _make.from_filter(ctx, name, filter, parent_id, group_by))


@contract
def create_album_from_generated(ctx: RequestContext, album_id: AlbumId, keys: list[str],
                                name: str | None = None) -> AlbumDetail:
    """Make a separate album from a generated sub-album ("Spain 2025, Nerja").

    Outcome: a smart album beside the source album whose own rules are the
    source album's rules with the group's limit added. name None uses
    "<album>, <group label>".
    Errors: NOT_FOUND (album or group), CONFLICT (not a grouped smart album; name taken).
    """
    return get_album(ctx, _make.from_generated(ctx, album_id, keys, name))


@contract
def create_albums_from_groups(ctx: RequestContext, filter: Filter | None, group_by: list[GroupLevel],
                              groups: list[list[str]], parent_id: AlbumId | None) -> AlbumsMade:
    """Create albums for selected groups: one hand-picked album per group, named from the heading
    ("Christmas 2025" from the holiday's name template).

    Why: a holiday filter finds candidates that a person then keeps in hand-picked albums.
    Outcome: a re-run finds the albums it made before by their grouping key
    (christmas-2025) and adds only new photos, so nothing is duplicated.
    Errors: INVALID_INPUT (no groups, a bad filter), NOT_FOUND (parent, or a
    group the filter does not have), CONFLICT (the parent is a smart album).
    """
    return _make.from_groups(ctx, filter, group_by, groups, parent_id)  # type: ignore[return-value]


@contract
def preview_albums_from_tag(ctx: RequestContext, tag_path: str, mirror_branch: bool) -> TagAlbumsPreview:
    """How many albums Make album from this tag would create, before it does ("This creates 37 albums").

    Errors: NOT_FOUND (no such tag), NOT_AVAILABLE (tags off).
    """
    return _make.preview_from_tag(tag_path, mirror_branch)  # type: ignore[return-value]


@contract
def create_albums_from_tag(ctx: RequestContext, tag_path: str, membership: Literal["hand_picked", "filter"],
                           parent_id: AlbumId | None, mirror_branch: bool) -> AlbumsMade:
    """Make album from this tag: a deliberate action, never automatic.

    Outcome: one album for the tag (hand-picked: its photos added; filter: a
    smart album whose own rules are "tagged <path>") and, with mirror_branch,
    one sub-album per tag below it. An album of the same name under the same
    parent is reused (in updated); one elsewhere is a CONFLICT (D-23).
    Errors: NOT_FOUND (tag or parent), CONFLICT (hand-picked under a smart
    album, or a name taken elsewhere), NOT_AVAILABLE (tags off).
    """
    return _make.from_tag(ctx, tag_path, membership, parent_id, mirror_branch)  # type: ignore[return-value]


@contract
def create_folder_tree_album(ctx: RequestContext, session_id: SessionId, original_folder: str,
                             name: str | None = None, add_to: AlbumId | None = None) -> AlbumDetail:
    """The one album an import makes for a folder tree it brought in, when the operator ticked
    "Make an album from its folders" (called by C5; CC-008, CC-064).

    Outcome: one top-level smart album (name None: the folder's last part) whose
    own rules are "original folder under <folder>", grouped by the folder tree
    (filters group level "folder": a heading per folder, its own name only,
    nested), Write as tags on with its own name as the tag target, so each photo
    gets the folder path as a tag ("My Homes|NH", "Xmas|2025": every level, dates
    too), marked as a folder-tree album. No sub-album is
    ever made. A second import of the same tree reuses it (found by its folder,
    not its name). add_to: an album of the same name the operator chose to add
    these photos to: a smart album's rules gain "or original folder under
    <folder>"; a hand-picked album gets the session's photos from the folder.
    Errors: NOT_FOUND (session, add_to album, or no photo came from that folder),
    CONFLICT (name taken by another album, D-23).
    """
    return get_album(ctx, _make.folder_tree(ctx, session_id, original_folder, name, add_to))


# --- A folder-tree album's own folders (CC-067) -----------------------------------------------

@contract
def list_album_folders(ctx: RequestContext, album_id: AlbumId) -> list[AlbumFolder]:
    """A folder-tree album's folders, as a tree, for the album list's tree and the Folders view (CC-067).

    Outcome: the top folder first (folder '', named after the album), then every folder depth first, each
    folder's sub-folders by name (case ignored). A photo's folder is where Move to folder put it in this
    album, else where its original folder sits below the album's top folder; a photo under none of them
    sits in the top. Empty folders made with New folder here are listed too (photo_count 0).
    Errors: NOT_FOUND, INVALID_INPUT (not an album made from an imported folder tree).
    """
    return _folders.list_folders(ctx, album_id)  # type: ignore[return-value]


@contract
def list_album_folder_photos(ctx: RequestContext, album_id: AlbumId, folder: str, include_below: bool = False,
                             cursor: str | None = None, page_size: int | None = None) -> Page[PhotoId]:
    """The photos in one folder of a folder-tree album (and in the folders inside it, with include_below),
    in the album's order (CC-067). The grid itself uses the filter rule album_folder.

    Errors: NOT_FOUND (album, or a folder it does not have), INVALID_INPUT (not a folder-tree album).
    """
    return _folders.folder_photos(ctx, album_id, folder, include_below, cursor, page_size)  # type: ignore[return-value]


@contract
def set_album_folder(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId], folder: str) -> FolderMoveResult:
    """Move to folder (CC-067), or put photos in a folder (CC-069): put photos in a folder of a folder-tree album.

    Why: the operator reorganises an imported tree ("1957 › (07) July" was really 1958) inside the album.
    Outcome: the photos' place IN THIS ALBUM changes; where each was found at import (its original folder)
    never changes. Their album tag follows the folder ("Old Bower Pictures|1958"), through the album's tags,
    and the write job updates the files. One step in the album's history (folders), so Undo album change
    takes the whole move back. A later import of the same tree keeps the moves.
    A photo not yet in the album joins it in that folder (CC-069), as a file dropped in a folder: its place
    makes it a member, it gets the album's tag of that folder like the photos that came from there, and its
    original folder still never changes; added counts those. Undo album change takes them out again.
    Errors: NOT_FOUND (album, or a folder it does not have), INVALID_INPUT (not a folder-tree album; empty
    list, more than 10,000 IDs), CONFLICT (protected); per photo NOT_FOUND in failed (no such photo, or in
    the delete vault).
    """
    return live.follow(runtime.db().connection(), photo_ids,               # a Live Photo's clip too (CC-075)
                       lambda ids: _ops.run(ctx, lambda op: _folders.move(op, album_id, ids, folder)))


@contract
def create_album_folder(ctx: RequestContext, album_id: AlbumId, parent: str, name: str) -> AlbumFolder:
    """New folder here (CC-067): an empty folder inside a folder of a folder-tree album ('' the top).

    Outcome: the folder is kept while empty (AlbumFolders) and photos can be moved into it. One step in
    the album's history.
    Errors: NOT_FOUND (album, parent folder), INVALID_INPUT (not a folder-tree album; a name that is empty,
    holds / \\ or |, or is over 100 characters), CONFLICT (the parent has a folder of that name, case
    ignored; protected).
    """
    made = _ops.run(ctx, lambda op: _folders.create(op, album_id, parent, name))
    return next(f for f in list_album_folders(ctx, album_id) if f["folder"] == made)


@contract
def update_album_folder(ctx: RequestContext, album_id: AlbumId, folder: str, name: str) -> AlbumFolder:
    """Rename folder (CC-067): a folder of a folder-tree album gets a new name.

    Outcome: every photo in it and in the folders inside it moves with it (their album tags follow, as
    with set_album_folder); original folders never change. One step in the album's history.
    Errors: NOT_FOUND (album, folder), INVALID_INPUT (not a folder-tree album; the top folder, which the
    album's name names; a bad name), CONFLICT (a folder beside it has that name; protected).
    """
    renamed = _ops.run(ctx, lambda op: _folders.rename(op, album_id, folder, name))
    return next(f for f in list_album_folders(ctx, album_id) if f["folder"] == renamed)


@contract
def delete_album_folder(ctx: RequestContext, album_id: AlbumId, folder: str) -> None:
    """Remove empty folder (CC-067): take away a folder that holds no photo, nor any folder inside it.

    Errors: NOT_FOUND (album, folder), INVALID_INPUT (not a folder-tree album; the top folder), CONFLICT
    (it still holds photos: move them out first; protected).
    """
    _ops.run(ctx, lambda op: _folders.remove(op, album_id, folder))


@contract
def update_album(ctx: RequestContext, album_id: AlbumId, changes: AlbumChange) -> AlbumDetail:
    """Rename an album or change its settings (a smart album's rules, grouping, Write as tags,
    suggestion filter, sort, tag target, export settings).

    Outcome: the album as saved, recorded in its history for a rename. A rename
    or tag target change retags its photos (pending for the write job); new
    rules change only this album (Save rules on the Albums tab). Values it
    already has are not changes.
    Errors: NOT_FOUND (album, suggestion filter, export root), INVALID_INPUT (as
    create_album; rules or grouping on a hand-picked album; a bad filter; sort
    on a smart album with no keys; Meural or Google Photos target without
    target_ref), CONFLICT (protected; name taken; its rules refer to itself).
    """
    _ops.run(ctx, lambda op: _ops.update(op, album_id, changes))
    return get_album(ctx, album_id)


@contract
def set_album_parent(ctx: RequestContext, album_id: AlbumId, parent_id: AlbumId | None,
                     position: int | None = None) -> AlbumDetail:
    """Move an album (and everything below it) under another album, or to the top; position orders it among the siblings.

    Outcome: the album has its one new parent (drag an album onto another on the
    Albums tab); a smart album keeps its rules; the moved albums' photos are
    retagged (pending). Moving within the same parent only reorders.
    Errors: NOT_FOUND, CONFLICT (into itself or its own branch; hand-picked
    into a smart album; out of or into a protected album; name taken; a smart
    album moved under an album its rules leave out of reach, so that its rules
    would refer to itself).
    """
    _ops.run(ctx, lambda op: _ops.move(op, album_id, parent_id, position))
    return get_album(ctx, album_id)


@contract
def preview_album_move(ctx: RequestContext, album_id: AlbumId, parent_id: AlbumId | None) -> AlbumMoveImpact:
    """What a move would change before it is made, including smart albums whose rules see new photos.

    Errors: NOT_FOUND, CONFLICT (a move set_album_parent would refuse).
    """
    return _preview.move(ctx, album_id, parent_id)  # type: ignore[return-value]


@contract
def set_album_membership(ctx: RequestContext, album_id: AlbumId, membership: Membership,
                         rules: Filter | None = None) -> AlbumDetail:
    """Change kind: hand-picked to smart (with its new rules) or smart to hand-picked.

    Outcome: smart to hand-picked keeps the photos it matches now as its hand-
    picked photos and forgets its rules; hand-picked to smart drops its
    hand-picked photos (and their album tags). Recorded in its history as a convert.
    Errors: NOT_FOUND, INVALID_INPUT (smart without rules, a bad filter; rules
    for hand-picked), CONFLICT (protected; to hand-picked inside a smart album;
    to smart while it holds hand-picked sub-albums; its rules refer to itself).
    """
    _ops.run(ctx, lambda op: _ops.convert(op, album_id, membership, rules))
    return get_album(ctx, album_id)


@contract
def set_album_protected(ctx: RequestContext, album_id: AlbumId, protected: bool) -> AlbumDetail:
    """Switch Protect on or off. Recorded in history as protect or unprotect.

    Errors: NOT_FOUND.
    """
    _ops.run(ctx, lambda op: _ops.protect(op, album_id, protected))
    return get_album(ctx, album_id)


@contract
def set_album_pinned(ctx: RequestContext, album_id: AlbumId, pinned: bool) -> AlbumDetail:
    """Pin or unpin an album. Allowed on protected albums.

    Errors: NOT_FOUND.
    """
    _ops.run(ctx, lambda op: _ops.pin(op, album_id, pinned))
    return get_album(ctx, album_id)


@contract
def get_album_cover(ctx: RequestContext, album_id: AlbumId) -> PhotoSummary | None:
    """The photo an album shows as its cover (CC-062), on the cover wall and in the album list.

    Outcome: the cover chosen with set_album_cover while that photo is still in the album or an
    album inside it (not removed, not in the delete vault, still matching a smart album's rules);
    otherwise the album's first photo as list_album_photos orders it; for an album with no photos of
    its own, the first photo of the albums inside it; None when it holds no photo at all.
    Errors: NOT_FOUND.
    """
    return _ops.get_cover(ctx, album_id)  # type: ignore[return-value]


@contract
def set_album_cover(ctx: RequestContext, album_id: AlbumId, photo_id: PhotoId | None) -> PhotoSummary | None:
    """Set as album cover (CC-062): choose the photo the album shows, or None to go back to its first photo.

    Why: the first photo is often not the one that says what the album is.
    Outcome: the choice is kept (audited as the album's cover_photo_id; allowed on protected albums, as
    Pin is) and the cover now shown is returned, as get_album_cover gives it. If the photo later leaves
    the album or is deleted, the album shows its first photo again.
    Errors: NOT_FOUND (album), INVALID_INPUT (a photo that is not in the album or an album inside it).
    """
    _ops.run(ctx, lambda op: _ops.set_cover(op, album_id, photo_id))
    return get_album_cover(ctx, album_id)


@contract
def set_album_shared_with(ctx: RequestContext, album_id: AlbumId, person_ids: list[PersonId]) -> AlbumDetail:
    """Who can see it (CC-019): the people the album is shared with, besides the operator.

    Why: the Albums tab's "Who can see it" chips; they see the album's photos,
    whoever's photos they are. Stored only: sharing to other computers and
    phones starts with 4.0.
    Outcome: shared_with is exactly these people, in the order given, each
    once; the operator (person 1) is always able to see it and is dropped from
    the list. Allowed on protected albums. Audited; not album history.
    Errors: NOT_FOUND (album, or a person that does not exist), INVALID_INPUT
    (not a list of person IDs, more than MAX_SHARED_WITH).
    """
    _ops.run(ctx, lambda op: _ops.share(op, album_id, person_ids))
    return get_album(ctx, album_id)


@contract
def preview_delete_album(ctx: RequestContext, album_id: AlbumId) -> AlbumDeletePreview:
    """What deleting an album and its branch would take away, before it is done.

    Errors: NOT_FOUND.
    """
    return _preview.delete(ctx, album_id)  # type: ignore[return-value]


@contract
def delete_album(ctx: RequestContext, album_id: AlbumId) -> AlbumDeleteResult:
    """Delete an album and every album below it. Photos stay in the archive.

    Outcome: the albums are gone (their history kept); tags they wrote are
    removed (smart albums only if Write as tags was on; plain keywords stay
    while anything else wants them) and the photos queued for the write job.
    Another smart album's in_album rule naming it then matches no photos.
    Errors: NOT_FOUND, CONFLICT (the album, an album above it or an album below
    it is protected).
    """
    deleted, losing = _ops.run(ctx, lambda op: _ops.delete(op, album_id))
    return {"albums_deleted": deleted, "photos_losing_tags": losing}


@contract
def preview_album_merge(ctx: RequestContext, album_id: AlbumId, into_album_id: AlbumId) -> AlbumMergeResult:
    """What Merge into would do: how many photos are new to the target.

    Errors: NOT_FOUND, CONFLICT (as delete_album_by_merging).
    """
    return {"photos_added": len(_ops.check_merge(ctx, album_id, into_album_id)[2]), "album_deleted": album_id}


@contract
def delete_album_by_merging(ctx: RequestContext, album_id: AlbumId, into_album_id: AlbumId) -> AlbumMergeResult:
    """Merge into: add the album's photos to the target album, then delete it.

    Outcome: one step in history (merge); the merged album's sub-albums move to the target.
    Errors: NOT_FOUND, INVALID_INPUT (the same album), CONFLICT (either is not
    hand-picked; the merged album is protected; the target is inside the merged
    album; a sub-album name is taken in the target).
    """
    added = _ops.run(ctx, lambda op: _ops.merge(op, album_id, into_album_id))
    return {"photos_added": added, "album_deleted": album_id}


@contract
def undo_album_change(ctx: RequestContext, album_id: AlbumId | None = None) -> AlbumHistoryEntry:
    """Ctrl+Z on the Albums tab: reverse the newest tree change (move, rename, convert,
    protect, merge or delete) made by this user.

    Outcome: the change is put back and recorded as a new history entry; the
    entry undone is returned. A deleted album comes back with its ID, settings,
    photos and sub-albums.
    album_id: the album the caller means; when the newest change is another
    album's, nothing is changed (CC-090).
    Errors: CONFLICT (nothing to undo, not that album's, or a later change makes it impossible,
    such as another album now having the name).
    """
    return _undo.undo(ctx, album_id)  # type: ignore[return-value]


# --- Photos in hand-picked albums ------------------------------------------------------------

@contract
def add_to_album(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId]) -> BatchResult:
    """Add photos to an album (key A, the preview window, Import History, the suggestions strip, a drop).

    Outcome (CC-069, by list_album_targets' add_by): a hand-picked album holds each photo (at the end of a
    manual order) and gives it the album's tags; a folder-tree album holds the photos not in it yet in its
    top folder (album_history "folders": undo_album_change takes them out again); a smart album whose rules
    tags can meet gives the photos those tags (ratings.add_tags: ratings.undo_last_apply takes them back),
    and changed counts the photos that joined. The album goes to the top of the recent albums.
    Errors: NOT_FOUND (album), CONFLICT (a smart album whose rules tags cannot meet, or that holds every
    photo; a protected folder-tree album; the message says why), INVALID_INPUT (empty list, more than
    10,000 IDs), NOT_AVAILABLE (tags off, for a tag-driven album); per photo NOT_FOUND in failed, and for a
    tag-driven album CONFLICT for a photo that got the tags but is still waiting in review.
    """
    chosen = len(photo_ids) if isinstance(photo_ids, list) else 0
    photo_ids, clips = live.with_motion(runtime.db().connection(), photo_ids)   # a Live Photo's clip too (CC-075)
    return live.only_stills(_add_to_album(ctx, album_id, photo_ids), clips, chosen)


def _add_to_album(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId]) -> BatchResult:
    a = _st.album(album_id)
    if a["membership"] == "hand_picked":
        return _ops.run(ctx, lambda op: _ops.add(op, album_id, photo_ids))
    if a["is_folder_tree"]:
        r = _ops.run(ctx, lambda op: _folders.move(op, album_id, photo_ids, "", only_new=True))
        _ops.run(ctx, lambda op: _ops.touch_recent(op, album_id))
        return {"changed": r["added"], "failed": r["failed"]}
    r = _targets.add_by_tags(ctx, a, photo_ids)
    if r["changed"]:
        _ops.run(ctx, lambda op: _ops.touch_recent(op, album_id))
    return r  # type: ignore[return-value]


@contract
def list_album_targets(ctx: RequestContext) -> list[AlbumTarget]:
    """Every album, in the tree's order, with how it takes photos: for the Add to album picker (CC-069).

    Why: the picker lists every album, both kinds, and greys none out: an album that cannot take photos
    says why in plain words (its rules decide by dates or places; it holds every photo; it is protected).
    Outcome: each album once, its albums right after it (depth first, the operator's order).
    """
    return _targets.targets(ctx)  # type: ignore[return-value]


@contract
def remove_from_album(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId]) -> BatchResult:
    """Take photos out of a hand-picked album, or out of a folder-tree album they were put in (CC-069);
    they stay in the archive.

    Outcome: the album's tags are removed from those photos (pending for the write job). A folder-tree
    album lets go only of photos put in by hand (one album_history "folders" step: undo_album_change puts
    them back); a photo that came from its folders on the drive stays (CONFLICT in failed).
    Errors: NOT_FOUND (album), CONFLICT (any other smart album; protected),
    INVALID_INPUT (empty list); per photo NOT_FOUND in failed.
    """
    a = _st.album(album_id)

    def remove(ids: list[PhotoId]) -> BatchResult:
        if a["membership"] == "filter" and a["is_folder_tree"]:
            return _ops.run(ctx, lambda op: _folders.take_out(op, a, ids))  # type: ignore[return-value]
        return _ops.run(ctx, lambda op: _ops.remove(op, album_id, ids))
    return live.follow(runtime.db().connection(), photo_ids, remove)     # a Live Photo's clip too (CC-075)


@contract
def set_album_order(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId]) -> BatchResult:
    """Use this order: the given photos first, in this order; the album's other photos follow in their old order.

    Outcome: the album's sort becomes manual; changed counts photos whose place moved.
    Errors: NOT_FOUND (album), CONFLICT (not hand-picked; protected),
    INVALID_INPUT (empty list); per photo NOT_FOUND in failed for photos not in the album.
    """
    return _ops.run(ctx, lambda op: _ops.order(op, album_id, photo_ids))


# --- Smart albums ----------------------------------------------------------------------------

@contract
def preview_refresh_filter_album(ctx: RequestContext, album_id: AlbumId) -> RefreshPreview:
    """How many photos would join or leave a smart album if it were re-run now.

    Errors: NOT_FOUND, CONFLICT (not a smart album).
    """
    return _refresh.preview(ctx, album_id)  # type: ignore[return-value]


@contract
def start_refresh_filter_album(ctx: RequestContext, album_id: AlbumId) -> JobId:
    """Refresh: re-run a smart album by hand (rules based on the passing of time, or repair).

    Outcome: a refresh_album job; its result is {changed, failed, joined, left}
    and the album's last_refresh is set. Write-as-tags albums queue tag changes.
    Errors: NOT_FOUND, CONFLICT (not a smart album).
    """
    _refresh.filter_album(album_id)
    return _refresh.submit(ctx, [album_id])


@contract
def start_refresh_filter_albums(ctx: RequestContext) -> JobId:
    """Refresh every smart album at once (Refresh filter albums utility, CC-004 item 25).

    Why: filters based on the passing of time ("last 30 days") drift; the
    Utilities window runs this now or on a schedule.
    Outcome: one refresh_album job over every smart album; its result is
    {changed (albums), failed, joined, left} and each album's last_refresh is
    set. Write-as-tags albums queue tag changes. With no smart albums the
    job finishes at once with changed 0.
    Errors: none.
    """
    return _refresh.submit(ctx, _refresh.filter_album_ids())


@contract
def check_filter_albums_for_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> FilterAlbumCheck:
    """Check changed or newly imported photos against every smart album, never the whole archive.

    Why: called after an import, a date fix, a new position, a rating or a tag
    (C5, C10, C11, L3), starting from the ChangeLog entry each change makes.
    Outcome: Write-as-tags albums add or remove their tags; cached counts are updated.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs).
    """
    return _refresh.check_photos(ctx, photo_ids)  # type: ignore[return-value]


# --- Album drafts (the retired album tree editor; kept for batch changes) ---------------------

@contract
def create_album_draft(ctx: RequestContext) -> AlbumDraft:
    """Start a draft: changes collected and applied together on Write (the Albums tab saves at once, D-44)."""
    return _drafts.create(ctx)  # type: ignore[return-value]


@contract
def list_album_drafts(ctx: RequestContext, cursor: str | None = None,
                      page_size: int | None = None) -> Page[AlbumDraft]:
    """Drafts not yet written or discarded, newest first, so the editor can reopen one after a restart."""
    return _drafts.list_drafts(cursor, page_size)  # type: ignore[no-any-return]


@contract
def get_album_draft(ctx: RequestContext, draft_id: str) -> AlbumDraft:
    """One draft with its changes in order.

    Errors: NOT_FOUND.
    """
    return _drafts.get(draft_id)  # type: ignore[return-value]


@contract
def add_album_draft_change(ctx: RequestContext, draft_id: str, change: NewDraftChange) -> AlbumDraft:
    """Add a change to the end of a draft. Nothing in the tree changes.

    Errors: NOT_FOUND (draft, or an album_ref that is neither an album nor a
    "new:<n>" made earlier in the draft), INVALID_INPUT (unknown change type, a
    payload missing what its type needs, more than 1,000 changes).
    """
    return _drafts.add_change(draft_id, change)  # type: ignore[return-value]


@contract
def remove_album_draft_change(ctx: RequestContext, draft_id: str, seq: int) -> AlbumDraft:
    """Take one change back out of a draft.

    Errors: NOT_FOUND (draft or seq), CONFLICT (a later change in the draft uses
    the album this change creates).
    """
    return _drafts.remove_change(draft_id, seq)  # type: ignore[return-value]


@contract
def preview_album_draft(ctx: RequestContext, draft_id: str, album_ref: str | None = None) -> DraftPreview:
    """Changes waiting: each change with its effect and knock-on effects, any rule it breaks,
    and the live count and thumbnails for album_ref (the selected album) after the draft.

    Errors: NOT_FOUND (draft, or album_ref).
    """
    return _drafts.preview(ctx, draft_id, album_ref)  # type: ignore[return-value]


@contract
def update_albums_from_draft(ctx: RequestContext, draft_id: str) -> DraftWriteResult:
    """Write (Ctrl+S): apply every change of a draft in order, in one transaction, then delete the draft.

    Outcome: all changes are made and recorded in history, or none are.
    Errors: NOT_FOUND, CONFLICT (any change breaks a rule; details["seq"] and
    details["problem"] say which; the draft is kept), INVALID_INPUT (a smart
    album without rules).
    """
    return _drafts.write(ctx, draft_id)  # type: ignore[return-value]


@contract
def delete_album_draft(ctx: RequestContext, draft_id: str) -> None:
    """Discard: throw a draft away; nothing in the tree changes.

    Errors: NOT_FOUND.
    """
    _drafts.delete(draft_id)
