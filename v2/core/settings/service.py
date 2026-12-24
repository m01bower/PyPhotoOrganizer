"""L8 Features page and settings: the contract.

What: the Features page (one switch per optional feature), the people whose
photos the archive keeps (CC-004, D-39), and the general archive settings
that no other module owns: the archive's folder layout, the
two map storage settings, the time-neighbour window and distance, Rotate the
pixels, and the two "Behaving like today's app" album settings.
Why: an everyday user keeps the screens simple by switching off what they do
not use (Spec 3, Features page; Spec 7, Settings), and every setting is saved
as it is changed, with no OK button.
Outcome: one place to read and change these settings; every module asks
core.shared.features whether its feature is on, and refuses calls with
NOT_AVAILABLE when it is off.

Rules every function here follows:
- Turning a feature off hides it everywhere and stops its background work;
  nothing is deleted, and turning it on brings it all back.
- Core parts have no switch: import, duplicate detection, date review and
  approval, the archive, albums, the delete vault, the sidecar conflict check
  and the metadata merge. Naming one is INVALID_INPUT, like an unknown name.
- Review before archive is also kept as auto_approve_level: 0 when on, 5
  when off (D-16).
- Setting a value a setting already has is not a change: nothing is recorded.
- People (CC-004): person 1 is the operator and always exists. A name is
  unique, ignoring case. No logins in version 2. Someone else can be removed
  (CC-097): no photo is deleted; what they owned goes to another person or
  back to the operator, and restore_person puts it all back. Adding,
  renaming and removing go through the audit route (target "person").
- Settings owned by other modules stay with them: similar photos (L4), dive
  gap (C16), duplicate rules (C4), colour label names (C10), storage roots
  (L7), sidecar formats (L5), thumbnail cache (C7). The theme and the other
  choices of a computer's screens are never in the library (D-22): they are in
  that computer's settings folder (CC-087, get_screen_choices).

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import Feature, FeatureState, Person, PersonId
from core.shared import runtime
from core.shared.runtime import contract
from core.settings import _keys, _people, _screens, _settings


class FeatureInfo(FeatureState):
    """One switch on the Features page."""
    name: str                # as the page shows it: "Map and places"
    note: str | None         # e.g. "Downloads a 100 MB depth model the first time"


class ArchiveSettings(TypedDict):
    organization_template: str       # archive folders, e.g. "{YYYY}/{MM}/{DD}"
    map_download_detail: bool        # download street-level detail for places in my photos
    map_online_detail: bool          # load detail online for other places
    neighbour_window_minutes: int    # time neighbours: 60 to 1440, standard 120
    neighbour_distance_m: int        # time neighbours: 20 to 1000, standard 100
    rotate_pixels: bool              # turn the picture itself, losslessly, instead of the flag
    new_album_export_default: bool   # new albums get export settings (today's behaviour)
    album_copies_mode: Literal["live", "snapshot"]   # snapshot = today's behaviour


class ArchiveSettingsChange(TypedDict, total=False):
    """Any subset of ArchiveSettings; keys left out are not changed."""
    organization_template: str
    map_download_detail: bool
    map_online_detail: bool
    neighbour_window_minutes: int
    neighbour_distance_m: int
    rotate_pixels: bool
    new_album_export_default: bool
    album_copies_mode: Literal["live", "snapshot"]


@contract
def get_features(ctx: RequestContext) -> list[FeatureInfo]:
    """Every optional feature with its switch, in the Features page's order.

    Why: the screens hide everything that belongs to a feature that is off.
    Outcome: one entry per optional feature (always ten; not paged).
    """
    return _settings.get_features()


@contract
def set_feature(ctx: RequestContext, feature: Feature, on: bool) -> list[FeatureInfo]:
    """Switch one optional feature on or off.

    Why: the operator keeps the screens simple by turning off what they do not use.
    Outcome: the feature is on or off at once in every window; its data is kept.
    Switching review_before_archive also sets auto_approve_level (0 on, 5 off).
    Returns every feature, as get_features does.
    Errors: INVALID_INPUT (an unknown feature, a core part that has no switch,
    or on that is not a bool).
    """
    return _settings.set_feature(ctx, feature, on)


@contract
def get_archive_settings(ctx: RequestContext) -> ArchiveSettings:
    """The general archive settings no other module owns.

    Outcome: the current values (Settings › General, Archive and disks, Map
    storage, and the time-neighbour rule for place suggestions).
    """
    return _settings.get_archive_settings()


@contract
def update_archive_settings(ctx: RequestContext, changes: ArchiveSettingsChange) -> ArchiveSettings:
    """Change some of the general archive settings; keys left out stay as they are.

    Why: Settings saves each change as it is made.
    Outcome: the new values take effect at once (a new organization_template
    applies to photos filed from now on; Move into standard layout moves the
    others). Returns every setting.
    Errors: INVALID_INPUT (an unknown key, a wrong type, neighbour window
    outside 60..1440 minutes, distance outside 20..1000 metres, an
    organization template with no year, an unknown placeholder or an absolute
    or '..' part, album_copies_mode other than live or snapshot).
    """
    return _settings.update_archive_settings(ctx, changes)


# --- Keys (CC-013) -----------------------------------------------------------------------------

@contract
def get_key_bindings(ctx: RequestContext) -> dict[str, str]:
    """The keys the operator changed in Settings › Keys: screen action name to key (CC-013).

    Outcome: only the changed actions; every other action keeps its standard key.
    """
    return _keys.get_key_bindings()


@contract
def set_key_bindings(ctx: RequestContext, bindings: dict[str, str]) -> dict[str, str]:
    """Replace the changed keys; an empty map puts every key back to its standard (CC-013).

    Outcome: the new map, recorded through the audit route; the same map again records nothing.
    Errors: INVALID_INPUT (not a dictionary, more than 200 actions, an empty or too long action
    name or key, or one key given to two actions, ignoring case).
    """
    return _keys.set_key_bindings(ctx, bindings)


# --- What this computer's screens keep (CC-087) ---------------------------------------------------

@contract
def get_screen_choices(ctx: RequestContext) -> dict[str, str]:
    """The choices this computer's screens keep (theme, text size, tool bar, sidebar, folds...).

    Why: the browser's own storage belongs to the engine's address, which changes at every start.
    Outcome: the screens' own names ("pyphoto.theme") and values, as text; empty when none were kept.
    Errors: NOT_AVAILABLE (server mode: each device keeps its own).
    """
    return _screens.get(ctx)


@contract
def update_screen_choices(ctx: RequestContext, changes: dict[str, str | None]) -> dict[str, str]:
    """Keep some of this computer's screen choices; None forgets one, names left out stay as they are.

    Outcome: every kept choice, in a file in this computer's settings folder: not in the library, not in
    the change history (D-22).
    Errors: INVALID_INPUT (a name that does not start with "pyphoto.", a value that is not text or is too
    long, too many choices), NOT_AVAILABLE (server mode: each device keeps its own).
    """
    return _screens.update(ctx, changes)


# --- People (CC-004, D-39) --------------------------------------------------------------------

@contract
def list_people(ctx: RequestContext) -> list[Person]:
    """Everyone whose photos the archive keeps: the operator first, then the others by name.

    Why: Settings › People, the owner choice on each import source, and the
    filter window's "whose photos" rule list the same people.
    Outcome: every person (a short list; not paged).
    """
    rows = runtime.db().query("SELECT person_id, name, is_operator, created_timestamp FROM People "
                              "ORDER BY is_operator DESC, name COLLATE NOCASE, person_id")
    return [{"person_id": r[0], "name": r[1], "is_operator": bool(r[2]), "created": r[3]} for r in rows]


@contract
def add_person(ctx: RequestContext, name: str) -> Person:
    """Add someone whose photos the archive keeps, such as a partner whose phone is imported.

    Why: an import source records whose photos it holds, so they are owned by
    that person from the start and a filter album can gather them (D-39).
    Outcome: the new person, recorded through the audit route.
    Errors: INVALID_INPUT (an empty name, or more than 100 characters),
    CONFLICT (someone already has that name, ignoring case).
    """
    return _people.add_person(ctx, name)


@contract
def update_person(ctx: RequestContext, person_id: PersonId, name: str) -> Person:
    """Rename a person (the operator too).

    Outcome: the person with the new name; the same name again records nothing.
    Errors: NOT_FOUND, INVALID_INPUT and CONFLICT as add_person.
    """
    return _people.update_person(ctx, person_id, name)


class PersonUse(TypedDict):
    """What a person owns, shown before they are removed (CC-097)."""
    person_id: PersonId
    photos: int                    # photos they own, also those waiting for approval
    sources: int                   # import sources they own
    shared_albums: int             # albums shared with them


class PersonRemoval(TypedDict):
    """What remove_person did (CC-097)."""
    person: Person                 # who was removed, as they were
    photos_to: PersonId            # who has their photos, sources and saved views now
    photos_moved: int
    sources_moved: int
    change_id: int                 # the ChangeLog row restore_person reads


@contract
def get_person_use(ctx: RequestContext, person_id: PersonId) -> PersonUse:
    """How many photos and import sources a person owns, and how many albums are shared with them.

    Why: before removing someone the screen says what happens to their photos (CC-097).
    Errors: NOT_FOUND.
    """
    return _people.get_person_use(ctx, person_id)  # type: ignore[return-value]


@contract
def remove_person(ctx: RequestContext, person_id: PersonId, photos_to: PersonId | None = None) -> PersonRemoval:
    """Remove someone the archive no longer needs, such as a misspelled extra or a person added by mistake.

    Why: a name nobody uses any more clutters every owner list (CC-097).
    Outcome: the person is gone. No photo is deleted: their photos, import
    sources, saved filters and viewer tabs now belong to photos_to, or to the
    operator when photos_to is null ("no owner": a photo always has an owner,
    and the operator is the library owner); they leave every album's "who can
    see it" list. One ChangeLog row (field "removed") keeps it all; each photo's
    owner change is recorded too.
    Errors: NOT_FOUND (the person or photos_to), CONFLICT (the operator, the
    library owner, cannot be removed), INVALID_INPUT (photos_to is the person).
    """
    return _people.remove_person(ctx, person_id, photos_to)  # type: ignore[return-value]


@contract
def restore_person(ctx: RequestContext, person_id: PersonId) -> Person:
    """Put back someone removed (Undo of remove_person, CC-097).

    Outcome: the person with their old ID and name; the photos, sources,
    saved views and album shares they had come back to them, unless one was
    given to someone else since.
    Errors: NOT_FOUND (never removed), CONFLICT (not removed now, or their
    name has been given to someone since: rename that person first).
    """
    return _people.restore_person(ctx, person_id)
