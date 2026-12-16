"""L8 Features page and settings: the contract.

What: the Features page (one switch per optional feature) and the general
archive settings that no other module owns: the archive's folder layout, the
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
- Settings owned by other modules stay with them: similar photos (L4), dive
  gap (C16), duplicate rules (C4), colour label names (C10), storage roots
  (L7), sidecar formats (L5), thumbnail cache (C7). The theme is kept by each
  screen, not here (D-22).

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import Feature, FeatureState
from core.shared.runtime import contract
from core.settings import _settings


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
