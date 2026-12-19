"""Screenshots of the real app in each design board's state, beside the board, for comparing.

Usage (from v2/):
    python -m tests.visual.shoot [--board NAME ...] [--theme dark|light] [--out DIR]
    python -m tests.visual.shoot --scene fresh-albums [--theme dark|light] [--out DIR]

What: builds a fresh database and archive from the sample library with made-up photos
(tests/visual/library.py), builds the screens when screens/dist is older than screens/src,
then runs Electron (desktop/node_modules) with driver.js: the real engine on that database,
an offscreen 1600 x 1000 window, one small script per board (boards.js) driving the real UI,
and capturePage() to DIR/<Board>.png (DIR/<Board>-light.png in the light theme). Writes
DIR/index.html: each board's title (Spec 7's Board list), its design JPG and the screenshot
side by side, with what could not be reached.
Boards: every board of the Board list but Tablet and Phone (not built). Without --theme, all
of them dark plus the "Light mode" boards light; --theme picks one theme for all given boards.
--board takes a board name (PhotoReview, PhotoReviewLight...).
--scene takes a scene (SCENES): shots that are not boards, on another library, each beside the
board it is compared with; shot dark and light unless --theme is given, each theme on a fresh
copy of its library. Libraries (tests/visual/fresh.py, and "boards": the boards' own library.py): "fresh" is an empty database and one
real import of made-up photos (no albums, saved filters or marks of the operator's own), "empty"
the very first start (a new database, no archive disk). albums: the Albums tab on the boards'
library, frame by frame of the approved album mockup (designs AlbumsCoverWall... in docs/v2/screens).
fresh-albums: no albums yet, then the first smart and hand-picked albums. fresh-start: the first start, area by area. fresh-all: every
other area after the first import, then marking, and importing a second time. trash: Trash's two ways in (D-46).
fresh-delete, vault-by-hand, vault-unplugged:
Delete always has a delete vault (CC-026); a scene's "prepare" (a function of tests/visual/scene_vault.py, or
"module:function" of another tests/visual module) makes its state on its copy. crop-for-me: Crop for me (CC-028). turn-heic: Turn left on a generated HEIC.
backup, backup-problem, backup-refused: Settings › Backup (CC-030), made with the real engine by
tests/visual/scene_backup.py. compare-again: a stack of six decided, then its three kept compared again (CC-046).
empty-smart-album: a smart album with no rules holds every photo, and its export warns (D-47, CC-042).
fixes: the Edited badge in albums, Similar photos, compare and Trash; the sidebar's Trash counts and the selection
bar after a delete; compare's filled-in list once (CC-053).
DIR defaults to $CLAUDE_SCRATCH/pyphoto-boards when set, else /tmp/pyphoto-boards. Nothing is
written into the repository. Not collected by pytest (no test_ files).
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

V2 = Path(__file__).resolve().parents[2]
REPO = V2.parent
SPEC7 = REPO / "docs" / "v2" / "Spec 7 - Screen design.md"
DESIGNS = REPO / "docs" / "v2" / "screens"
NOT_BUILT = ("Tablet", "Phone")


SCENES: dict[str, dict] = {
    "fresh-albums": {
        "library": "fresh",
        "title": "Albums from a fresh library: imported photos, no albums yet (D-44, the approved album mockup)",
        "shots": [  # (script in boards/albums.js, design compared, what the shot shows)
            ("FreshAlbumsEmpty", "AlbumsEmpty", "Albums opened with no albums yet (frame 9)"),
            ("FreshAlbumsNewSmart", "AlbumsNewSmartEmpty", "New smart album: no rules yet, the Name empty (frame 5)"),
            ("FreshAlbumsSmartMade", "AlbumsPicasa", "A smart album made from Favourite: Yes, named and created"),
            ("FreshAlbumsHandPicked", "AlbumsHandPicked", "New album: a hand-picked album, named and created, nothing in it yet"),
            ("FreshSaveSmartAlbum", "SaveSmartAlbum", "Photos: Favourite on the bar, then Save as smart album (frame 8)"),
        ],
    },
    "empty-smart-album": {
        "library": "fresh",
        "title": "A smart album with no rules holds every photo (D-47), and its export says so first (CC-042)",
        "shots": [  # (script in boards/norules.js, design compared, what the shot shows); in this order
            ("NoRulesNewSmart", "AlbumsNewSmartEmpty", "New smart album, no rules yet: every photo, as All photos shows"),
            ("NoRulesAlbum", "AlbumsPicasa", "Named and created with no rules: every photo, the quiet line above them"),
            ("NoRulesExportSetUp", "AlbumExport", "Its export set up to a folder: the warning by the settings"),
            ("NoRulesExportRefresh", "AlbumExport", "Refresh: the preview says it holds every photo; Refresh still goes ahead"),
        ],
    },
    "albums": {
        "library": "boards",
        "title": "The Albums tab on the boards' library, frame by frame of the approved album mockup (D-44)",
        "shots": [  # (script in boards/albums.js, design compared, what the shot shows)
            ("AlbumsCoverWall", "AlbumsCoverWall", "The cover wall: albums grouped by what they are in (frame 2)"),
            ("AlbumsPicasa", "AlbumsPicasa", "A smart album: its rules on the filter bar, its settings on the right (frame 3)"),
            ("AlbumsEditRules", "AlbumsEditRules", "Changing its rules: how many will match, Save rules or Cancel (frame 4)"),
            ("AlbumsNewSmartEmpty", "AlbumsNewSmartEmpty", "New smart album, nothing picked yet (frame 5)"),
            ("AlbumsNewSmart", "AlbumsNewSmart", "New smart album with a rule and a name, before Create (frame 6)"),
            ("AlbumsHandPicked", "AlbumsHandPicked", "A hand-picked album (frame 7)"),
            ("SaveSmartAlbum", "SaveSmartAlbum", "Photos: Save as smart album under the filter bar (frame 8)"),
        ],
    },
    "setup": {
        "library": "empty",
        "title": "The first-start Setup screen (CC-059): a base folder and the four folders under it",
        "prepare": "scene_setup.prepare",
        "pick_folder": "Family",
        "db_source": "default",           # the database may move: its pointer file goes in the scene's own folder
        "shots": [  # (script in boards/setup.js, board compared, what the shot shows)
            ("Setup", "SettingsAppearance", "Setup before anything else: the suggested base folder and the four folders"),
            ("SetupChange", "SettingsAppearance", "Change names or places: each folder renamed or put elsewhere"),
            ("SetupAsk", "SettingsAppearance", "A base folder whose PhotoVault already holds files: asked first"),
            ("SetupProblem", "SettingsAppearance", "A folder that cannot be written to: said why, nothing made"),
            ("SetupDone", "SettingsAppearance", "Set up and start: the folders are made, the app opens again to move the database"),
        ],
    },
    "fresh-start": {
        "library": "empty",
        "title": "The very first start: a new database, no archive disk chosen, no photos",
        "shots": [  # (script in boards/freshall.js, board compared, what the shot shows)
            ("FreshStart", "PhotoReview", "The first start: Photo Review with no archive and no photos"),
            ("FreshStartImport", "ImportStart", "Import… with no archive disk chosen yet"),
            ("FreshStartDisks", "SettingsAppearance", "Settings, Archive and disks: no archive disk yet"),
            ("FreshStartHolidays", "SettingsFeatures", "Settings, Holidays: the starter calendar, no photos (no board)"),
            ("FreshStartReview", "ReviewFolders", "Needs review with no photos"),
            ("FreshStartMap", "MapItaly", "The map with no photos"),
            ("FreshStartUtilities", "UtilRename", "Utilities with no archive"),
        ],
    },
    "map-browse": {
        "library": "boards",
        "title": "The map with more room for its photos: the divider and the three size buttons, on the boards' library",
        "shots": [  # (script in boards/tools.js, board compared, what the shot shows)
            ("MapBrowseDefault", "MapItaly", "The map as it first opens: a large map, the photos panel as the boards show it"),
            ("MapBrowsePicked", "MapTuscany", "A bubble clicked, its photos two to a row beside the large map"),
            ("MapBrowsePhotos", "MapTuscany", "Mostly photos, small map: the bubble's photos in many columns, two selected"),
            ("MapBrowseBack", "MapTuscany", "Space opened the large view on the two selected; Esc came back to the map as it was"),
        ],
    },
    "export-refresh": {
        "library": "boards",
        "title": "Export to a photo frame: the Refresh preview with the folder kept like the album, and with copies only",
        "shots": [  # (script in boards/export.js, board compared, what the shot shows)
            ("ExportRefreshMirror", "AlbumExport",
             "Keep the folder exactly like the album: new, missing, and every file the album didn't make, listed first"),
            ("ExportRefreshCopiesOnly", "AlbumExport", "Copies only: files already in the folder are left as they are"),
        ],
    },
    "export-picture": {
        "library": "boards",
        "prepare": "state_export.one_video",
        "title": "Export: the pictures as you see them (with your edits) or the original files (CC-029); five photos "
                 "selected, two with a Quick Fix, one marked a video (made up)",
        "shots": [  # (script in boards/export.js, board compared, what the shot shows)
            ("ExportPictureEdited", "AlbumExport",
             "The default, photos as you see them: the video goes as it is (no board for this dialog)"),
            ("ExportPictureOriginal", "AlbumExport",
             "The original files chosen: the preview in short, one line per outcome with its count (CC-048)"),
            ("ExportPictureOriginalEach", "AlbumExport",
             "Show each photo: each by thumbnail and file name, with only what the summary does not say (CC-048)"),
        ],
    },
    "export-plain": {
        "library": "boards",
        "title": "Export is a plain copy unless the check-out is chosen (operator, 2026-12-17); three photos selected, "
                 "right-click › Export… (made up)",
        "shots": [  # (script in boards/export.js, board compared, what the shot shows)
            ("ExportPlainDefault", "AlbumExport", "Opened by right-click: a plain copy, the check-out tucked under More (no board)"),
            ("ExportPlainCheckOutChosen", "AlbumExport", "More opened and the check-out ticked: the button says Check out"),
            ("ExportPlainDone", "AlbumExport", "After a plain export: the notice with Show folder; nothing else opens"),
            ("ExportPlainBringBack", "AlbumExport", "After a check-out, Bring back changes opened from the notice's button"),
        ],
    },
    "edit-turn": {
        "library": "boards",
        "title": "The Edit view: Turn, a crop that turns with the photo, and the Straighten slider dragged",
        "shots": [  # (script in boards/editfix.js, board compared, what the shot shows)
            ("EditTurnBefore", "EditView", "The Edit view on the first photo, before Turn"),
            ("EditTurnAfter", "EditView", "Turn pressed once: the photo shows turned right at once"),
            ("EditCropBeforeTurn", "EditCrop", "A 4 : 3 crop on the top left of the photo, saved, the crop box open again"),
            ("EditCropAfterTurn", "EditCrop", "The same crop after Turn: it stays on the same part of the photo, now 3 : 4"),
            ("EditStraightenDrag", "EditView", "The Straighten slider in the middle of a drag: the photo turns on screen"),
            ("EditStraightenEnd", "EditView", "The Straighten slider let go: the engine's straightened photo"),
        ],
    },
    "red-x": {
        "library": "boards",
        "title": "The red X (D): one drawing on the grid and the large view, growing with the photo; a burst of D shows one message",
        "shots": [  # (script in boards/marks.js, board compared, what the shot shows)
            ("RedXGrid", "DeleteMarked", "Two photos marked with D in the grid"),
            ("RedXLarge", "LargePhoto", "A photo marked with D, opened in the large view: the same X, thicker with the photo"),
            ("RedXKeyBurst", "PhotoReview", "D pressed five times on one photo: one message that follows the last press"),
        ],
    },
    "turn-heic": {
        "library": "boards",
        "prepare": "scene_turn:heic",
        "title": "Turn left on a generated iPhone-style HEIC (never written into the file): the edit view and the grid, before and after",
        "shots": [  # (script in boards/turnheic.js, board compared, what the shot shows); in this order
            ("TurnHeicGridBefore", "PhotoReview", "The HEIC selected in the grid, as imported (an iPhone photo standing up)"),
            ("TurnHeicEditBefore", "EditView", "The HEIC in the edit view before the turn"),
            ("TurnHeicEditAfter", "EditView", "After Turn left, the edit view closed and opened again: turned left, the file left as it was"),
            ("TurnHeicGridAfter", "PhotoReview", "The grid after the turn: its thumbnail turned left too"),
        ],
    },
    "crop-for-me": {
        "library": "boards",
        "prepare": "scene_crop:paint",
        "title": "Crop for me (CC-028, CC-044, CC-049): prints found on a brown desk, dark wood and a scanner lid, and an ordinary photo with one clear subject",
        "shots": [  # (script in boards/cropforme.js, board compared, what the shot shows)
            ("CropForMeDeskLooking", "EditView", "A print on a brown wooden desk, Crop for me just pressed: Looking for the print… on the button and the picture"),
            ("CropForMeDesk", "EditCrop", "The print found on the desk: its outline with corner dots, the crop box inside it"),
            ("CropForMeDeskDone", "EditView", "The print's suggestion accepted: squared, then cropped to the print"),
            ("CropForMeAngled", "EditCrop", "A print on the desk seen at an angle (keystoned): its own four corners drawn, to drag one by one"),
            ("CropForMeAngledDone", "EditView", "The keystoned print squared: a perspective crop, listed as Squared (CC-049)"),
            ("CropForMeDark", "EditCrop", "A borderless, very dark print turned on dark wood: found, its four corners drawn (CC-049)"),
            ("CropForMeDarkDrag", "EditCrop", "One of the dark print's corners dragged on its own: it follows the pointer freely, the loupe on the pointer"),
            ("CropForMeDarkDone", "EditView", "The dark print squared: flat and square, listed as Squared in What you changed"),
            ("CropForMeStraightened", "EditCrop", "The crooked scanned print straightened and saved, then Crop for me: still shown straightened, its corners on that picture"),
            ("CropForMeOrdinary", "EditCrop", "An ordinary photo: No print with clear edges was found, the framing suggestions instead"),
            ("CropLoupe", "EditCrop", "A corner of the box dragged on the print on the desk: the loupe sits on the pointer, its cross on the corner, magnified"),
            ("CropLoupeEdge", "EditCrop", "A corner dragged into the stage's corner: the loupe shifts just enough to stay whole"),
            ("CropZoomPan", "EditCrop", "Crop for me on the print, zoomed to 300%, Space + drag then the middle button: the box's corner in view, the box unchanged"),
            ("CropPanAtFit", "EditCrop", "Space + drag at Fit: Zoom in first (Ctrl+scroll) to move around"),
            ("EditStateUnedited", "EditView", "A photo with no changes: Not edited beside its name, Show: No changes yet"),
            ("EditStateEdited", "EditView", "The same photo after Quick Fix: Edited beside its name, Show: With changes"),
            ("CropForMeNothing", "EditCrop", "A plain wall: nothing found, said plainly; the crop tool stays open on the whole photo to crop by hand"),
            ("CropForMeScan", "EditCrop", "A print on a scanner lid, Crop for me pressed: the print found, outlined"),
            ("CropForMeScanDone", "EditView", "The scanned print's suggestion accepted: straightened, then cropped to the print"),
            ("CropForMeSubject", "EditCrop", "A photo with one clear subject, Crop for me: the framing suggestions to step through"),
            ("CropForMeSubjectNext", "EditCrop", "The next suggestion chosen"),
            ("CropForMeSubjectDone", "EditView", "The suggestion accepted"),
            ("CropForMeCorners", "EditView", "Cropped square, then straightened by hand: the corners crop offered live"),
            ("CropForMeCornersDone", "EditView", "The corners crop shown and accepted: the crop now after the straighten, as it was shown"),
            ("StraightenAgain", "EditView", "The crooked print turned, Straighten for me, Crop for me in 4 : 3 accepted, then Straighten for me again: still drawn"),
        ],
    },
    "fixes": {
        "library": "boards",
        "prepare": "scene_fixes:edited",
        "title": "The Edited badge in every grid, the sidebar's Trash counts and the selection after a delete, and "
                 "compare's filled-in list once (CC-053)",
        "shots": [  # (script in boards/fixes.js, board compared, what the shot shows); in this order
            ("FixEditedHandPicked", "AlbumsHandPicked", "A hand-picked album: edited photos carry the pencil badge"),
            ("FixEditedSmart", "AlbumsPicasa", "A smart album: the same badge"),
            ("FixEditedSimilar", "PhotoReviewSimilar", "Similar photos: the stacks' strips and the chosen stack, edited ones badged"),
            ("FixEditedTrash", "DeleteMarked", "Trash: marked and vault photos with edits show the badge"),
            ("FixCompareDetails", "CompareKeep", "Compare, C to Trash: A and B kept, each filled-in detail listed once; the badge in the headings"),
            ("FixDeleteWindow", "DeleteVault", "Four selected and marked, two unticked, Delete: the window's counts after the delete"),
            ("FixDeleteGrid", "PhotoReview", "Back in Photos: the sidebar's Trash counts match the window; 2 selected, the deleted ones gone"),
        ],
    },
    "compare-grid": {
        "library": "boards",
        "prepare": "scene_compare:twelve",
        "title": "Compare with twelve similar photos (D-48): a grid that fits the window, D on nine, the details on",
        "shots": [  # (script in boards/compare.js, board compared, what the shot shows)
            ("CompareGrid12", "ComparePhotos", "Twelve similar photos open with C: a grid, every photo as big as it can be, one short line each"),
            ("CompareGrid12Marked", "CompareKeep", "D on nine photos: the three left unmarked are kept, the status line says so"),
            ("CompareGrid12Details", "ComparePhotos", "Details on (I): every detail under each photo; the grid scrolls down, never sideways"),
        ],
    },
    "compare-again": {
        "library": "boards",
        "prepare": "scene_compare:six",
        "title": "A stack of six decided (three kept), back in Photos, then the three kept compared again (CC-046)",
        "shots": [  # (script in boards/compare.js, board compared, what the shot shows)
            ("CompareAgainPanel", "PhotoReviewSimilar", "After keeping three of six: the panel says You kept these 3, its button Compare these 3 again; no stale Compare 6"),
            ("CompareAgainOpen", "ComparePhotos", "Compare these 3 again: the three kept, each marked You kept this, ready for a change of mind"),
        ],
    },
    "settings-on-top": {
        "library": "boards",
        "title": "Settings over every place: the gear pressed in Albums, Import and Utilities, Ctrl+, over the map and the Edit view, and People from Settings",
        "shots": [  # (script in boards/layers.js, board compared, what the shot shows)
            ("ImportGearPlace", "ImportStart", "Import open: the top bar's Utilities, gear and ? where they are in Photos"),
            ("SettingsOverAlbums", "SettingsAppearance", "Albums open, the gear pressed: Settings in front"),
            ("SettingsOverImport", "SettingsAppearance", "Import open, the gear pressed: Settings in front"),
            ("SettingsOverUtilities", "SettingsAppearance", "Utilities open, the gear pressed: Settings in front"),
            ("SettingsOverMap", "SettingsAppearance", "The map open, Ctrl+,: Settings in front"),
            ("SettingsOverEditor", "SettingsAppearance", "The Edit view open, Ctrl+,: Settings in front"),
            ("SettingsPeople", "SettingsAppearance", "Albums open, the gear, then People…: the People window in front"),
        ],
    },
    "sidebar": {
        "library": "fresh",
        "title": "The sidebar's width: dragged wider, and hidden with Ctrl+B",
        "shots": [  # (script in boards/sidebar.js, board compared, what the shot shows)
            ("SidebarWide", "PhotoReview", "The sidebar dragged 150 px wider (no board)"),
            ("SidebarHidden", "PhotoReview", "The sidebar hidden with Ctrl+B (no board)"),
        ],
    },
    "fresh-delete": {
        "library": "fresh",
        "title": "Delete on a library with an archive but no delete vault yet (CC-026): the vault is made beside the archive",
        "shots": [  # (script in boards/vault.js, board compared, what the shot shows); in this order
            ("FreshDeleteKey", "DeleteMarked", "Two photos selected, the Delete key: the window offers to mark and delete them"),
            ("FreshDeleteMoved", "DeleteMarked", "Mark these 2 photos and delete: the vault made beside the archive, the photos moved"),
            ("FreshDeleteInVault", "DeleteVault", "Review › Delete vault: the two photos are in it"),
            ("FreshDeleteDisks", "SettingsAppearance", "Settings › Archive and disks: the delete vault made beside the archive"),
            ("FreshRotateApplied", "UtilRunning", "A photo turned with R, then Utilities › Apply rotations run: needs prior revisions"),
            ("FreshPriorDisks", "SettingsAppearance", "Settings › Archive and disks: prior revisions made beside the archive"),
        ],
    },
    "trash": {
        "library": "fresh",
        "title": "Trash (D-46): one window with two ways in, Marked to delete and In the delete vault",
        "shots": [  # (script in boards/vault.js, board compared, what the shot shows); in this order
            ("TrashEmpty", "DeleteVault", "Review › Trash › Delete vault on a fresh library: both sections say they are empty"),
            ("TrashFromDelete", "DeleteMarked", "Three photos selected, the Delete key: Trash at Marked to delete, offering to mark them"),
            ("TrashAfterDelete", "DeleteVault", "Mark these 3 photos and delete: the window stays open, the photos in the delete vault"),
            ("TrashFromVault", "DeleteVault", "Two more marked with D, then the sidebar's Delete vault: Trash at In the delete vault"),
            ("TrashErased", "DeleteVault", "Erase 1 file for good: the record stays, in the Erased files group, opened"),
            ("TrashForgetAsk", "DeleteVault", "Erase and forget completely…: the confirmation spells out the difference"),
        ],
    },
    "vault-by-hand": {
        "library": "fresh",
        "prepare": "by_hand",
        "title": "A delete vault added by hand before CC-026: its year folders among the operator's own files, then tidied",
        "shots": [
            ("VaultByHandDelete", "DeleteMarked", "Delete two photos: the one-line notice offers to tidy the vault"),
            ("VaultByHandTidy", "SettingsAppearance", "Settings › Archive and disks › Delete vault: what tidying moves, first"),
            ("VaultByHandTidied", "SettingsAppearance", "Tidy the delete vault into its own folder: done"),
        ],
    },
    "vault-unplugged": {
        "library": "fresh",
        "prepare": "unplugged",
        "title": "The delete vault's folder is gone (a USB stick): Delete asks where deleted photos go",
        "shots": [
            ("VaultUnpluggedDelete", "DeleteMarked", "Mark these 2 photos and delete: the vault cannot be used, choose a place"),
            ("VaultUnpluggedChoose", "DeleteMarked", "Choose where deleted photos go…: the full folder shown before saving"),
            ("VaultUnpluggedDone", "DeleteMarked", "Use this place: the photos moved into the new vault"),
        ],
    },
    "backup": {
        "library": "fresh",
        "prepare": "scene_backup:share",
        "pick_folder": "Home server/photos-backup",
        "title": "Settings › Backup (CC-030): not set up, the folder chosen, the first backup running, all good, Restore…",
        "shots": [  # (script in boards/backup.js, board compared, what the shot shows); in this order
            ("BackupNotSetUp", "SettingsAppearance", "Settings › Backup on a library with no backup folder (no board)"),
            ("BackupNeverRun", "SettingsAppearance", "Choose…: the home server's folder chosen, the first backup's estimate (no board)"),
            ("BackupRunning", "SettingsAppearance", "Back up now: the first backup running, its progress (no board)"),
            ("BackupAllGood", "SettingsAppearance", "Backed up twice and the whole backup checked: all good (no board)"),
            ("BackupRestorePicker", "SettingsAppearance", "Restore…: the backups in the folder, the latest picked (no board)"),
            ("BackupRestoreDone", "SettingsAppearance", "Restore… of the older backup into an empty folder: its proof (no board)"),
        ],
    },
    "backup-problem": {
        "library": "fresh",
        "prepare": "scene_backup:problem",
        "title": "Settings › Backup with problems: a photo damaged on this computer, a disk that is not connected",
        "shots": [
            ("BackupProblem", "SettingsAppearance", "A damaged photo with Restore this file from the backup, and a disk not connected (no board)"),
            ("BackupProblemRestored", "SettingsAppearance", "Restore this file from the backup clicked: the good copy back (no board)"),
        ],
    },
    "backup-refused": {
        "library": "fresh",
        "prepare": "scene_backup:refused",
        "title": "Settings › Backup refused: an older copy of the database put back",
        "shots": [
            ("BackupRefused", "SettingsAppearance", "Backups stopped: this database is older than the backup (no board)"),
            ("BackupRefusedConfirm", "SettingsAppearance", "Start a separate line of backups: the question first (no board)"),
        ],
    },
    "import-outcomes": {
        "library": "fresh",
        "prepare": "scene_imports:outcomes",
        "title": "Imports that bring nothing new say so, and Stop ends an import within seconds",
        "shots": [  # (script in boards/importoutcome.js, board compared, what the shot shows); in this order
            ("ImportAllDuplicates", "ImportRunning", "Only Trip duplicates ticked and imported: all already in the archive, said so"),
            ("ImportEmptyFolder", "ImportRunning", "Only Empty folder ticked and imported: no photos found, and what was looked for"),
            ("ImportStopping", "ImportRunning", "Old drive importing, Stop pressed and confirmed: stopping"),
            ("ImportStopped", "ImportRunning", "The stopped import, a moment later"),
            ("JustImportedExplained", "PhotoReview", "Just imported after imports that added nothing: the explanation above the photos"),
        ],
    },
    "import-album-choice": {
        "library": "fresh",
        "prepare": "scene_imports:album_choice",
        "title": "Make an album from its folders: ticked for a source of event folders, off for one of date folders",
        "shots": [  # (script in boards/importalbum.js, board compared, what the shot shows)
            ("ImportAlbumChoice", "ImportStart", "Family events ticked to make an album with its folders; Old archive 2015 left off"),
        ],
    },
    "folder-trees": {
        "library": "fresh",
        "prepare": "scene_imports:folder_trees",
        "title": "Folder trees imported as albums: the album opens as the tree, and each NH is its own tag",
        "shots": [  # (script in boards/foldertree.js, board compared, what the shot shows)
            ("AlbumFolderTree", "AlbumsTab", "My Homes opened as its tree (Boston, NH, Spain, Stockholm), NH chosen"),
            ("TagSuggestionsNH", "PhotoReview", "Typing NH suggests My Homes › NH and Paintball › NH, each on its own line"),
        ],
    },
    "album-folders": {
        "library": "fresh",
        "prepare": "scene_imports:album_folders",
        "title": "A folder-tree album's own folders (CC-067): Folders view with tiles, the tree in the album list, List view",
        "shots": [  # (script in boards/albumfolders.js, board compared, what the shot shows)
            ("AlbumFoldersView", "AlbumsTab", "Family Pictures in the Folders view: the path, a tile per year, the photos directly in the top"),
            ("AlbumFoldersInside", "AlbumsTab", "Inside 1957: the tree open in the album list at every depth, the month tiles"),
            ("AlbumFoldersList", "AlbumsTab", "The List view: every photo with a bold heading per folder"),
            ("AlbumFoldersSidebar", "PhotoReview", "The Photos sidebar: the album opened as its folder tree"),
        ],
    },
    "fresh-all": {
        "library": "fresh",
        "title": "Every area after the first import: made-up phone photos, nothing marked, reviewed or saved",
        "shots": [
            ("FreshReview", "PhotoReview", "Photo Review right after the first import, the first photo chosen"),
            ("FreshReviewFilterBar", "FilterFinal", "The filter bar's Date shortcut on the fresh library"),
            ("FreshReviewWindow", "FilterFinalWindow", "The filter window with no filter yet"),
            ("FreshNeedsReview", "ReviewFolders", "Needs review after the first import"),
            ("FreshNeedsReviewDates", "ReviewFolders", "Needs review, the photos whose date came from the file name"),
            ("FreshDuplicates", "ReviewDuplicates", "Duplicates: the import dropped its exact copies"),
            ("FreshSimilar", "PhotoReviewSimilar", "Similar photos: the one stack the import found"),
            ("FreshMap", "MapItaly", "The map with the base map"),
            ("FreshLocations", "MapLocations", "Location review"),
            ("FreshEdit", "EditView", "Edit on a fresh photo"),
            ("FreshUnderwater", "UnderwaterDive", "Underwater fix on a fresh photo"),
            ("FreshDeleteNone", "DeleteMarked", "Delete marked photos with nothing marked"),
            ("FreshVault", "DeleteVault", "Delete vault, empty"),
            ("FreshUtilities", "UtilRename", "Utilities: Rename archive files"),
            ("FreshUtilCheck", "UtilCheck", "Utilities: Check the archive"),
            ("FreshUtilSimilar", "UtilRunning", "Utilities: Find similar photos"),
            ("FreshSettingsGeneral", "SettingsAppearance", "Settings: General"),
            ("FreshSettingsAppearance", "SettingsAppearance", "Settings: Appearance"),
            ("FreshSettingsDisks", "SettingsAppearance", "Settings: Archive and disks"),
            ("FreshSettingsImport", "SettingsAppearance", "Settings: Import"),
            ("FreshSettingsMap", "SettingsMap", "Settings: Map storage"),
            ("FreshSettingsHolidays", "SettingsFeatures", "Settings: Holidays, the starter calendar (no board)"),
            ("FreshSettingsHolidaysFind", "SettingsFeatures", "Settings: Holidays, searching for Diwali (no board)"),
            ("FreshSettingsFeatures", "SettingsFeatures", "Settings: Features"),
            ("FreshSettingsKeys", "SettingsAppearance", "Settings: Keys"),
            ("FreshSettingsAccounts", "SettingsAppearance", "Settings: Accounts"),
            ("FreshSettingsBackup", "SettingsAppearance", "Settings: Backup"),
            ("FreshSettingsAdvanced", "SettingsAppearance", "Settings: Advanced"),
            ("FreshSettingsPeople", "SettingsAppearance", "Settings: People…"),
            ("FreshImportNewPerson", "ImportStart", "Import…, Whose photos: New person… chosen, a name typed, not added yet (no board)"),
            ("FreshHelp", "HelpHome", "Help"),
            ("FreshHelpKeys", "HelpKeys", "Keyboard shortcuts"),
            # these change the library: last, in this order (each theme starts from the same library)
            ("FreshSettingsHolidaysUS", "SettingsFeatures",
             "Settings: Holidays after Add all holidays of United States, Thanksgiving Day being changed (no board)"),
            ("FreshDeleteMarked", "DeleteMarked", "Delete marked photos after marking three with Red X"),
            ("FreshImportAgain", "ImportStart", "Import… a second time: the archive disk and the last source known"),
            ("FreshImportAgainDone", "ImportHistory", "The second import done: new photos and the copies it left out"),
            ("FreshImportAgainReview", "PhotoReview", "Photo Review after the second import"),
        ],
    },
}


def scene_plan(names: list[str], theme: str | None) -> list[dict[str, str]]:
    """Each scene's shots in its order, each theme in turn (a theme's run starts from the library as
    built, so shots that change it run in order and the other theme sees the same states)."""
    shots = []
    for name in names:
        for t in ([theme] if theme else ["dark", "light"]):
            for script, board, what in SCENES[name]["shots"]:
                shots.append({"name": script, "base": script, "theme": t, "file": script + ("-light" if t == "light" else ""),
                              "board": board, "what": what, "scene": name, "library": SCENES[name].get("library", "fresh")})
    return shots


def shoot_scenes(work: Path, out: Path, shots: list[dict[str, str]], timeout: int) -> int:
    """Build each library the shots need once, then for each (library, scene, theme) run the shooter on a
    fresh copy of it; the results of every run go into out/results.json."""
    from tests.visual import fresh
    code = 0
    results: list[dict] = []
    built: dict[str, tuple[Path, dict[str, str]]] = {}
    runs: dict[tuple[str, str, str], list[dict[str, str]]] = {}
    for s in shots:
        runs.setdefault((s["library"], s["scene"], s["theme"]), []).append(s)
    for (lib, scene, _theme), group in runs.items():
        folder, snapshot = work / lib, work / f"{lib}-as-built"
        if lib not in built:
            if lib == "boards":
                from tests.visual import library
                built[lib] = library.build(folder)
            else:
                built[lib] = fresh.build(folder, imported=lib != "empty")
            shutil.copytree(folder, snapshot, symlinks=True)
            print(f"library {lib} ready", flush=True)
        else:                                  # the run before may have changed it: as built again
            shutil.rmtree(folder)
            shutil.copytree(snapshot, folder, symlinks=True)
        db, env = built[lib]
        os.environ.update(env)
        prepare = SCENES.get(scene, {}).get("prepare")
        if prepare:                            # the scene's own state, on this copy of the library
            import importlib
            module, _, fn = prepare.rpartition(":" if ":" in prepare else ".")
            getattr(importlib.import_module(f"tests.visual.{module or 'scene_vault'}"), fn)(db, folder)
        if SCENES.get(scene, {}).get("db_source"):     # for the driver's engine only: its own settings folder
            env = {**env, "XDG_CONFIG_HOME": str(folder / "config"), "APPDATA": str(folder / "config")}
        cfg = {"v2": str(V2), "python": sys.executable, "db": str(db), "screens": str(build_screens()),
               "db_source": SCENES.get(scene, {}).get("db_source"),
               "out": str(out), "boards": group, "pick_folder": str(folder / SCENES.get(scene, {}).get("pick_folder", "card2")),
               "ready": ".top-tab, .setup-card" if lib == "empty" else "[role=gridcell]"}
        cfg_path = work / "config.json"
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        code = run_driver(cfg_path, env, timeout) or code
        done = out / "results.json"
        if done.exists():
            results += json.loads(done.read_text(encoding="utf-8"))
            done.unlink()
    (out / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    return code


def write_scene_index(out: Path, shots: list[dict[str, str]], results: list[dict]) -> Path:
    by_file = {r["file"]: r for r in results}
    designs = out / "designs"
    designs.mkdir(exist_ok=True)
    e = html.escape
    rows = []
    for s in shots:
        design_name = s["board"] + ("Light" if s["theme"] == "light" and (DESIGNS / f"{s['board']}Light.jpg").exists() else "")
        jpg = DESIGNS / f"{design_name}.jpg"
        if jpg.exists():
            shutil.copyfile(jpg, designs / jpg.name)
        notes = by_file.get(s["file"] + ".png", {"notes": ["no screenshot: the shooter stopped before this shot"]})["notes"]
        note_html = "".join(f"<li>{e(n)}</li>" for n in notes)
        rows.append(f'<section id="{e(s["file"])}"><h2>{e(s["what"])} <small>{e(s["file"])} beside {e(design_name)}</small></h2>'
                    f'{f"<ul class=notes>{note_html}</ul>" if note_html else ""}'
                    f'<div class=pair><figure><img src="designs/{e(jpg.name)}" alt="design"><figcaption>Design board {e(design_name)}'
                    f'</figcaption></figure><figure><img src="{e(s["file"])}.png" alt="screenshot"><figcaption>The app ({e(s["theme"])})'
                    f'</figcaption></figure></div></section>')
    titles = "; ".join(SCENES[n]["title"] for n in dict.fromkeys(s["scene"] for s in shots))
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Scenes and the boards</title><style>
body{{font:14px system-ui,sans-serif;margin:16px;background:#f4f4f6;color:#111}}
.pair{{display:grid;grid-template-columns:1fr 1fr;gap:12px}} figure{{margin:0}} img{{width:100%;border:1px solid #bbb}}
figcaption{{color:#555;font-size:12px}} section{{margin-bottom:36px}} h2{{font-size:16px}} small{{color:#777;font-weight:normal}}
.notes{{background:#fff3cd;border:1px solid #e0c060;padding:6px 6px 6px 24px}}
</style></head><body><h1>{e(titles)}</h1><p>Built {time.strftime('%Y-%m-%d %H:%M')}, 1600 x 1000.</p>{''.join(rows)}</body></html>"""
    index = out / "index.html"
    index.write_text(page, encoding="utf-8")
    return index


def board_list() -> list[dict[str, str]]:
    """Spec 7's Board list: page, title and name of each board, in its order."""
    text = SPEC7.read_text(encoding="utf-8")
    rows = text.split("## Board list", 1)[1]
    out = []
    for page, title, name in re.findall(r"^\| ([^|]+?) \| ([^|]+?) \| \[(\w+)\]", rows, re.M):
        out.append({"page": page, "title": title, "name": name})
    return out


def plan(boards: list[dict[str, str]], wanted: list[str], theme: str | None) -> list[dict[str, str]]:
    """The shots to take: name (the board compared), base (its script), theme and file name."""
    wanted = set(wanted) | {n[:-len("Light")] for n in wanted if n.endswith("Light")}
    shots = []
    for b in boards:
        light = b["page"] == "Light mode"
        base = b["name"][:-len("Light")] if light else b["name"]
        if b["page"] in NOT_BUILT or (wanted and b["name"] not in wanted and base not in wanted):
            continue
        if theme is None:
            t = "light" if light else "dark"
        elif light:
            continue              # one theme for all: the base board is shot in it
        else:
            t = theme
        shots.append({"name": b["name"], "base": base, "theme": t, "file": base + ("-light" if t == "light" else "")})
    return shots


def default_out() -> Path:
    scratch = os.environ.get("CLAUDE_SCRATCH")
    return Path(scratch) / "pyphoto-boards" if scratch else Path(tempfile.gettempdir()) / "pyphoto-boards"


def build_screens() -> Path:
    screens = V2 / "screens"
    dist = screens / "dist" / "index.html"
    newest = max(p.stat().st_mtime for p in (screens / "src").rglob("*") if p.is_file())
    newest = max(newest, *(p.stat().st_mtime for p in (screens / "index.html", screens / "vite.config.ts")))
    if not dist.exists() or dist.stat().st_mtime < newest:
        print("building the screens (screens/dist is older than screens/src)...", flush=True)
        subprocess.run(["npm", "run", "build"], cwd=screens, check=True, stdout=subprocess.DEVNULL)
    return dist.parent


def electron() -> Path:
    exe = os.environ.get("PYPHOTO_ELECTRON") or str(V2 / "desktop" / "node_modules" / "electron" / "dist" / "electron")
    if not Path(exe).exists():
        sys.exit(f"Electron not found at {exe}: run npm ci in v2/desktop, or set PYPHOTO_ELECTRON")
    return Path(exe)


def run_driver(cfg_path: Path, env: dict[str, str], timeout: int) -> int:
    proc = subprocess.Popen([str(electron()), str(Path(__file__).with_name("driver.js")), "--config", str(cfg_path),
                             "--no-sandbox"], env={**os.environ, **env}, start_new_session=True)
    try:
        return proc.wait(timeout=timeout)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        print("the board shooter took too long; stopping it", file=sys.stderr)
        return 1
    finally:
        # Electron stops the engine itself; whatever is still alive in its group goes now
        # (Ctrl+C first, so the engine runs its own stop; then for good).
        for sig, wait in ((signal.SIGINT, 10), (signal.SIGKILL, 0)):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                break
            end = time.time() + wait
            while time.time() < end and _group_alive(proc.pid):
                time.sleep(0.2)
        proc.wait()


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False


def write_index(out: Path, boards: list[dict[str, str]], shots: list[dict[str, str]], results: list[dict]) -> Path:
    by_file = {r["file"]: r for r in results}
    info = {b["name"]: b for b in boards}
    designs = out / "designs"
    designs.mkdir(exist_ok=True)
    e = html.escape
    rows = []

    def row(b: dict[str, str], design_name: str, shot: str, notes: list[str]) -> str:
        jpg = DESIGNS / f"{design_name}.jpg"
        if jpg.exists():
            shutil.copyfile(jpg, designs / jpg.name)
        design = f'<img src="designs/{e(jpg.name)}" alt="design {e(design_name)}">' if jpg.exists() else "<p>no design image</p>"
        note_html = "".join(f"<li>{e(n)}</li>" for n in notes)
        return (f'<section id="{e(b["name"])}"><h2>{e(b["page"])}: {e(b["title"])} <small>{e(b["name"])}</small></h2>'
                f'{f"<ul class=notes>{note_html}</ul>" if note_html else ""}'
                f'<div class=pair><figure>{design}<figcaption>Design board</figcaption></figure>'
                f'<figure>{shot}<figcaption>The app</figcaption></figure></div></section>')

    for s in shots:
        b = info[s["name"]]
        design_name = s["name"]
        if s["theme"] == "light" and (DESIGNS / f"{s['base']}Light.jpg").exists():
            design_name = f"{s['base']}Light"
        r = by_file.get(s["file"] + ".png", {"notes": ["no screenshot: the shooter stopped before this board"]})
        rows.append(row(b, design_name, f'<img src="{e(s["file"])}.png" alt="screenshot {e(s["file"])}">', r["notes"]))
    for b in boards:
        if b["page"] in NOT_BUILT:
            rows.append(row(b, b["name"], "<p class=nb>not built: the tablet and phone layouts are later work</p>", []))
    boards = [info[s["name"]] for s in shots] + [b for b in boards if b["page"] in NOT_BUILT]
    toc = "".join(f'<a href="#{html.escape(b["name"])}">{html.escape(b["name"])}</a> ' for b in boards)
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Boards and the app</title><style>
body{{font:14px system-ui,sans-serif;margin:16px;background:#f4f4f6;color:#111}}
.pair{{display:grid;grid-template-columns:1fr 1fr;gap:12px}} figure{{margin:0}} img{{width:100%;border:1px solid #bbb}}
figcaption{{color:#555;font-size:12px}} section{{margin-bottom:36px}} h2{{font-size:16px}} small{{color:#777;font-weight:normal}}
.notes{{background:#fff3cd;border:1px solid #e0c060;padding:6px 6px 6px 24px}} .nb{{color:#a00}} .toc a{{margin-right:6px}}
</style></head><body><h1>Design boards beside the real app</h1><p>Built {time.strftime('%Y-%m-%d %H:%M')}, 1600 x 1000.</p>
<p class=toc>{toc}</p>{''.join(rows)}</body></html>"""
    index = out / "index.html"
    index.write_text(page, encoding="utf-8")
    return index


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m tests.visual.shoot", description=__doc__.split("\n\n")[0])
    p.add_argument("--board", action="append", default=[], help="a board name (repeat for more); default all")
    p.add_argument("--theme", choices=["dark", "light"], help="one theme for every board; default dark, Light boards light")
    p.add_argument("--scene", action="append", default=[], choices=sorted(SCENES) + ["fresh"],
                   help="a scene instead of boards (repeat for more); fresh: every fresh scene")
    p.add_argument("--shot", action="append", default=[], help="with --scene: only the shots whose script name starts with this")
    p.add_argument("--out", type=Path, default=None, help="output folder (default $CLAUDE_SCRATCH/pyphoto-boards)")
    p.add_argument("--timeout", type=int, default=600, help="seconds before the shooter is stopped")
    args = p.parse_args(argv)
    out = (args.out or default_out()).resolve()
    if out == REPO or REPO in out.parents:
        sys.exit("the output folder must be outside the repository")
    boards = board_list()
    names = {b["name"] for b in boards}
    unknown = [n for n in args.board if n not in names]
    if unknown:
        sys.exit(f"unknown board(s): {', '.join(unknown)}")
    if args.scene and args.board:
        sys.exit("give boards or scenes, not both (they use different libraries)")
    if "fresh" in args.scene:
        args.scene = [n for n in SCENES if SCENES[n].get("library", "fresh") != "boards"]
    shots = scene_plan(args.scene, args.theme) if args.scene else plan(boards, args.board, args.theme)
    if args.shot:
        shots = [s for s in shots if any(s["base"].startswith(n) for n in args.shot)]
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.png"):
        old.unlink()
    started = time.time()
    work = Path(tempfile.mkdtemp(prefix="pyphoto-boards-"))
    try:
        if args.scene:
            code = shoot_scenes(work, out, shots, args.timeout)
        else:
            from tests.visual import library
            db, env = library.build(work / "library")
            print(f"library ready ({time.time() - started:.0f} s)", flush=True)
            cfg = {"v2": str(V2), "python": sys.executable, "db": str(db), "screens": str(build_screens()),
                   "out": str(out), "boards": shots}
            cfg_path = work / "config.json"
            cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
            code = run_driver(cfg_path, env, args.timeout)
    finally:
        from core.shared import exiftool
        exiftool.close_all()
        shutil.rmtree(work, ignore_errors=True)
    results_file = out / "results.json"
    results = json.loads(results_file.read_text(encoding="utf-8")) if results_file.exists() else []
    index = write_scene_index(out, shots, results) if args.scene else write_index(out, boards, shots, results)
    gaps = [r for r in results if r["notes"]]
    print(f"\n{len(results)} of {len(shots)} {'shots' if args.scene else 'boards'} shot in {time.time() - started:.0f} s; "
          f"{len(gaps)} with notes. Open {index}")
    return code


if __name__ == "__main__":
    sys.exit(main())
