"""L3 Map and locations: the contract.

What: the map (bubbles, the photos in an area, the year bar), placing photos
by hand (drag, saved place, area only), place suggestions and the location
review window, saved places, location tracks (GPX files and phone location
history), place-name lookup, and Map storage (downloaded map areas).
Why: the map is the way to browse by place, and photos without GPS are
placed by group from suggestions the operator approves (Spec 3, Map and
locations; Spec 7, Map and location review, Settings › Map storage).
Outcome: one set of functions for the map in Photo Review, the browser and
the phone; every position records how it was found, and nothing is placed
without the operator.

Rules every function here follows:
- Every function needs the map_places feature (NOT_AVAILABLE when off),
  including Map storage. The data stays when the feature is off.
  The one exception is the engine-only run_record_import_places, which an
  import calls whatever the switch: with the feature off it does nothing.
- A photo has at most one approved position (D-24); suggestions and rejected
  suggestions are kept beside it.
- Every position has a precision (exact from the camera, estimated from a
  neighbour or track, area for a town or region only, operator when set by
  hand) and a method (camera, neighbour, track, place_name, saved_place,
  area, operator).
- Positions set by hand never get a GPS date and time, are never used as
  anchors for suggestions, and record how they were set in the private XMP
  section when written (C6).
- Suggestions are never applied without the operator. A rejected suggestion
  is never offered again for that photo.
- Area-only positions have no coordinates and are written into files only as
  place names.
- Batch calls never stop on one bad item: each bad ID is returned in
  BatchResult.failed with its code. A photo that already has the position
  given is not counted.
- Filters are given as `query`, a filter in the same JSON form saved filters
  store (C8); None means the whole archive.
- The map settings (download detail for places in my photos, load detail
  online) and the time-neighbour window and distance live in core.settings
  (get_archive_settings / update_archive_settings).

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import BatchResult, JobId, Page, PhotoId, PhotoSummary, SessionId
from core.shared.runtime import contract

Precision = Literal["exact", "estimated", "area", "operator"]
Method = Literal["camera", "neighbour", "track", "place_name", "saved_place", "area", "operator"]
Reliability = Literal["high", "area_only", "none"]


class MapBounds(TypedDict):
    """An area of the map in degrees. west may be greater than east across the date line."""
    south: float
    west: float
    north: float
    east: float


class PrecisionCounts(TypedDict):
    exact: int
    estimated: int
    area: int
    operator: int


class MapBubble(TypedDict):
    """One numbered bubble: the photos of one grid cell at this zoom level."""
    latitude: float          # where the bubble is drawn (the middle of its photos)
    longitude: float
    count: int
    photo_id: PhotoId | None     # set when the bubble holds a single photo (drawn as a thumbnail)
    bounds: MapBounds            # the cell: pass to list_map_photos when the bubble is clicked
    precision: PrecisionCounts   # estimated and area positions look different on the map


class YearCount(TypedDict):
    year: int
    count: int


class MapSummary(TypedDict):
    """The year bar and the panel counts for an area."""
    years: list[YearCount]       # oldest first; one entry per year with photos in view
    photos_in_view: int
    no_position_count: int       # photos matching the filter that have no position anywhere


class NewPlace(TypedDict, total=False):
    """Where to put photos by hand. how says which of the other keys are used:
    drag: latitude and longitude; saved_place: saved_place_id; area: country,
    and region and city when known."""
    how: Literal["drag", "saved_place", "area"]
    latitude: float
    longitude: float
    saved_place_id: int
    country: str
    region: str | None
    city: str | None


class LocationGroup(TypedDict):
    """One group in the location review window (a day or a trip)."""
    group_id: str
    label: str                   # "14 June 2019, Siena"
    method: Method
    reliability: Reliability
    count: int                   # open suggestions in the group
    first_taken: str | None
    last_taken: str | None


class LocationSuggestion(TypedDict):
    suggestion_id: int
    photo: PhotoSummary
    latitude: float | None       # None for area-only suggestions
    longitude: float | None
    precision: Precision
    method: Method
    reliability: Reliability
    reason: str                  # "14 minutes after IMG_2041, 120 m away"
    based_on_photo_ids: list[PhotoId]
    country: str | None
    region: str | None
    city: str | None


class SuggestionApproval(TypedDict):
    """Accept one suggestion; give latitude and longitude when the pin was moved first."""
    suggestion_id: int
    latitude: NotRequired[float]
    longitude: NotRequired[float]


class TrackPoint(TypedDict):
    timestamp: str               # UTC
    latitude: float
    longitude: float
    accuracy_m: float | None
    track_name: str


class Track(TypedDict):
    name: str
    kind: Literal["gpx", "app"]  # a GPX file or phone location history
    points: int
    first: str | None            # UTC of the first and last point
    last: str | None


class SavedPlace(TypedDict):
    place_id: int
    name: str                    # "Nerja house"
    latitude: float
    longitude: float
    radius_m: float
    photo_count: int             # photos placed with this saved place


class SavedPlaceSpec(TypedDict, total=False):
    """A new saved place (name, latitude and longitude needed) or the keys to change."""
    name: str
    latitude: float
    longitude: float
    radius_m: float              # standard 100


class PlaceName(TypedDict):
    """One result of the offline place-name lookup."""
    name: str                    # "Siena"
    level: Literal["country", "region", "city"]
    country: str
    region: str | None
    city: str | None
    latitude: float
    longitude: float
    photo_count: int             # approved positions in this place


class MapArea(TypedDict):
    """One map area on disk (Settings › Map storage)."""
    area_id: str
    name: str                    # "Andalusia", or "World (built in)"
    status: Literal["built_in", "missing", "downloaded", "downloading", "failed"]
    # missing: the world map's file is not on this computer (CC-087)
    size_bytes: int
    automatic: bool              # downloaded because the operator's photos are there
    job_id: JobId | None         # the download job while downloading
    max_zoom: int                # how close the map can zoom with this file (15 street level, 10 or 11 a country)


class MapData(TypedDict):
    """Which of the files the map needs are on this computer (CC-087)."""
    world_map: bool              # the picture of land and sea, down to town level
    place_names: bool            # the list of towns and countries places are found and named with
    map_labels: bool             # the letters the names on the map are drawn with
    can_add_areas: bool          # the helper program that downloads street-level areas is there


class WorldMapMore(TypedDict):
    """The next zoom level the world map can add, for the whole world (CC-099), up to zoom 10."""
    zoom: int                    # the level added: one more than max_zoom
    size_bytes: int              # what it adds, shown before asking
    state: Literal["available", "downloading", "stopped"]
    downloaded_bytes: int
    job_id: JobId | None
    problem: str | None
    offline: bool


class WorldMapOffer(TypedDict):
    """The world map is downloaded the first time the map is opened, after asking (CC-098, CC-099)."""
    state: Literal["on_computer", "not_downloaded", "downloading", "stopped", "unavailable"]
    # stopped: a download stopped or failed; Try again goes on from where it stopped
    # unavailable: this copy of the app cannot download it (kept for older engines; not given now)
    size_bytes: int              # the first download (the whole world to zoom 8, about 0.57 GB), or the file's size
    downloaded_bytes: int        # how much is on this computer so far
    job_id: JobId | None         # the download job while downloading
    problem: str | None          # in plain words, when stopped by a problem
    offline: bool                # stopped because this computer is not connected to the internet
    max_zoom: int | None         # the closest zoom the map on this computer has; the map stops zooming there
    build: str | None            # the Protomaps build it was cut from
    more: WorldMapMore | None    # the next level to add ("For more detail: Download more map…"); None at zoom 10


def _on() -> None:
    from core.places._common import on
    on()


@contract
def list_map_bubbles(ctx: RequestContext, bounds: MapBounds, zoom: int, query: dict | None = None,
                     year: int | None = None, cursor: str | None = None,
                     page_size: int | None = None) -> Page[MapBubble]:
    """The numbered bubbles for the visible area at a zoom level.

    Why: the map stays fast at any library size: the engine groups the
    approved positions into grid cells for the zoom and sends only the bubbles.
    Outcome: bubbles that split as the map zooms in, down to single photos;
    year narrows them to one year of the year bar. Area-only positions are
    drawn at their place's middle.
    Errors: INVALID_INPUT (latitudes outside -90..90, south above north,
    zoom outside 0..22, bad cursor or page size), NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _map
    return _map.bubbles(ctx, bounds, zoom, query, year, cursor, page_size)


@contract
def list_map_photos(ctx: RequestContext, bounds: MapBounds, query: dict | None = None, year: int | None = None,
                    cursor: str | None = None, page_size: int | None = None) -> Page[PhotoSummary]:
    """The photos with an approved position inside an area: a clicked bubble's cell or the visible map.

    Outcome: photos oldest first, for the panel on the right or the grid.
    Errors: INVALID_INPUT (bad bounds), NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _map
    return _map.photos(ctx, bounds, query, year, cursor, page_size)


@contract
def get_map_summary(ctx: RequestContext, bounds: MapBounds, query: dict | None = None) -> MapSummary:
    """The year bar under the map and the panel's counts for an area.

    Why: the year bar shows where photos were taken over time, and the panel
    says how many photos have no position and points to Location review.
    Errors: INVALID_INPUT (bad bounds), NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _map
    return _map.summary(ctx, bounds, query)


@contract
def set_photo_place(ctx: RequestContext, photo_ids: list[PhotoId], place: NewPlace) -> BatchResult:
    """Place photos by hand: drop a group on one spot, choose a saved place, or set the area only.

    Why: placing photos one by one does not scale; the operator places a day,
    a folder or an album at once.
    Outcome: each photo's approved position is replaced, with method operator
    (drag), saved_place or area, precision operator or area, and no GPS time;
    the photos' open suggestions are dropped; the change is queued to be
    written into the file (C6) and filter albums are re-checked (C9).
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs, how missing or
    unknown, the keys for how missing, coordinates out of range, an area with
    no country), NOT_FOUND (unknown saved place), NOT_AVAILABLE (map_places
    off); per photo NOT_FOUND in failed.
    """
    _on()
    from core.places import _positions
    return _positions.set_place(ctx, photo_ids, place)


@contract
def start_location_suggestions(ctx: RequestContext, photo_ids: list[PhotoId] | None = None) -> JobId:
    """Work out suggested positions for photos with none: the whole archive when photo_ids is None.

    Why: the Location suggestions utility (Dates and places) proposes
    positions from time neighbours (camera GPS before and after, within the
    window and distance set in core.settings), location tracks, and place
    words (area only), for the operator to accept in batches.
    Outcome: a job (type place_photos) that adds suggestions, each with its
    reliability and reason; photos whose suggestion was rejected are not
    offered the same one again; hand-set positions are never anchors.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs), NOT_AVAILABLE
    (map_places off).
    """
    _on()
    from core.places import _suggest
    return _suggest.start(ctx, photo_ids)


@contract
def list_location_groups(ctx: RequestContext, method: Method | None = None, reliability: Reliability | None = None,
                         precision: Precision | None = None, date_from: str | None = None,
                         date_to: str | None = None, camera: str | None = None, cursor: str | None = None,
                         page_size: int | None = None) -> Page[LocationGroup]:
    """The suggestion groups for the location review window, most reliable first.

    Outcome: groups by day or trip with their method, reliability and count of
    open suggestions, narrowed by the window's filters (dates are ISO 8601,
    inclusive).
    Errors: INVALID_INPUT (a bad date, bad cursor or page size), NOT_AVAILABLE
    (map_places off).
    """
    _on()
    from core.places import _suggest
    _suggest.check_filters(method, reliability, precision)
    return _suggest.groups({"method": method, "reliability": reliability, "precision": precision,
                            "date_from": date_from, "date_to": date_to, "camera": camera}, cursor, page_size)


@contract
def list_location_suggestions(ctx: RequestContext, group_id: str, cursor: str | None = None,
                              page_size: int | None = None) -> Page[LocationSuggestion]:
    """The open suggestions of one group: the thumbnails at the bottom and the hollow pins.

    Errors: NOT_FOUND (unknown group), NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _suggest
    return _suggest.suggestions(group_id, cursor, page_size)


@contract
def approve_location_suggestions(ctx: RequestContext, items: list[SuggestionApproval]) -> BatchResult:
    """Accept suggestions (Accept group, Accept selected, key A), each where it is or where its pin was moved.

    Outcome: each becomes the photo's approved position with its precision and
    method; a moved pin becomes precision operator. Queued to be written into
    the file (C6). Each call is one Undo step.
    Errors: INVALID_INPUT (empty list, coordinates out of range),
    NOT_AVAILABLE (map_places off); per item NOT_FOUND (unknown suggestion) or
    CONFLICT (already accepted or rejected) in failed.
    """
    _on()
    from core.places import _positions
    return _positions.approve(ctx, items)


@contract
def reject_location_suggestions(ctx: RequestContext, suggestion_ids: list[int]) -> BatchResult:
    """Reject suggestions (key R): they are dropped and never offered again for those photos.

    Errors: INVALID_INPUT (empty list), NOT_AVAILABLE (map_places off); per
    item NOT_FOUND or CONFLICT (already accepted or rejected) in failed.
    """
    _on()
    from core.places import _positions
    return _positions.reject(ctx, suggestion_ids)


@contract
def set_places_not_needed(ctx: RequestContext, photo_ids: list[PhotoId], not_needed: bool = True) -> BatchResult:
    """"I don't need places for these" in location review (CC-096), and its Undo.

    Why: suggestions are only offers; a person may not care where some photos were taken.
    Outcome: not_needed true: the photos' open suggestions are put away (kept, with their
    values) and the job offers these photos no new suggestion. not_needed false: the put-away
    suggestions come back as open suggestions (a photo that got a place meanwhile keeps it and
    gets none back). Nothing is approved, nothing is written to any file. changed counts photos.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs), NOT_AVAILABLE (map_places off);
    per photo NOT_FOUND in failed.
    """
    _on()
    from core.places import _positions
    return _positions.set_not_needed(ctx, photo_ids, not_needed)


@contract
def list_track_points(ctx: RequestContext, date_from: str, date_to: str, cursor: str | None = None,
                      page_size: int | None = None) -> Page[TrackPoint]:
    """Location track points between two times, oldest first: the dashed line in location review.

    Errors: INVALID_INPUT (bad times, date_from after date_to), NOT_AVAILABLE
    (map_places off).
    """
    _on()
    from core.places import _tracks
    return _tracks.points(date_from, date_to, cursor, page_size)


@contract
def create_track(ctx: RequestContext, name: str, content: str, kind: Literal["gpx", "app"] = "gpx") -> Track:
    """Add a location track: a GPX file, or phone location history, given as its text content.

    Why: a track matched by time gives highly reliable suggestions. The
    screen reads the file the operator picked (or uploads it from a phone)
    and sends its content, so no path crosses the contract.
    Outcome: the track's points are stored (UTC) under the name; run
    start_location_suggestions to use them.
    Errors: INVALID_INPUT (empty name, content that is not a GPX document or
    location history, no points, more than 50 MB), CONFLICT (a track with
    that name exists), NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _tracks
    return _tracks.create(ctx, name, content, kind)


@contract
def list_tracks(ctx: RequestContext, cursor: str | None = None, page_size: int | None = None) -> Page[Track]:
    """Every location track added, newest first.

    Errors: NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _tracks
    return _tracks.tracks(cursor, page_size)


@contract
def list_saved_places(ctx: RequestContext, cursor: str | None = None,
                      page_size: int | None = None) -> Page[SavedPlace]:
    """The saved places (NH house, Nerja house, Campton rental), in name order.

    Errors: NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _saved
    return _saved.listed(cursor, page_size)


@contract
def create_saved_place(ctx: RequestContext, spec: SavedPlaceSpec) -> SavedPlace:
    """Save a place used often, so a whole selection can be placed there in one go.

    Errors: INVALID_INPUT (name, latitude or longitude missing, out of range,
    radius not above 0), CONFLICT (a saved place with that name exists),
    NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _saved
    return _saved.create(ctx, spec)


@contract
def update_saved_place(ctx: RequestContext, place_id: int, changes: SavedPlaceSpec) -> SavedPlace:
    """Rename, move or resize a saved place. Photos already placed there keep their position.

    Errors: NOT_FOUND, INVALID_INPUT, CONFLICT (name taken), NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _saved
    return _saved.update(ctx, place_id, changes)


@contract
def delete_saved_place(ctx: RequestContext, place_id: int) -> None:
    """Delete a saved place. Photos placed with it keep their position and method.

    Errors: NOT_FOUND, NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _saved
    _saved.delete(ctx, place_id)


@contract
def find_places(ctx: RequestContext, text: str, cursor: str | None = None,
                page_size: int | None = None) -> Page[PlaceName]:
    """Find place names as the operator types, from the offline lookup (GeoNames data).

    Why: the filter bar's place search, search chips and Set area only.
    Outcome: countries, regions and cities whose name starts with or contains
    the text, places with the operator's photos first.
    Errors: INVALID_INPUT (empty text), NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _search
    return _search.find(text, cursor, page_size)


@contract
def list_map_areas(ctx: RequestContext, cursor: str | None = None, page_size: int | None = None) -> Page[MapArea]:
    """Map storage: the built-in world map and every downloaded area, with status and size.

    Errors: NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _areas
    return _areas.listed(ctx, cursor, page_size)


@contract
def get_map_data(ctx: RequestContext) -> MapData:
    """Which of the map's files are on this computer, so the screens can say plainly what is missing.

    Why: the world map comes with the app, but a computer may not have it: the map must not
    show an empty sheet without a word, nor Map storage say it is up to date (CC-087).
    Errors: NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _areas
    return _areas.map_data()


@contract
def get_world_map_offer(ctx: RequestContext) -> WorldMapOffer:
    """Whether the world map is on this computer and, when not, its size to ask about (CC-098).

    Why: the world map is not bundled; the map screen asks first, showing the size (about 0.57 GB,
    the whole world to zoom 8), and at the closest zoom offers the next level (more), asking first.
    Errors: NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _world
    return _world.offer()  # type: ignore[return-value]


@contract
def start_world_map_download(ctx: RequestContext, more: bool = False) -> JobId:
    """Download the world map, after the person said yes (CC-098); more: add the next zoom level (CC-099).

    Outcome: a job (type world_map_download) with progress in bytes. The map is cut from the newest
    Protomaps daily build with range requests: the whole world to zoom 8 first; with more, the next
    level for the whole world (up to zoom 10), merged into the same file. A stopped one goes on from
    where it stopped; the directories, every tile's length and the finished file are checked before
    it is kept. Calling again while it downloads gives the same job. Cancel with jobs.cancel_job.
    Errors: CONFLICT (already on this computer; with more, no map yet or already at zoom 10),
    NOT_AVAILABLE (map_places off). The job fails with EXTERNAL_FAILED (details.offline when not
    connected); get_world_map_offer then says why.
    """
    _on()
    from core.places import _world
    return _world.start(ctx, more)


class MapCountry(TypedDict):
    """A country that can be downloaded in more detail (CC-099)."""
    code: str                    # Natural Earth ADM0_A3, e.g. "USA", "SWE", "ESP"
    name: str
    size_bytes: int | None       # about, to zoom 10; None when it could not be measured (offline)
    size_bytes_more: int | None  # about, to zoom 11 ("even more detail")
    chosen_zoom: int | None      # 10 or 11 when on this computer (or downloading)
    area_id: str | None          # its map area (Map storage) when chosen


class MapCountryChoices(TypedDict):
    items: list[MapCountry]
    world_on_computer: bool
    world_size_bytes: int        # added to the total when the world map is not here yet (zoom 0-8)
    offline: bool                # the sizes could not be measured now
    build: str | None            # the Protomaps build the sizes are for


class MapCountryPick(TypedDict):
    code: str
    max_zoom: int                # 10, or 11 for even more detail


@contract
def get_map_country_choices(ctx: RequestContext) -> MapCountryChoices:
    """The countries that can be downloaded in more detail, with their sizes (about) (CC-099).

    Why: at the first start the person picks the countries they want in more detail, so the map
    rarely has to ask later. Outcome: about 240 countries (Natural Earth), each with its size to
    zoom 10 and 11, measured from the newest Protomaps build's directory (a few range reads,
    kept for that build); offline gives the last sizes measured, or none.
    Errors: NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _countries
    return _countries.choices()  # type: ignore[return-value]


@contract
def start_map_countries_download(ctx: RequestContext, countries: list[MapCountryPick]) -> JobId:
    """Download the world map (when it is not here) and the chosen countries, as one job (CC-099).

    Outcome: a job (type world_map_download) that cuts the world to zoom 8, then each country
    from zoom 9 to its max_zoom (only the tiles touching its parts), each into a map area listed
    in Map storage (removable there). Resumable; a country already here at that zoom is skipped.
    An empty list downloads only the world map.
    Errors: INVALID_INPUT (unknown code, max_zoom not 10 or 11, nothing to do), CONFLICT (a map
    download is running, or all of them are here), NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _countries
    return _countries.start(ctx, countries)


@contract
def start_map_area_download(ctx: RequestContext, name: str, bounds: MapBounds) -> JobId:
    """Add an area: download street-level detail for a place to be visited or imported later.

    Outcome: a job (type map_download) with a progress bar; the area shows as
    downloading in list_map_areas, then downloaded with its size.
    Errors: INVALID_INPUT (empty name, bad bounds), CONFLICT (an area with
    that name exists), NOT_AVAILABLE (map_places off). The job fails with
    EXTERNAL_FAILED when the download cannot be completed.
    """
    _on()
    from core.places import _areas
    return _areas.start(ctx, name, bounds)


@contract
def delete_map_area(ctx: RequestContext, area_id: str) -> None:
    """Remove a downloaded area and free its disk space.

    Errors: NOT_FOUND, CONFLICT (the built-in world map is always kept, or the
    area is still downloading), NOT_AVAILABLE (map_places off).
    """
    _on()
    from core.places import _areas
    _areas.delete(ctx, area_id)


class MapFile(TypedDict):
    path: str                               # the file on this machine, inside the maps folder
    size: int                               # bytes


@contract
def get_map_file(ctx: RequestContext, relative: str) -> MapFile:
    """The map file at an address below /maps/ (CC-004): world.pmtiles, area/<area_id>.pmtiles,
    or fonts/<font>/<range>.pbf.

    Why: MapLibre reads the map straight from .pmtiles files with range requests, so the web layer
    serves the file itself rather than its bytes (served as GET/HEAD /maps/<relative>, not under /api).
    Outcome: the file's place and size; nothing outside this machine's maps folder is ever given.
    Errors: NOT_FOUND (no such map file, the area is not ready, or the map feature is off).
    """
    from core.contracts.errors import not_found
    from core.places import mapfiles
    path = mapfiles.served_file(relative)
    if path is None:
        raise not_found("map file", relative)
    return {"path": str(path), "size": path.stat().st_size}



@contract
def run_record_import_places(ctx: RequestContext, session_id: SessionId) -> BatchResult:
    """Record the places of an import's photos: camera GPS positions and the place names read at import (CC-004).

    Why: the archive writer's finish step (C5) hands each import over, so the
    map and the place filters know the new photos at once.
    Outcome: each photo of the session with camera GPS gets its exact position
    (method camera) and the place names looked up for it; a photo with only
    place words in its metadata becomes a place-name suggestion. changed
    counts the photos given a position or a suggestion; photos already placed
    are not counted. With map_places off nothing is done (changed 0).
    Engine-only. Errors: NOT_FOUND (no such import session); per photo
    failures in failed.
    """
    from core.places import _suggest
    return _suggest.record_import(ctx, session_id)
