"""C9 Albums: the contract.

What: the album tree and everything done to it: list, create, change, move,
protect, pin, convert, merge and delete albums; add, remove and order photos
in hand-picked albums; the album tree editor's drafts (Write and Discard);
album history and Undo; filter albums (where they look, grouping into
generated sub-albums, Refresh, Save as album); suggestion filters; albums made
from groups, from a tag and from an imported folder tree; and an album's
export settings (running exports is L1's).
Why: there is one kind of album, getting its photos by hand (hand-picked),
from one saved filter (filter) or not at all (none), and every screen and
device changes the tree the same way (Spec 3, Viewer and albums; Spec 7,
Album tree editor, Saved filters and Add to album).
Outcome: one set of functions behind the sidebar, the Add to album picker, the
album tree editor and the phone, each change recorded through the audit route
and in AlbumHistory.

Rules every function here follows:
- One source per album: hand-picked or filter, never both. A filter album
  points to one saved filter (C8) and must have a scope (where it looks):
  "parent" (the photos hand-picked into the parent or any hand-picked album
  below it; a filter-album parent's worked-out photos), "album" (the same,
  from the top-level album) or "archive". Top-level filter albums allow only
  "archive". Filter album members are worked out, never stored.
- Nothing hand-picked or none may sit inside a filter album (CONFLICT); a
  filter album may sit under any album. An album cannot go inside itself or
  its own branch, and cannot refer to itself through an in_album rule,
  directly or through a chain (CONFLICT).
- Album names have text, no '|', at most 100 characters, and are unique among
  every other album, ignoring case (D-23; CONFLICT).
- Protect: a protected album, or any album inside a protected one, cannot be
  deleted, changed, moved, converted, merged or have photos removed (CONFLICT)
  until Protect is switched off. Adding photos, Pin and Protect itself are
  allowed. Pin only shows the album in the Pinned section and first on the
  phone.
- Add to album refuses filter and none albums (CONFLICT); manual order exists
  only for hand-picked albums.
- Album tags: hand-picked albums always write tags (write_tags is always on
  for them); filter albums only with Write as tags on. The album's path goes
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

from core.albums import _drafts, _make, _ops, _preview, _read, _refresh, _undo
from core.contracts.context import RequestContext
from core.contracts.shapes import (Album, AlbumId, BatchResult, FilterId, JobId, Page, PhotoId, PhotoSummary,
                                   RootId, SessionId)
from core.filters.service import Filter, GroupLevel, SortKey
from core.shared.runtime import NotBuilt, contract

Membership = Literal["hand_picked", "filter", "none"]
Scope = Literal["parent", "album", "archive"]
MAX_GROUP_LEVELS = 3


class AlbumNode(Album):
    """An album as the tree shows it."""
    has_children: bool
    path: list[str]                        # names from the top, ending with this album


class AlbumDetail(AlbumNode):
    """Everything the album tree editor shows for one album."""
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
    photo_count_with_sub_albums: int
    last_refresh: str | None


class NewAlbum(TypedDict):
    name: str
    parent_id: NotRequired[AlbumId | None]
    membership: NotRequired[Membership]    # default hand_picked
    filter_id: NotRequired[FilterId | None]
    scope: NotRequired[Scope | None]
    group_by: NotRequired[list[GroupLevel]]
    write_tags: NotRequired[bool]          # filter albums; default off
    suggest_filter_id: NotRequired[FilterId | None]
    sort: NotRequired[list[SortKey]]
    tag_mode: NotRequired[Literal["album_path", "custom"]]
    tag_path: NotRequired[str | None]
    is_protected: NotRequired[bool]
    is_pinned: NotRequired[bool]
    position: NotRequired[int | None]      # place among siblings; None = last


class AlbumChange(TypedDict, total=False):
    """Settings update_album changes; keys not given are kept. Parent, membership, Protect
    and Pin have their own calls."""
    name: str
    filter_id: FilterId
    scope: Scope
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
    """A generated sub-album of a grouped filter album (shown in italics)."""
    keys: list[str]                        # the group keys down to this one (C8 PhotoGroup.keys)
    label: str
    count: int
    has_children: bool


class PhotoAlbum(TypedDict):
    """Why a photo is in an album, for the details panel."""
    album_id: AlbumId
    path: list[str]
    membership: Literal["hand_picked", "filter"]
    filter_id: FilterId | None             # filter albums: the filter that matched
    scope: Scope | None                    # and where it searched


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


HistoryAction = Literal["create", "rename", "move", "convert", "delete", "merge", "protect", "unprotect"]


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
    move: {parent_ref: str | None, position}; delete: {}; convert: {membership, filter_id, scope};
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
    job_id: JobId | None                   # refresh of filter albums the draft affected


# --- Reading the tree ------------------------------------------------------------------------

@contract
def list_albums(ctx: RequestContext, parent_id: AlbumId | None = None, include_filter_albums: bool = True,
                cursor: str | None = None, page_size: int | None = None) -> Page[AlbumNode]:
    """One level of the album tree, in the operator's order: the top level when parent_id is None.

    Why: the Albums sidebar section, the album tree editor and, with
    include_filter_albums False, the Add to album picker (filter albums are left
    out because a filter decides what they hold).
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
    set; filter albums worked out now from their filter and scope, in their sort
    rule (date taken by default). Each photo once.
    Errors: NOT_FOUND, INVALID_INPUT (more than 3 sort keys, bad cursor).
    """
    return _read.photos(ctx, album_id, include_sub_albums, sort, cursor, page_size)  # type: ignore[return-value]


@contract
def list_generated_sub_albums(ctx: RequestContext, album_id: AlbumId, keys: list[str] | None = None,
                              cursor: str | None = None, page_size: int | None = None) -> Page[GeneratedAlbum]:
    """The generated sub-albums of a grouped filter album, one level at a time (keys None is the first).

    Why: "Spain 2025 > Nerja > July" builds itself from the album's grouping.
    A generated sub-album's photos are listed with C8 list_photos, using the
    filter "In album <album_id>" with the album's group_by and the keys.
    Errors: NOT_FOUND, CONFLICT (not a filter album, or it has no grouping),
    INVALID_INPUT (more keys than grouping levels).
    """
    return _read.generated(ctx, album_id, keys, cursor, page_size)  # type: ignore[return-value]


@contract
def list_photo_albums(ctx: RequestContext, photo_id: PhotoId) -> list[PhotoAlbum]:
    """Every album a photo is in and why (never more than a few hundred).

    Why: the details panel says which album put a photo there and, for a filter
    album, which filter matched and where it searched; C11 uses albums as a date clue.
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
    """Make an album anywhere in the tree (+ Album in the picker or the editor).

    Outcome: the album, recorded in its history. A filter album starts with
    the filter's photos.
    Errors: INVALID_INPUT (bad name; a filter album without filter_id or scope:
    "Choose where its filter looks"; scope other than archive at the top level;
    filter_id or scope on a hand-picked or none album; write_tags False on a
    hand-picked album; tag_mode custom without tag_path; more than 3 group
    levels or sort keys), NOT_FOUND (parent, saved filter or suggestion
    filter), CONFLICT (name taken by another album; hand-picked or none inside
    a filter album; the filter refers to the album through in_album).
    """
    return get_album(ctx, _ops.run(ctx, lambda op: _ops.create(op, album)))


@contract
def create_album_from_filter(ctx: RequestContext, name: str, filter: Filter, parent_id: AlbumId | None,
                             scope: Scope | None, group_by: list[GroupLevel] | None = None) -> AlbumDetail:
    """Save as album (from the filter bar): save the filter as a saved filter and make a filter album pointing to it.

    Outcome: a saved filter named after the album (C8 create_saved_filter) and the album.
    Errors: INVALID_INPUT (scope None: "Choose where its filter looks", as
    create_album; a bad filter), CONFLICT (a saved filter or sibling album has
    the name), NOT_FOUND (parent).
    """
    return get_album(ctx, _make.from_filter(ctx, name, filter, parent_id, scope, group_by))


@contract
def create_album_from_generated(ctx: RequestContext, album_id: AlbumId, keys: list[str],
                                name: str | None = None) -> AlbumDetail:
    """Make a separate album from a generated sub-album ("Spain 2025, Nerja").

    Outcome: a new saved filter, the album's filter with the group's limit
    added, and a filter album using it beside the source album, with the same
    scope. name None uses "<album>, <group label>".
    Errors: NOT_FOUND (album or group), CONFLICT (not a grouped filter album; name taken).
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
    group the filter does not have), CONFLICT (the parent is a filter album).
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
    saved filter "tagged <path>" with scope archive) and, with mirror_branch,
    one sub-album per tag below it. An album of the same name under the same
    parent is reused (in updated); one elsewhere is a CONFLICT (D-23).
    Errors: NOT_FOUND (tag or parent), CONFLICT (hand-picked under a filter
    album, or a name taken elsewhere), NOT_AVAILABLE (tags off).
    """
    return _make.from_tag(ctx, tag_path, membership, parent_id, mirror_branch)  # type: ignore[return-value]


@contract
def create_folder_tree_album(ctx: RequestContext, session_id: SessionId, original_folder: str,
                             name: str | None = None) -> AlbumDetail:
    """The filter album an import makes for a folder tree it brought in (called by C5).

    Outcome: a saved filter "original folder under <folder>" and a top-level
    filter album (name None: the folder's last part) grouped by original folder,
    scope archive, Write as tags on, marked as a folder-tree album. A second
    import of the same tree reuses it.
    Errors: NOT_FOUND (session, or no photo came from that folder), CONFLICT
    (name taken by another top-level album).
    """
    return get_album(ctx, _make.folder_tree(ctx, session_id, original_folder, name))


@contract
def update_album(ctx: RequestContext, album_id: AlbumId, changes: AlbumChange) -> AlbumDetail:
    """Rename an album or change its settings (filter, scope, grouping, Write as tags, suggestion
    filter, sort, tag target, export settings).

    Outcome: the album as saved, recorded in its history for a rename. A rename
    or tag target change retags its photos (pending for the write job). Values
    it already has are not changes.
    Errors: NOT_FOUND (album, saved filter, export root), INVALID_INPUT (as
    create_album; filter settings on a hand-picked or none album; sort on a
    filter album with no keys; Meural or Google Photos target without target_ref),
    CONFLICT (protected; name taken; self-reference through in_album).
    """
    _ops.run(ctx, lambda op: _ops.update(op, album_id, changes))
    return get_album(ctx, album_id)


@contract
def set_album_parent(ctx: RequestContext, album_id: AlbumId, parent_id: AlbumId | None,
                     position: int | None = None) -> AlbumDetail:
    """Move an album (and everything below it) under another album, or to the top; position orders it among the siblings.

    Outcome: the album has its one new parent; a filter album keeps where it
    looks; the moved albums' photos are retagged (pending). Moving within the
    same parent only reorders.
    Errors: NOT_FOUND, CONFLICT (into itself or its own branch; hand-picked or
    none into a filter album; out of or into a protected album; name taken
    among the new siblings; a filter album with scope parent or album moved to
    the top level).
    """
    _ops.run(ctx, lambda op: _ops.move(op, album_id, parent_id, position))
    return get_album(ctx, album_id)


@contract
def preview_album_move(ctx: RequestContext, album_id: AlbumId, parent_id: AlbumId | None) -> AlbumMoveImpact:
    """What a move would change before it is made, including filter albums whose scope sees new photos.

    Errors: NOT_FOUND, CONFLICT (a move set_album_parent would refuse).
    """
    return _preview.move(ctx, album_id, parent_id)  # type: ignore[return-value]


@contract
def set_album_membership(ctx: RequestContext, album_id: AlbumId, membership: Membership,
                         filter_id: FilterId | None = None, scope: Scope | None = None) -> AlbumDetail:
    """Convert an album between hand-picked, filter and none.

    Outcome: filter to hand-picked keeps the photos it matches now as its hand-
    picked photos; hand-picked to filter or none drops its hand-picked photos
    (and their album tags). Recorded in its history as a convert.
    Errors: NOT_FOUND, INVALID_INPUT (filter without filter_id or scope; filter_id
    or scope for another membership), CONFLICT (protected; to hand-picked or
    none inside a filter album; to filter while it holds hand-picked or none
    sub-albums; self-reference through in_album).
    """
    _ops.run(ctx, lambda op: _ops.convert(op, album_id, membership, filter_id, scope))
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
def preview_delete_album(ctx: RequestContext, album_id: AlbumId) -> AlbumDeletePreview:
    """What deleting an album and its branch would take away, before it is done.

    Errors: NOT_FOUND.
    """
    return _preview.delete(ctx, album_id)  # type: ignore[return-value]


@contract
def delete_album(ctx: RequestContext, album_id: AlbumId) -> AlbumDeleteResult:
    """Delete an album and every album below it. Photos stay in the archive.

    Outcome: the albums are gone (their history kept); tags they wrote are
    removed (filter albums only if Write as tags was on; plain keywords stay
    while anything else wants them) and the photos queued for the write job.
    A saved filter's in_album rule naming it then matches no photos.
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
def undo_album_change(ctx: RequestContext) -> AlbumHistoryEntry:
    """Ctrl+Z in the album tree editor: reverse the newest tree change (move, rename, convert,
    protect, merge or delete) made by this user.

    Outcome: the change is put back and recorded as a new history entry; the
    entry undone is returned. A deleted album comes back with its ID, settings,
    photos and sub-albums.
    Errors: CONFLICT (nothing to undo, or a later change makes it impossible,
    such as another album now having the name).
    """
    return _undo.undo(ctx)  # type: ignore[return-value]


# --- Photos in hand-picked albums ------------------------------------------------------------

@contract
def add_to_album(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId]) -> BatchResult:
    """Add photos to a hand-picked album (key A, the preview window, Import History, the suggestions strip).

    Outcome: each photo is in the album (at the end of a manual order) and gets
    the album's tags; the album goes to the top of the recent albums.
    Errors: NOT_FOUND (album), CONFLICT (a filter or none album), INVALID_INPUT
    (empty list, more than 10,000 IDs); per photo NOT_FOUND in failed.
    """
    return _ops.run(ctx, lambda op: _ops.add(op, album_id, photo_ids))


@contract
def remove_from_album(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId]) -> BatchResult:
    """Take photos out of a hand-picked album; they stay in the archive.

    Outcome: the album's tags are removed from those photos (pending for the write job).
    Errors: NOT_FOUND (album), CONFLICT (a filter or none album; protected),
    INVALID_INPUT (empty list); per photo NOT_FOUND in failed.
    """
    return _ops.run(ctx, lambda op: _ops.remove(op, album_id, photo_ids))


@contract
def set_album_order(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId]) -> BatchResult:
    """Use this order: the given photos first, in this order; the album's other photos follow in their old order.

    Outcome: the album's sort becomes manual; changed counts photos whose place moved.
    Errors: NOT_FOUND (album), CONFLICT (not hand-picked; protected),
    INVALID_INPUT (empty list); per photo NOT_FOUND in failed for photos not in the album.
    """
    return _ops.run(ctx, lambda op: _ops.order(op, album_id, photo_ids))


# --- Filter albums ---------------------------------------------------------------------------

@contract
def preview_refresh_filter_album(ctx: RequestContext, album_id: AlbumId) -> RefreshPreview:
    """How many photos would join or leave a filter album if it were re-run now.

    Errors: NOT_FOUND, CONFLICT (not a filter album).
    """
    return _refresh.preview(ctx, album_id)  # type: ignore[return-value]


@contract
def start_refresh_filter_album(ctx: RequestContext, album_id: AlbumId) -> JobId:
    """Refresh: re-run a filter album by hand (filters based on the passing of time, or repair).

    Outcome: a refresh_album job; its result is {changed, failed, joined, left}
    and the album's last_refresh is set. Write-as-tags albums queue tag changes.
    Errors: NOT_FOUND, CONFLICT (not a filter album).
    """
    _refresh.filter_album(album_id)
    return _refresh.submit(ctx, [album_id])


@contract
def start_refresh_filter_albums(ctx: RequestContext) -> JobId:
    """Refresh every filter album at once (Refresh filter albums utility, CC-004 item 25).

    Why: filters based on the passing of time ("last 30 days") drift; the
    Utilities window runs this now or on a schedule.
    Outcome: one refresh_album job over every filter album; its result is
    {changed (albums), failed, joined, left} and each album's last_refresh is
    set. Write-as-tags albums queue tag changes. With no filter albums the
    job finishes at once with changed 0.
    Errors: none.
    """
    raise NotBuilt("albums.start_refresh_filter_albums")


@contract
def start_update_filter_albums(ctx: RequestContext, filter_id: FilterId) -> JobId:
    """Apply a changed saved filter to every album that uses it (called by C8 update_saved_filter after its preview).

    Outcome: a refresh_album job; its result is {changed (albums), failed,
    joined, left}.
    Errors: NOT_FOUND (saved filter).
    """
    return _refresh.start_for_filter(ctx, filter_id)


@contract
def check_filter_albums_for_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> FilterAlbumCheck:
    """Check changed or newly imported photos against every filter album, never the whole archive.

    Why: called after an import, a date fix, a new position, a rating or a tag
    (C5, C10, C11, L3), starting from the ChangeLog entry each change makes.
    Outcome: Write-as-tags albums add or remove their tags; cached counts are updated.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs).
    """
    return _refresh.check_photos(ctx, photo_ids)  # type: ignore[return-value]


# --- Album tree editor drafts ----------------------------------------------------------------

@contract
def create_album_draft(ctx: RequestContext) -> AlbumDraft:
    """Start a draft for the album tree editor. Every change is a draft until Write."""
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
    details["problem"] say which; the draft is kept), INVALID_INPUT (a filter
    album still needs where it looks: "Choose where its filter looks").
    """
    return _drafts.write(ctx, draft_id)  # type: ignore[return-value]


@contract
def delete_album_draft(ctx: RequestContext, draft_id: str) -> None:
    """Discard: throw a draft away; nothing in the tree changes.

    Errors: NOT_FOUND.
    """
    _drafts.delete(draft_id)
