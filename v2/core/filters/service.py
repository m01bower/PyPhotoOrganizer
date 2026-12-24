"""C8 Filter bar and saved filters: the contract.

What: the photo read API every grid uses (list, group, select a whole group,
one photo's details), the filter bar and filter window (filters, shortcuts,
defaults, the live count and sentence), saved filters (system filters locked),
the counts for the sidebar trees, the holiday calendar, plain-words search for
tablets and phones, and the viewer tabs kept between sessions.
Why: every screen that shows photos, on the desktop, in a browser, on a tablet
or on a phone, finds them the same way (Spec 3, Filter bar: find, rate and
tag; Browse trees; Holiday calendar; Spec 7, Photo Review, Saved filters,
Tablet and phone).
Outcome: one filter shape, stored as a tree in SavedQueries or with a smart
album (C9 keeps each smart album's own rules, CC-018), used by the grid, by
smart albums and by search; one engine that answers it.

Rules every function here follows:
- A filter is a tree (Filter below). A group's items are joined by the word
  before each item ("and" or "or"; the first item's join is ignored). Inside
  one group AND binds tighter than OR, as in arithmetic: "a and b or c" means
  "(a and b) or c". Groups (brackets) make anything else explicit, with no
  limit on depth. negate on a rule or a group is "is not" and is a plain
  logical NOT of what it covers. An empty group matches every photo.
- Within one rule, several values match ANY of them (tags Anna or Ben; 20-31
  Dec 2019 or 1-14 Aug 2021). Every range may leave either end open.
- Dates are the approved taken date in camera local time. A date without a
  time covers the whole day. A photo dated only to a month or a year matches a
  date window only when the window covers its whole month or year: a photo
  dated "June 2019" does not match "14 to 21 June 2019" (Spec 7, decision 8).
  An undated photo matches no date, duration, holiday or years rule (and so
  does match the same rule negated).
- Photos still in review (review status Pending, or waiting for approval) are
  left out unless the filter's include_in_review switch is on, as the Needs
  review system filters have it. Photos in the delete vault are never listed.
- A rule of a feature that is switched off (holidays; tags; rating and colour
  label need ratings_labels) is NOT_AVAILABLE.
- An in_album rule naming an album that no longer exists matches no photos.
- An owner rule matches the photos of any of its people (PhotoIds.owner_id);
  a person that does not exist matches nothing. A photo_ids rule matches
  exactly the given photos; IDs not found match nothing (CC-004).
- Saved filters are the app's own lists now (CC-020): the system filters
  (Needs review) and the suggestion filters of hand-picked albums. The
  operator's own saved searches are smart albums (C9). System saved filters
  are locked: edit, rename and delete are CONFLICT; Copy is allowed. A saved
  filter that an album uses as its suggestion filter cannot be deleted
  (CONFLICT, details list the albums). No album uses a saved filter as its
  rules, so update_saved_filter never starts an album job (job_id None).
- A holiday that a saved filter or a smart album's rules use cannot be deleted
  (CONFLICT; details["filters"] and details["albums"] list them, CC-020).
- Grouping: up to three levels (the grid uses two, filter albums three). A
  photo with several values (two tags, two albums) is in each group but counts
  once in the total. Photos with nothing to group by go last, in one group
  named for what is missing ("No tags", "No location", "Not rated").
- Sidebar counts are cached and refreshed after each import, file write or
  album change; they may lag a change by moments.
- Holiday calendar functions need the holidays feature (NOT_AVAILABLE when off).

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import (AlbumId, ColourLabel, FilterId, IssueKind, JobId, Page, PersonId, PhotoDetail,
                                   PhotoId, PhotoSummary, ReviewStatus, RootId, SessionId)
from core.shared.runtime import contract

# --- The filter shape (stored as SavedQueries.query_json) -----------------------------------

FILTER_VERSION = 1

JoinWord = Literal["and", "or"]

RuleKind = Literal[
    "date_window",       # ranges: list[DateRange]
    "duration",          # start + hours or days
    "holidays",          # holiday_ids, years (absent = all years)
    "years",             # years
    "gps_area",          # area
    "original_folder",   # words or folder; any copy's original folder matches
    "rating",            # number_ranges, 0..5 (0 = not rated)
    "colour_label",      # labels
    "favourite",         # no value: "is favourite"; negate for "is not"
    "red_x",             # no value
    "has_place",         # no value: has an approved place (a person's or the camera's own GPS); negate for
                         # "No place yet" (CC-096)
    "date_level",        # levels, 1..5
    "date_score",        # number_ranges, 0..100
    "review_status",     # statuses
    "issue",             # issues (PhotoIssues, D-05)
    "in_album",          # album_ids (empty list = in no album), include_sub_albums
    "tag",               # tag_paths, include_below
    "camera",            # cameras (PhotoFields.camera)
    "import_session",    # session_ids
    "text",              # text: words in title, caption or tags; everywhere (CC-090): also in the file name, camera,
                         # place, album or folder names ("Anywhere: sunset")
    "owner",             # person_ids: whose photos (CC-004, D-39); negate for "is not"
    "photo_ids",         # photo_ids: exactly these photos (CC-004; albums' check of filter albums)
    # CC-011: the filter window's Library line and its Date quality lines (Spec 3 review filters)
    "library",           # root_ids: imported from these sources (ImportStaging.source_root_id)
    "date_conflict",     # no value: the dates found disagree (level 4, Dates disagree, or a DateEvidence conflict)
    "date_flag",         # issues, of DATE_FLAGS only: midnight, lone date, batch-stamped time and the rest
    "folder_reliability",  # number_ranges, 0..100: the original folder's reliability in per cent (FolderReliability)
    "folder_photos",     # number_ranges, 0..: dated photos in the same original folder, the photo included
    "accepted_by",       # words: the date source or rule that accepted the date (camera, filename, folder...)
    "status_keyword",    # words: a tag such as "Wrong Dates" or "To Be Indexed" (name or path, any case)
    # CC-067: a folder of a folder-tree album, as the album shows it (after Move to folder)
    "album_folder",      # album_ids (exactly one folder-tree album), folder (below its top folder, '' the top
                         # itself, names joined with /, case ignored), include_below (default False)
]

DATE_FLAGS: tuple[IssueKind, ...] = ("midnight", "lone_date", "batch_stamped_time", "stale_sidecar",
                                     "sidecar_date_from_modified", "unset_clock", "impossible_date", "outlier")
"""The issues a date_flag rule may name (CC-011); the Issues line names the others."""

GroupLevel = Literal[
    "year", "month", "day", "holiday",                                     # When
    "country", "region", "city", "original_folder", "folder", "camera", "import_session",  # Where
    "album", "tag",                                                        # What
    "rating", "colour_label",                                              # Marks
    "date_level", "issue", "review_status", "duplicate_group", "camera_batch", "time_cluster"]  # Date quality
"""folder (CC-064): the original folders as a tree, a heading per folder named by its own folder name only and
nested level by level below the photos' common top folder ("2019 Tuscany", then "Day trips" inside it); each
heading holds the photos directly in its folder (a folder with none still heads its sub-folders, count 0). Its
key is the folder itself, so the same name may head groups at different places. It is the only level when used.
Inside a folder-tree album (CC-067: the filter holds an album_folder rule) the tree is the album's own: each photo
under its folder in that album (where Move to folder put it, else its original folder), the top folder's photos
first under the album's name; the key is "/" and the path below the top folder ("/1957/(07) July", "/" the top)."""

SortField = Literal["date_taken", "date_added", "file_name", "rating", "colour_label", "date_score",
                    "file_size", "original_folder"]


class SortKey(TypedDict):
    field: SortField
    descending: bool


class DateRange(TypedDict):
    """ISO date or date-time, both ends included; None leaves that end open."""
    start: str | None
    end: str | None


class NumberRange(TypedDict):
    min: int | None
    max: int | None


class GpsArea(TypedDict):
    """A point and radius, a box, or a place name from the offline place-name lookup.
    Missing coordinates and 0,0 never match a radius or box."""
    shape: Literal["radius", "box", "place"]
    latitude: NotRequired[float]
    longitude: NotRequired[float]
    radius_m: NotRequired[float]
    south: NotRequired[float]
    west: NotRequired[float]
    north: NotRequired[float]
    east: NotRequired[float]
    place_level: NotRequired[Literal["country", "region", "city"]]
    place_name: NotRequired[str]
    include_estimated: NotRequired[bool]   # estimated and area-only positions too (default True)


class FilterRule(TypedDict):
    """One filter line. Only the fields its kind uses are given."""
    type: Literal["rule"]
    kind: RuleKind
    negate: NotRequired[bool]
    ranges: NotRequired[list[DateRange]]
    start: NotRequired[str]
    hours: NotRequired[float]
    days: NotRequired[float]
    holiday_ids: NotRequired[list[int]]
    years: NotRequired[list[int]]
    area: NotRequired[GpsArea]
    words: NotRequired[list[str]]
    folder: NotRequired[str]               # an original folder as the Original folders tree shows it (D-04)
    number_ranges: NotRequired[list[NumberRange]]
    labels: NotRequired[list[ColourLabel | Literal["none"]]]
    levels: NotRequired[list[int]]
    statuses: NotRequired[list[ReviewStatus]]
    issues: NotRequired[list[IssueKind]]
    album_ids: NotRequired[list[AlbumId]]
    include_sub_albums: NotRequired[bool]
    tag_paths: NotRequired[list[str]]
    include_below: NotRequired[bool]       # tag rule: tags below the path match too (default True)
    cameras: NotRequired[list[str]]
    session_ids: NotRequired[list[SessionId]]
    text: NotRequired[str]
    everywhere: NotRequired[bool]          # text rule: what the search box looks in (CC-090, default False)
    person_ids: NotRequired[list[PersonId]]
    photo_ids: NotRequired[list[PhotoId]]
    root_ids: NotRequired[list[RootId]]    # library rule (CC-011)


class FilterItem(TypedDict):
    join: JoinWord                         # the word before this item; ignored on the first
    node: "FilterGroup | FilterRule"


class FilterGroup(TypedDict):
    type: Literal["group"]
    negate: bool
    items: list[FilterItem]


class Filter(TypedDict):
    version: int                           # FILTER_VERSION
    root: FilterGroup
    include_in_review: bool                # the filter bar switch: include photos still in Needs review


# --- Results ---------------------------------------------------------------------------------

class PhotoGroup(TypedDict):
    """One group heading. keys holds one key per level down to this group."""
    keys: list[str]                        # e.g. ["2019", "2019-06"]; "none" for the missing-value group
    label: str                             # "June 2019", "Christmas 2019", "No tags", "July 1988, day not known"
    level: int                             # 1, 2 or 3
    count: int
    place: NotRequired[str | None]         # day groups: the city most of its photos were taken in (CC-009)


class PhotoGroups(TypedDict):
    """Group headings in display order (each heading followed by its own sub-headings)."""
    groups: Page[PhotoGroup]
    photo_count: int                       # each photo once, however many groups it is in


class LeftOutForReview(TypedDict):
    """The photos a filter finds but leaves out while its include_in_review switch is off (CC-010, CC-091)."""
    in_review: int                         # in the archive, in Needs review
    waiting: int                           # not in the archive yet: waiting for approval


class FilterPreview(TypedDict):
    count: int
    description: str                       # "Taken in June 2019, not tagged Family, and (4 stars or more, or Favourite)"


TreeName = Literal["library", "needs_review", "archive_folders", "places", "original_folders",
                   "ratings_colours", "import_sessions"]


class TreeNode(TypedDict):
    """One sidebar node. node_ref is opaque; get_node_filter turns it into a filter."""
    node_ref: str
    label: str
    count: int
    has_children: bool


class SearchChip(TypedDict):
    """A piece of plain-words search that was understood ("Place: Italy")."""
    label: str
    rule: FilterRule


class FoundPhotos(TypedDict):
    chips: list[SearchChip]
    filter: Filter                         # the chips joined with "and"; open it in the filter window or save it
    photos: Page[PhotoSummary]


class SearchSuggestion(TypedDict):
    kind: Literal["place", "year", "month", "tag", "album", "camera", "original_folder", "saved_filter", "text"]
    label: str
    count: int
    rule: FilterRule | None                # None for a saved filter
    filter_id: FilterId | None


class SavedFilterInfo(TypedDict):
    filter_id: FilterId
    name: str
    description: str | None
    is_system: bool
    used_in_count: int


class SavedFilter(SavedFilterInfo):
    filter: Filter
    group_by: list[GroupLevel]
    sort: list[SortKey]


class SavedFilterSaved(TypedDict):
    saved_filter: SavedFilter
    job_id: JobId | None                   # the job updating the albums that use it, when the filter changed


class AlbumEffect(TypedDict):
    """What a change does to one album: "4 join (4 to 8)"."""
    album_id: AlbumId
    path: list[str]                        # album names from the top
    join: int
    leave: int
    before: int
    after: int


class FilterUsage(TypedDict):
    album_id: AlbumId
    path: list[str]
    role: Literal["suggestion"]            # CC-020: albums own their rules; only suggestions use saved filters


class FilterBarShortcuts(TypedDict):
    """Shortcut IDs in bar order: "section:<when|where|what|marks|date_quality|whose>", "rule:<RuleKind>"
    or "filter:<filter_id>" for a saved filter. "section:whose" is Whose photos (the owner rule, CC-005 item 9)."""
    shortcuts: list[str]
    is_default: bool


DEFAULT_SHORTCUTS = ["rule:date_window", "section:marks", "rule:favourite", "rule:original_folder", "rule:issue"]
"""The default five: Date, Marks, Favourite, Original folder, Issues."""


class FilterDefaults(TypedDict):
    default_radius_m: int
    default_holiday_ids: list[int]
    default_group_by: list[GroupLevel]
    immediate_write_limit: int             # 200: changes on up to this many photos are written to files at once


class FilterDefaultsChange(TypedDict, total=False):
    default_radius_m: int
    default_holiday_ids: list[int]
    default_group_by: list[GroupLevel]
    immediate_write_limit: int


class LibraryHoliday(TypedDict):
    """A holiday in the holidays library's catalogue."""
    library_key: str
    name: str
    country: str | None
    category: Literal["public", "religious", "optional"] | None
    religion: str | None
    in_calendar: bool


class HolidayCalendar(TypedDict):
    """One calendar of the holidays library's catalogue (CC-017): everywhere, a religion, a country or a market."""
    calendar: str                          # "World", "Jewish", "US", "XNYS"; a library holiday's country or religion
    name: str                              # "Everywhere", "Jewish", "United States", "New York Stock Exchange"
    kind: Literal["world", "religion", "country", "market"]
    holidays: int                          # how many holidays it offers
    in_calendar: int                       # how many of them are in the operator's calendar


class SameDayHoliday(TypedDict):
    """A holiday add_calendar_holidays left out: it falls on the same days as one already in the calendar (CC-017)."""
    library_key: str
    name: str                              # "Christmas Day"
    same_as: str                           # the calendar's holiday on those days: "Christmas"


class CalendarHolidaysAdded(TypedDict):
    """What add_calendar_holidays did (CC-017)."""
    added: list[Holiday]
    already: int                           # holidays of that calendar that were in the calendar already
    same_days: list[SameDayHoliday]        # left out: the calendar has a holiday on the very same days


class Holiday(TypedDict):
    holiday_id: int
    name: str
    source: Literal["library", "custom", "personal"]
    library_key: str | None
    country: str | None
    category: Literal["public", "religious", "optional"] | None
    religion: str | None
    month: int | None                      # custom and personal: the fixed day
    day: int | None
    since_year: int | None                 # personal: first year (a birth year); None = every year
    days_before: int
    days_after: int
    start_time: str | None                 # "HH:MM"; None = from the start of the first day
    name_template: str                     # "{name} {year}"
    default_keywords: list[str]
    enabled: bool


class NewHoliday(TypedDict):
    name: str
    source: Literal["custom", "personal"]
    month: int
    day: int
    since_year: NotRequired[int | None]
    days_before: NotRequired[int]
    days_after: NotRequired[int]
    start_time: NotRequired[str | None]
    name_template: NotRequired[str]
    default_keywords: NotRequired[list[str]]


class HolidayChange(TypedDict, total=False):
    name: str                              # custom and personal only
    month: int                             # custom and personal only
    day: int                               # custom and personal only
    since_year: int | None
    days_before: int
    days_after: int
    start_time: str | None
    name_template: str
    default_keywords: list[str]
    enabled: bool


class HolidayDate(TypedDict):
    holiday_id: int
    year: int
    label: str                             # the name template filled in: "Christmas 2019"
    start: str                             # ISO date-time, camera local time
    end: str


class ViewerTab(TypedDict):
    tab_id: int
    title: str
    node_ref: str | None
    filter: Filter | None
    group_by: list[GroupLevel]
    sort: list[SortKey]
    selection: list[PhotoId]
    scroll_anchor: PhotoId | None          # the photo at the top of the view
    pinned: bool
    position: int


class NewViewerTab(TypedDict):
    title: str
    node_ref: NotRequired[str | None]
    filter: NotRequired[Filter | None]
    group_by: NotRequired[list[GroupLevel]]
    sort: NotRequired[list[SortKey]]
    pinned: NotRequired[bool]


class ViewerTabChange(TypedDict, total=False):
    title: str
    node_ref: str | None
    filter: Filter | None
    group_by: list[GroupLevel]
    sort: list[SortKey]
    selection: list[PhotoId]
    scroll_anchor: PhotoId | None
    pinned: bool
    position: int


# --- Photos ----------------------------------------------------------------------------------

@contract
def list_photos(ctx: RequestContext, filter: Filter | None = None, group_by: list[GroupLevel] | None = None,
                group_keys: list[str] | None = None, sort: list[SortKey] | None = None,
                cursor: str | None = None, page_size: int | None = None) -> Page[PhotoSummary]:
    """The photos a filter finds, for every grid. filter None means every archived photo.

    Why: the grid, the large photo view, albums (C9) and search all list photos
    the same way.
    Outcome: one page of photos in sort order (default: date taken, oldest
    first, undated last; ties by photo ID). With group_by and group_keys, only
    the photos of that group (keys may stop at any level: ["2019"] is the whole
    year); a grid fetches each group's photos as it is opened.
    Errors: INVALID_INPUT (a bad filter tree, with details naming the node;
    group_keys without group_by; more than 3 group levels or sort keys; bad
    cursor or page size), NOT_AVAILABLE (a rule of a switched-off feature).
    """
    from core.filters import _photos
    return _photos.list_photos(ctx, filter, group_by, group_keys, sort, cursor, page_size)


@contract
def list_photo_groups(ctx: RequestContext, filter: Filter | None, group_by: list[GroupLevel],
                      newest_first: bool = False, cursor: str | None = None,
                      page_size: int | None = None) -> PhotoGroups:
    """The group headings for a grouped grid, with their counts.

    Why: Group by and Then by in the View menu, and the generated sub-albums of a
    grouped filter album (C9).
    Outcome: headings in display order (oldest or newest first for dates, by
    name otherwise, the missing-value group last), and the photo count with each
    photo counted once.
    With group_by ["folder"] (CC-064) the headings are the folder tree: level is
    the depth, and every heading holds photos.
    Errors: INVALID_INPUT (empty group_by, more than 3 levels, a level used
    twice, folder with another level, a bad filter), NOT_AVAILABLE (holiday or tag grouping, or a rule, of
    a switched-off feature).
    """
    from core.filters import _photos
    return _photos.list_photo_groups(ctx, filter, group_by, newest_first, cursor, page_size)


@contract
def list_group_photo_ids(ctx: RequestContext, filter: Filter | None, group_by: list[GroupLevel],
                         groups: list[list[str]], cursor: str | None = None,
                         page_size: int | None = None) -> Page[PhotoId]:
    """Every photo ID in the chosen groups, each once.

    Why: ticking a group heading selects the whole group; "Create albums for
    selected groups" needs the photos behind each heading.
    Outcome: the IDs, in the same order list_photos gives.
    Errors: INVALID_INPUT (no groups, a key list longer than group_by, a bad
    filter), NOT_AVAILABLE as list_photos.
    """
    from core.filters import _photos
    return _photos.list_group_photo_ids(filter, group_by, groups, cursor, page_size)


@contract
def get_photo(ctx: RequestContext, photo_id: PhotoId) -> PhotoDetail:
    """Everything the details panel and evidence panel show for one photo.

    Outcome: the summary plus dates found, Date Score, tags, albums, place,
    original folder and Also found in, import session, camera, title and
    caption, edits, copies and issues. Photos waiting for approval are found too.
    Errors: NOT_FOUND (unknown, or in the delete vault).
    """
    from core.filters import _photos
    return _photos.get_photo(ctx, photo_id)


@contract
def find_next_issue(ctx: RequestContext, after_photo_id: PhotoId | None = None) -> PhotoSummary | None:
    """The next photo with an issue, for the Next issue button (CC-004).

    Why: the operator works through the issue badges one photo at a time
    without building a filter.
    Outcome: the first photo, in photo ID order, after after_photo_id (None:
    from the start) that has at least one issue (PhotoIssues), archived or
    waiting for approval, never one in the delete vault. None when there is
    no further one; call again with None to start over.
    Errors: none (an unknown after_photo_id is only a starting point).
    """
    from core.filters import _photos
    return _photos.find_next_issue(ctx, after_photo_id)


@contract
def list_edited_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> list[PhotoId]:
    """Which of these photos have edits (CC-053), for the Edited badge on screens whose photos come from
    another module (albums, similar, places, review, Trash).

    Why: only filters' PhotoSummary carries is_edited (CC-040); every grid and strip must show the same badge.
    Outcome: the IDs given that have edits as PhotoSummary.is_edited means it (an active edit instruction, or
    a turn or flip of its own), in the order given, each once; archived, waiting or in the delete vault.
    Unknown IDs are left out.
    Errors: INVALID_INPUT (not a list of photo IDs, or more than 500).
    """
    from core.filters import _photos
    return _photos.list_edited(ctx, photo_ids)


@contract
def preview_filter(ctx: RequestContext, filter: Filter) -> FilterPreview:
    """The live photo count and plain-English sentence for the filter being built.

    Why: the filter window's count updates as choices change, and "Your filter"
    reads back as a sentence.
    Errors: INVALID_INPUT (bad filter tree, details name the node),
    NOT_AVAILABLE (a rule of a switched-off feature).
    """
    from core.filters import _photos
    return _photos.preview_filter(filter)


@contract
def get_review_counts(ctx: RequestContext, filter: Filter | None = None) -> LeftOutForReview:
    """How many photos the filter leaves out because they are in Needs review or wait for approval (CC-091).

    Why: the rule stays (CC-010), but a search that finds 17 of the 40 photos of an album must say where the other
    23 are. The same filter with include_in_review on finds them too.
    Outcome: both 0 when the switch is on already: then nothing is left out.
    Errors: as preview_filter.
    """
    from core.filters import _photos
    return _photos.review_counts(filter)


@contract
def find_photos(ctx: RequestContext, text: str, cursor: str | None = None,
                page_size: int | None = None) -> FoundPhotos:
    """Tablet and phone search: read plain words into filter chips and find the photos.

    Why: on a tablet search is the main way in (Spec 7, Tablet: "Search reads
    what you type").
    Outcome: words are matched to years, months ("July 2022"), places, albums,
    tags, cameras (a part of the name is enough: "canon") and original folders,
    each becoming a chip ("Place: Italy", "Taken in 2019"); the other words
    become one chip ("Anywhere: sunset"), each word looked for in the title,
    caption, tags, file name (as it is now and as it came in), camera, place, album and folder names (CC-090).
    The chips are joined with "and"; the filter is returned so a chip can be
    removed, the filter window opened, or Save as filter used.
    Errors: INVALID_INPUT (empty text).
    """
    from core.filters import _search
    return _search.find_photos(ctx, text, cursor, page_size)


@contract
def find_search_suggestions(ctx: RequestContext, text: str, cursor: str | None = None,
                            page_size: int | None = None) -> Page[SearchSuggestion]:
    """Suggestions as the operator types: places, years, tags, albums, cameras, original folders
    and saved filters, each with its photo count. The first is what find_photos opens for
    the same words when they mean one thing, so its count is the count Enter gives (CC-090).

    Why: phone and tablet search offer matches before the search is run.
    Errors: INVALID_INPUT (empty text).
    """
    from core.filters import _search
    return _search.find_search_suggestions(ctx, text, cursor, page_size)


# --- Sidebar trees ---------------------------------------------------------------------------

@contract
def list_tree_nodes(ctx: RequestContext, tree: TreeName, parent_ref: str | None = None,
                    cursor: str | None = None, page_size: int | None = None) -> Page[TreeNode]:
    """One level of a sidebar tree with each node's photo count: the top level when parent_ref is None.

    Why: every sidebar section shows counts, and opening a node shows its photos
    with the filter bar (Spec 3, Browse trees). Albums are C9's list_albums,
    tags C10's list_tags, saved filters list_saved_filters.
    Outcome: library (All photos, Undated, Recent imports), needs_review (the
    Needs review system filters), archive_folders (year > month > day), places
    (country > region > city), original_folders (each copy's folder hierarchy;
    a photo with copies in two folders is in both), ratings_colours (ratings,
    colour labels, favourite, red X), import_sessions (newest first).
    With ratings_labels off, ratings_colours shows only favourite and red X.
    Errors: INVALID_INPUT (unknown tree, a parent_ref from another tree),
    NOT_FOUND (unknown parent_ref).
    """
    from core.filters import _trees
    return _trees.list_tree_nodes(ctx, tree, parent_ref, cursor, page_size)


@contract
def get_node_filter(ctx: RequestContext, node_ref: str) -> Filter:
    """The filter a sidebar node stands for, to combine with the filter bar or open in a tab.

    Errors: INVALID_INPUT (not a node reference), NOT_FOUND (a saved filter or
    session that no longer exists).
    """
    from core.filters import _trees
    return _trees.get_node_filter(ctx, node_ref)


# --- Saved filters ---------------------------------------------------------------------------

@contract
def list_saved_filters(ctx: RequestContext, cursor: str | None = None,
                       page_size: int | None = None) -> Page[SavedFilterInfo]:
    """The Saved filters window and sidebar list: system filters first, then the operator's own, by name.

    Errors: INVALID_INPUT (bad cursor or page size).
    """
    from core.filters import _saved
    return _saved.list_saved_filters(ctx, cursor, page_size)


@contract
def get_saved_filter(ctx: RequestContext, filter_id: FilterId) -> SavedFilter:
    """One saved filter with its tree, grouping and sort.

    Errors: NOT_FOUND.
    """
    from core.filters import _saved
    return _saved.get_saved_filter(ctx, filter_id)


@contract
def create_saved_filter(ctx: RequestContext, name: str, filter: Filter, description: str | None = None,
                        group_by: list[GroupLevel] | None = None,
                        sort: list[SortKey] | None = None) -> SavedFilter:
    """Save a filter under a name (Save, Save as filter, New).

    Outcome: a new, unlocked saved filter, usable in Photo Review and by any
    number of albums.
    Errors: INVALID_INPUT (empty name, a name over 100 characters, a bad filter,
    more than 2 group levels), CONFLICT (another saved filter has the name).
    """
    from core.filters import _saved
    return _saved.create_saved_filter(ctx, name, filter, description, group_by, sort)


@contract
def create_saved_filter_copy(ctx: RequestContext, filter_id: FilterId, name: str) -> SavedFilter:
    """Copy any saved filter, system filters included, under a new name.

    Why: system filters are locked; a copy can be changed, for example into an
    "Import problems" album grouped by issue.
    Outcome: an unlocked copy of the tree, grouping and sort.
    Errors: NOT_FOUND, INVALID_INPUT (empty name), CONFLICT (name in use).
    """
    from core.filters import _saved
    return _saved.create_saved_filter_copy(ctx, filter_id, name)


@contract
def preview_update_saved_filter(ctx: RequestContext, filter_id: FilterId,
                                filter: Filter) -> Page[AlbumEffect]:
    """What changing a saved filter would do to albums, before saving.

    Outcome: no album takes its photos from a saved filter (CC-020), so the
    list is empty; the filter is still checked. Nothing changes.
    Errors: NOT_FOUND, INVALID_INPUT (bad filter), CONFLICT (a system filter).
    """
    from core.filters import _saved
    return _saved.preview_update_saved_filter(ctx, filter_id, filter)


@contract
def update_saved_filter(ctx: RequestContext, filter_id: FilterId, name: str | None = None,
                        filter: Filter | None = None, description: str | None = None,
                        group_by: list[GroupLevel] | None = None,
                        sort: list[SortKey] | None = None) -> SavedFilterSaved:
    """Edit or rename a saved filter. A None argument is left as it is.

    Outcome: the filter is saved; job_id is always None, as no album takes its
    photos from a saved filter (CC-020). Nothing changed: no audit entry.
    Errors: NOT_FOUND, INVALID_INPUT (empty name, bad filter), CONFLICT (a system
    filter; the name is taken).
    """
    from core.filters import _saved
    return _saved.update_saved_filter(ctx, filter_id, name, filter, description, group_by, sort)


@contract
def delete_saved_filter(ctx: RequestContext, filter_id: FilterId) -> None:
    """Delete one of the operator's saved filters.

    Outcome: the filter is gone; no file changes, because a filter no album uses
    never wrote tags.
    A filter bar shortcut to it is dropped.
    Errors: NOT_FOUND, CONFLICT (a system filter; or used by albums as their
    suggestion filter: details["albums"] lists their IDs, to change them first).
    """
    from core.filters import _saved
    _saved.delete_saved_filter(ctx, filter_id)


@contract
def list_filter_usage(ctx: RequestContext, filter_id: FilterId, cursor: str | None = None,
                      page_size: int | None = None) -> Page[FilterUsage]:
    """Used in: every album that takes suggestions from the saved filter (CC-020: none takes its photos from one).

    Errors: NOT_FOUND.
    """
    from core.filters import _saved
    return _saved.list_filter_usage(ctx, filter_id, cursor, page_size)


# --- Filter bar settings ---------------------------------------------------------------------

@contract
def get_filter_bar_shortcuts(ctx: RequestContext) -> FilterBarShortcuts:
    """The shortcuts on the filter bar, in order (the default five until changed)."""
    from core.filters import _saved
    return _saved.get_filter_bar_shortcuts(ctx)


@contract
def set_filter_bar_shortcuts(ctx: RequestContext, shortcuts: list[str] | None) -> FilterBarShortcuts:
    """Choose and order the filter bar shortcuts; None is Back to the default five.

    Why: pins in the filter window, the + checklist and dragging all set this.
    Pinning changes only what is on the bar, never which photos are shown.
    Errors: INVALID_INPUT (an unknown section or rule kind, a shortcut twice),
    NOT_FOUND (a saved filter that does not exist).
    """
    from core.filters import _saved
    return _saved.set_filter_bar_shortcuts(ctx, shortcuts)


@contract
def get_filter_defaults(ctx: RequestContext) -> FilterDefaults:
    """The filter defaults: radius, holidays, grouping, and the immediate write limit (200)."""
    from core.filters import _saved
    return _saved.get_filter_defaults(ctx)


@contract
def set_filter_defaults(ctx: RequestContext, changes: FilterDefaultsChange) -> FilterDefaults:
    """Change some of the filter defaults; keys not given are kept.

    Errors: INVALID_INPUT (radius outside 1 m to 100 km, write limit outside 0 to
    10,000, more than 2 group levels, unknown key), NOT_FOUND (a holiday).
    """
    from core.filters import _saved
    return _saved.set_filter_defaults(ctx, changes)


# --- Holiday calendar ------------------------------------------------------------------------

@contract
def find_library_holidays(ctx: RequestContext, text: str, cursor: str | None = None,
                          page_size: int | None = None) -> Page[LibraryHoliday]:
    """Search the holidays library by name, country or religion ("Hanukkah", "Sweden", "Islamic").

    The catalogue is the open-source holidays library (about 250 countries, stock markets, and the Christian,
    Catholic, Orthodox, Jewish, Islamic, Hindu, Sikh, Jain, Buddhist and Chinese lunar calendars) plus a few
    well-known days it lacks. Keys are "<calendar>:<name>" ("US:Thanksgiving Day", "Jewish:Hanukkah"); the first
    catalogue's keys ("thanksgiving_us") still work everywhere a key is taken (CC-017).

    Errors: INVALID_INPUT (empty text), NOT_AVAILABLE (holidays off).
    """
    from core.filters import _holidays
    return _holidays.find_library_holidays(ctx, text, cursor, page_size)


@contract
def list_holidays(ctx: RequestContext, cursor: str | None = None,
                  page_size: int | None = None) -> Page[Holiday]:
    """The operator's calendar: every holiday added from the library and every custom and personal date, by name.

    Errors: NOT_AVAILABLE (holidays off).
    """
    from core.filters import _holidays
    return _holidays.list_holidays(ctx, cursor, page_size)


@contract
def add_holiday_from_library(ctx: RequestContext, library_key: str) -> Holiday:
    """Add a library holiday to the calendar, with its default window (Christmas 24 to 26 December,
    New Year 31 December 18:00 to 1 January, Easter Good Friday to Easter Monday, and so on).

    Outcome: the holiday and its dates for every year in the archive.
    Errors: NOT_FOUND (unknown key), CONFLICT (already in the calendar; or a library holiday of the calendar falls
    on the same day in every year from 2020 to 2030, as the United States' Christmas Day and Christianity's
    Christmas do: details same_as names it, CC-017), NOT_AVAILABLE (holidays off).
    """
    from core.filters import _holidays
    return _holidays.add_holiday_from_library(ctx, library_key)


@contract
def create_holiday(ctx: RequestContext, holiday: NewHoliday) -> Holiday:
    """Add a custom or personal date (a birthday, an anniversary) to the calendar.

    Outcome: the holiday and its dates for every year in the archive (from
    since_year when given).
    Errors: INVALID_INPUT (empty name, no such day, negative window, start_time
    not HH:MM, a template without {name} or {year}), NOT_AVAILABLE (holidays off).
    """
    from core.filters import _holidays
    return _holidays.create_holiday(ctx, holiday)


@contract
def update_holiday(ctx: RequestContext, holiday_id: int, changes: HolidayChange) -> Holiday:
    """Change a holiday's window, name template, keywords or enabled switch (and, for custom and
    personal dates, the name and day).

    Outcome: its dates are worked out again; filters using it see the new window.
    Errors: NOT_FOUND, INVALID_INPUT (as create_holiday; name or day of a library
    holiday), NOT_AVAILABLE (holidays off).
    """
    from core.filters import _holidays
    return _holidays.update_holiday(ctx, holiday_id, changes)


@contract
def delete_holiday(ctx: RequestContext, holiday_id: int) -> None:
    """Take a holiday out of the calendar (a library holiday can be added back).

    Errors: NOT_FOUND, CONFLICT (a saved filter or a smart album's rules use
    it: details["filters"] lists the saved filters' IDs and details["albums"]
    the smart albums' names, CC-020),
    NOT_AVAILABLE (holidays off).
    """
    from core.filters import _holidays, _saved
    _holidays.delete_holiday(ctx, holiday_id, _saved.drop_default_holiday(ctx))


@contract
def list_holiday_dates(ctx: RequestContext, year: int, cursor: str | None = None,
                       page_size: int | None = None) -> Page[HolidayDate]:
    """Every enabled holiday's window in one year, in date order.

    Errors: INVALID_INPUT (year outside 1800 to 2200), NOT_AVAILABLE (holidays off).
    """
    from core.filters import _holidays
    return _holidays.list_holiday_dates(ctx, year, cursor, page_size)


@contract
def check_holiday_dates(ctx: RequestContext) -> int:
    """Make sure every holiday has its dates for every year in the archive; returns how many were added.

    Why: an import can bring the first photos of a new year (called by C5 after
    filing). Nothing to add is not an error.
    Errors: NOT_AVAILABLE (holidays off).
    """
    from core.filters import _holidays
    return _holidays.check_holiday_dates(ctx)


@contract
def list_holiday_calendars(ctx: RequestContext, cursor: str | None = None,
                           page_size: int | None = None) -> Page[HolidayCalendar]:
    """The catalogue's calendars, for "Add all holidays of ..." (CC-017): Everywhere, then the religions, then the
    countries and the stock markets by name; each with how many holidays it offers and how many are in the calendar.

    Errors: NOT_AVAILABLE (holidays off).
    """
    from core.filters import _holidays
    return _holidays.list_holiday_calendars(ctx, cursor, page_size)


@contract
def add_calendar_holidays(ctx: RequestContext, calendar: str, include_optional: bool = False) -> CalendarHolidaysAdded:
    """Add every holiday of one calendar (a country, a religion, a market, Everywhere) that is not in the operator's
    calendar yet, each with its default window (CC-017). include_optional adds the calendar's optional days too
    (Groundhog Day, Halloween); without it only its public and religious holidays are added. A holiday on the same
    day as a library holiday already in the calendar, in every year from 2020 to 2030 (the United States' Christmas
    Day when Christianity's Christmas is there), is left out and listed in same_days.

    Outcome: the holidays added, with their dates for every year in the archive, in one change.
    Errors: NOT_FOUND (unknown calendar), INVALID_INPUT (include_optional not true or false),
    NOT_AVAILABLE (holidays off).
    """
    from core.filters import _holidays
    return _holidays.add_calendar_holidays(ctx, calendar, include_optional)


# --- Viewer tabs -----------------------------------------------------------------------------

@contract
def list_viewer_tabs(ctx: RequestContext, cursor: str | None = None,
                     page_size: int | None = None) -> Page[ViewerTab]:
    """The open tabs, pinned first, then in tab order, as left at the end of the last session."""
    from core.filters import _tabs
    return _tabs.list_viewer_tabs(ctx, cursor, page_size)


@contract
def create_viewer_tab(ctx: RequestContext, tab: NewViewerTab, position: int | None = None) -> ViewerTab:
    """Open a tab (a node in a new tab, beside the current one). position None puts it last.

    Errors: INVALID_INPUT (empty title, bad filter, more than 2 group levels).
    """
    from core.filters import _tabs
    return _tabs.create_viewer_tab(ctx, tab, position)


@contract
def update_viewer_tab(ctx: RequestContext, tab_id: int, changes: ViewerTabChange) -> ViewerTab:
    """Keep a tab's filter, grouping, sort, selection, scroll position, pin or place.

    Outcome: the tab as saved; the other tabs move to make room for a new position.
    Errors: NOT_FOUND, INVALID_INPUT (empty title, bad filter, a selection over
    10,000 photos, unknown key).
    """
    from core.filters import _tabs
    return _tabs.update_viewer_tab(ctx, tab_id, changes)


@contract
def delete_viewer_tab(ctx: RequestContext, tab_id: int) -> None:
    """Close a tab.

    Errors: NOT_FOUND.
    """
    from core.filters import _tabs
    _tabs.delete_viewer_tab(ctx, tab_id)
