"""L1 Album export: the contract.

What: an album's export settings (target, names, shape), Refresh and
Rebuild of its exported copies with a preview first, Refresh all exports,
and the Google Photos sign-in.
Why: any album can feed a photo frame, a folder or a Google Photos album;
export is a group of settings on the album, not a kind of album (Spec 3,
Exporting albums, Export targets; Spec 7, Album tree editor: Export to a
photo frame).
Outcome: one set of functions for the album tree editor, Settings ›
Accounts and the Refresh all exports utility. Copies change only when the
operator presses Refresh or Rebuild.

Rules every function here follows:
- Exports are never automatic: never after an import and never on a
  schedule (start_refresh_all_exports cannot be scheduled, L2).
- Refresh copies in new members, replaces copies whose photo was revised
  since it was copied, and removes members that left only when sync
  deletions is on. Rebuild deletes every copy the album made and exports
  again from the current members.
- Both touch only files the album itself made, as recorded in its own
  FileLocations rows (AlbumPhotos rows are C9's and go when a member leaves);
  anything else in the folder is left alone.
- Targets: a folder (USB stick, SD card, share), a Meural card layout
  (folders meural1 to meural4), or a Google Photos album the app creates
  and keeps filled. The default shape is one flat folder, each photo once.
- A folder target arrives as text from the folder picker (D-30, choosing an
  export folder), is checked and stored as an export root, and never comes
  back out: shapes show the root's name only.
- Google Photos needs the google_photos_export feature (NOT_AVAILABLE when
  off) and a sign-in (PRECONDITION_FAILED when signed out or the sign-in
  has expired). Tokens are kept only in the system keyring, with no
  fallback (PRECONDITION_FAILED when no keyring is available).
- Copy names use the archive name or a template with the archive filename
  template's placeholders plus {order}; clashes get _1, _2. A template
  change takes effect at the next Rebuild.
- Export settings are album settings: the album tree editor holds a change
  as a draft and C9's Write calls update_album_export. Refresh and Rebuild
  act at once.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import AlbumId, JobId, Page, PhotoId
from core.albumexport import _google, _plan, _run, _settings
from core.shared import features, runtime
from core.shared.runtime import contract

TargetType = Literal["folder", "meural", "google_photos"]
CopyNameMode = Literal["archive", "template"]


class AlbumExport(TypedDict):
    album_id: AlbumId
    enabled: bool
    target_type: TargetType | None
    target_name: str | None        # the export root's name or the Google album title; never a path
    shape: Literal["one_folder", "tree"]
    copy_name_mode: CopyNameMode
    copy_name_template: str | None
    sync_deletions: bool
    new: int                       # members not yet copied, since the last Refresh
    changed: int                   # members revised since they were copied
    gone: int                      # copies whose photo left the album
    exported_count: int            # copies the album made
    last_refresh: str | None
    last_rebuild: str | None


class AlbumExportChange(TypedDict, total=False):
    """Any subset; keys left out are not changed."""
    enabled: bool
    target_type: TargetType
    folder: str                    # absolute path text from the folder picker (D-30); folder and meural targets
    google_album_title: str        # google_photos target
    shape: Literal["one_folder", "tree"]
    copy_name_mode: CopyNameMode
    copy_name_template: str
    sync_deletions: bool


class CopyName(TypedDict):
    photo_id: PhotoId
    copy_name: str


class CopyNamePreview(TypedDict):
    sample: list[CopyName]         # the first 20 members in album order
    clashes: int                   # names told apart with _1, _2


class ExportPlan(TypedDict):
    """What a Refresh or Rebuild would do, counted in files."""
    add: int
    replace: int
    remove: int                    # Refresh: only with sync deletions; Rebuild: every copy the album made


class GoogleAccount(TypedDict):
    signed_in: bool
    email: str | None
    expires: str | None
    needs_sign_in_again: bool      # the sign-in was revoked or has expired


class GoogleSignInLink(TypedDict):
    auth_url: str                  # Google's own sign-in page, opened in the browser
    state: str                     # handed back with the code by the redirect
    expires: str


@contract
def get_album_export(ctx: RequestContext, album_id: AlbumId) -> AlbumExport:
    """An album's export settings and how many members are new, changed or gone since the last Refresh.

    Why: the album shows "2 new, 1 changed since the last Refresh" so the
    operator knows when one is worth pressing.
    Errors: NOT_FOUND.
    """
    return _settings.shape(ctx, album_id)  # type: ignore[return-value]


@contract
def update_album_export(ctx: RequestContext, album_id: AlbumId, changes: AlbumExportChange) -> AlbumExport:
    """Change an album's export settings; keys left out stay as they are.

    Why: any album can be copied out; the target, names and shape are its settings.
    Outcome: the settings are saved (called by C9's Write for a draft). A
    folder is stored as an export root (an existing root for the same place
    is reused). Nothing is copied until Refresh or Rebuild.
    Errors: NOT_FOUND, INVALID_INPUT (unknown key, a folder that is not an
    absolute path, a folder or meural target with no folder, a template with
    an unknown placeholder), NOT_AVAILABLE (google_photos target while
    google_photos_export is off), EXTERNAL_FAILED (the folder cannot be
    reached).
    """
    return _settings.update(ctx, album_id, changes)  # type: ignore[return-value]


@contract
def preview_copy_names(ctx: RequestContext, album_id: AlbumId, mode: CopyNameMode,
                       template: str | None = None) -> CopyNamePreview:
    """Show the names copies would get with a naming mode and template, before saving it.

    Outcome: the first 20 names in album order and how many clashes were told apart.
    Errors: NOT_FOUND, INVALID_INPUT (template mode with no template, an
    unknown placeholder).
    """
    return _settings.preview_names(ctx, album_id, mode, template)  # type: ignore[return-value]


@contract
def preview_refresh_export(ctx: RequestContext, album_id: AlbumId) -> ExportPlan:
    """What Refresh would do: copies to add, replace and (with sync deletions) remove.

    Errors: NOT_FOUND, CONFLICT (export is off for the album).
    """
    return _settings.preview(ctx, album_id, rebuild=False)  # type: ignore[return-value]


@contract
def start_refresh_export(ctx: RequestContext, album_id: AlbumId) -> JobId:
    """Bring an album's copies up to date (Refresh).

    Outcome: a job ("export_album") that copies new members, replaces revised
    ones and removes members that left when sync deletions is on, touching
    only the album's own copies; its result is a BatchResult plus added,
    replaced, removed and recognised. A new member whose copy is already
    in the folder under its own name with the same size (version 1's
    copies after a migration) is recorded as the album's copy, not copied
    again, and counted in recognised (CC-005 item 5). Files that fail are
    listed in the job's failed.
    Errors: NOT_FOUND, CONFLICT (export off, or a Refresh or Rebuild of this
    album is already running), PRECONDITION_FAILED (Google target and not
    signed in; the export root has no location on this computer),
    NOT_AVAILABLE (Google target while google_photos_export is off).
    """
    return _start(ctx, album_id, rebuild=False)


@contract
def preview_rebuild_export(ctx: RequestContext, album_id: AlbumId) -> ExportPlan:
    """What Rebuild would do: every copy the album made removed, every current member copied again.

    Errors: NOT_FOUND, CONFLICT (export is off for the album).
    """
    return _settings.preview(ctx, album_id, rebuild=True)  # type: ignore[return-value]


@contract
def start_rebuild_export(ctx: RequestContext, album_id: AlbumId) -> JobId:
    """Delete every copy the album made and export again from its current members (Rebuild).

    Why: for when the folder was changed by hand or the copies are in doubt.
    Outcome: a job ("rebuild_album"); files the album did not make are left alone.
    Errors: as start_refresh_export.
    """
    return _start(ctx, album_id, rebuild=True)


@contract
def start_refresh_all_exports(ctx: RequestContext) -> JobId:
    """Refresh every album with export on (the Refresh all exports utility).

    Outcome: one job ("export_album") refreshing each exported album in turn;
    an album that cannot be refreshed (Google signed out, root missing) is
    listed in failed by album_id and the rest go on. Never scheduled.
    """
    return runtime.jobs().submit(ctx, _run.JOB_REFRESH, {"album_ids": _settings.tree_order(), "rebuild": False})


@contract
def list_exported_albums(ctx: RequestContext, cursor: str | None = None,
                         page_size: int | None = None) -> Page[AlbumExport]:
    """Every album with export on, in album tree order, with its new, changed and gone counts.

    Errors: INVALID_INPUT (bad cursor or page size).
    """
    return _settings.list_exported(ctx, cursor, page_size)  # type: ignore[return-value]


@contract
def get_google_account(ctx: RequestContext) -> GoogleAccount:
    """Whether the app is signed in to Google Photos, and as whom (Settings › Accounts).

    Errors: NOT_AVAILABLE (google_photos_export off).
    """
    _google_on()
    return _google.account()  # type: ignore[return-value]


@contract
def create_google_sign_in(ctx: RequestContext) -> GoogleSignInLink:
    """Begin signing in to Google Photos in Google's own window (OAuth).

    Why: the app never sees the password; Google sends the operator back to
    the engine's own address, and C17 passes the code to set_google_sign_in_code.
    Outcome: the address to open and the state that will come back with the code.
    The return address is the engine's own /oauth/google on the port it
    listens on (CC-005 item 7).
    Errors: NOT_AVAILABLE (google_photos_export off), PRECONDITION_FAILED (no
    system keyring to keep the tokens in, the app not registered with Google,
    or no web address serves the engine).
    """
    _google_on()
    return _google.begin_sign_in()  # type: ignore[return-value]


@contract
def set_google_sign_in_code(ctx: RequestContext, state: str, code: str) -> GoogleAccount:
    """Finish signing in with the code Google handed back.

    Outcome: the access and refresh tokens are kept in the system keyring; the account is signed in.
    Errors: NOT_AVAILABLE (google_photos_export off), INVALID_INPUT (unknown
    or expired state, empty code), EXTERNAL_FAILED (Google refused the code),
    PRECONDITION_FAILED (no system keyring).
    """
    _google_on()
    _google.finish_sign_in(state, code)
    return _google.account()  # type: ignore[return-value]


@contract
def delete_google_sign_in(ctx: RequestContext) -> GoogleAccount:
    """Sign out of Google Photos: the tokens are removed from the keyring.

    Outcome: signed out; albums with a Google target keep their settings and
    need a sign-in before the next Refresh. Signing out when signed out is
    not an error.
    Errors: NOT_AVAILABLE (google_photos_export off).
    """
    _google_on()
    _google.sign_out()
    return _google.account()  # type: ignore[return-value]


def _google_on() -> None:
    features.require_feature(runtime.db(), "google_photos_export")


def _start(ctx: RequestContext, album_id: AlbumId, rebuild: bool) -> JobId:
    s = _plan.settings(ctx, album_id)
    _run.check_ready(s)
    _run.check_not_running(album_id)
    return runtime.jobs().submit(ctx, _run.JOB_REBUILD if rebuild else _run.JOB_REFRESH,
                                 {"album_ids": [album_id], "rebuild": rebuild})
