"""What the migration does with each table and column of a version 1 database.

What: the action per table (Spec 2, Migration, table by table), the columns
that are dropped or turned into storage roots (Spec 2, Changes to existing
schema, rows 3 to 6 and 11), and the order tables are copied in.
Why: one place answers "what happens to this table or column", for the
preview, the job and the report alike.
Outcome: plain data, no database access.
"""
from __future__ import annotations

from dataclasses import dataclass

COPY = {"SourceDirectorySubAlbums", "FileRenameHistory", "AuditQueue", "QuickBackups",
        "MetadataUpgradeHistory", "ImportSession", "FileProcessingLog", "DuplicateMapping",
        "AuditRetentionSettings", "ProcessedFiles", "ImportRuns", "TriageActions", "CloudSyncStatus",
        "FileLocations"}
CONVERT = {"DatabaseMetadata", "SourceDirectories", "Albums", "AlbumPhotos", "UnreliableDates", "DeletedFiles"}
MUST_BE_EMPTY = {"PendingOperations": "Finish the crash recovery in today's app first",
                 "CloudUploadQueue": "Let today's app finish its cloud uploads first"}
REBUILT = {"ThumbnailCache": "thumbnails are made again",
           "HashCache": "import progress state; rebuilt",
           "ProgressSessions": "import progress state; rebuilt",
           "ScannedDirectories": "import progress state; rebuilt",
           "ProcessingCheckpoints": "import progress state; rebuilt",
           "SavedQueries": "2.x saved searches: each one 3.0 can read becomes a smart album; the others are listed "
                           "under Saved searches with the reason"}
NOT_CARRIED = {"FavoritesArchive": "not carried (D-19): an exported filter album does the favourites copy"}
NOT_COPIED = ("rebuilt", "dropped", "must_be_empty")
"""Actions that copy no rows: the report counts 0 new rows for them."""
IGNORED = {"sqlite_sequence", "sqlite_stat1", "sqlite_stat4"}

PROGRESS_FILES = "ProcessedFiles (import progress)"
"""progress_persistence.py also made a ProcessedFiles table, in the main database. It is progress state
(D-19: not carried); the auto-import watcher's ProcessedFiles, in its own file, is the one copied."""

AUTOIMPORT_FILE = ".autoimport_state.db"
"""The auto-import watcher's tables sit in this file beside today's database (D-19: they move in)."""
AUTOIMPORT_TABLES = ("ProcessedFiles", "ImportRuns")

# Copy order: parents before children, so the report fills in a sensible order.
ORDER = ["Albums", "SourceDirectories", "SourceDirectorySubAlbums", "ImportSession",
         "UniquePhotos", "AlbumPhotos", "UnreliableDates", "DeletedFiles", "TriageActions", "FileProcessingLog",
         "DuplicateMapping", "FileRenameHistory", "MetadataUpgradeHistory", "AuditQueue", "AuditRetentionSettings",
         "QuickBackups", "CloudSyncStatus", "FileLocations", "ProcessedFiles", "ImportRuns"]

DROPPED = {
    "UniquePhotos": {"partial_hash": "partial hash dropped (Spec 2 change 11)",
                     "partial_hash_bytes": "partial hash dropped (Spec 2 change 11)"},
    "DatabaseMetadata": {"archive_location": "now a storage root", "video_archive_location": "now a storage root",
                         "prior_revision_archive_location": "now a storage root",
                         "delete_vault_location": "now a storage root", "backup_location": "now a storage root",
                         "thumbnail_cache_dir": "the thumbnail cache is kept by each computer (D-09)",
                         "schema_version": "3.0 keeps its own schema version"},
    "SourceDirectories": {"path": "now a storage root"},
    "Albums": {"storage_location": "now a storage root"},
    "AlbumPhotos": {"album_file_path": "relative_album_path keeps the same place"},
    "UnreliableDates": {"archive_path": "relative_archive_path keeps the same place"},
    "DeletedFiles": {"original_archive_path": "relative_archive_path keeps the same place",
                     "delete_vault_path": "relative_vault_path keeps the same place"},
}

LOCATION_ROOTS = [("archive_location", "archive", "Archive"), ("video_archive_location", "video", "Video archive"),
                  ("prior_revision_archive_location", "prior_revision", "Prior revisions"),
                  ("delete_vault_location", "delete_vault", "Delete vault"), ("backup_location", "backup", "Backups")]
"""DatabaseMetadata location column -> root kind and name (Spec 2 change 3)."""

STORAGE_TYPE_KIND = {"archive": "archive", "video_archive": "video", "prior_revision": "prior_revision"}
"""Today's UniquePhotos.storage_type -> the root kind that holds the file."""

VIDEO_ENDINGS = {".mov", ".mp4", ".m4v", ".3gp", ".avi", ".mkv", ".webm", ".mts", ".wmv", ".mpg", ".mpeg"}
NO_DATE_YEAR = "1000"
"""Today's app files a photo with no date under 1000-01-01 (constants.INVALID_DATE_YEAR)."""

UNIQUE_NAMES = {"Albums": "album_name"}
"""Names that version 2 keeps unique ignoring case (D-23); today they differ by case only. Smart albums made from
saved searches take theirs in _searches."""


@dataclass(frozen=True)
class Source:
    """One table to account for: where it is read from and what happens to it."""
    name: str          # the name in the report
    db: str            # 'main' or 'autoimport'
    table: str         # its name in that file
    action: str        # a TableAction
    note: str = ""     # why, for tables that are not copied


def action_of(table: str) -> tuple[str, str]:
    """The action for a table of today's main database, and a note for tables that are not copied."""
    if table in COPY:
        return "copy", ""
    if table == "UniquePhotos":
        return "copy_with_photo_ids", ""
    if table in CONVERT:
        return "convert_paths", ""
    if table in MUST_BE_EMPTY:
        return "must_be_empty", ""
    if table in REBUILT:
        return "rebuilt", REBUILT[table]
    return "dropped", NOT_CARRIED.get(table, "not part of today's schema; not carried over")
