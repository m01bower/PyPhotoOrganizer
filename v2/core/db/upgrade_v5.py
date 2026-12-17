"""Schema 4 to 5 (CC-045): indexes for an archive of tens of thousands of photos.

What: one transaction that adds the indexes schema.sql marks "[schema 5]":
- idx_evidence_staging, MetadataEvidence(staging_id): one staged file's evidence (dates scoring,
  places, the migration's archive read);
- idx_clues_staging, EventClues(staging_id): one staged file's folder words and keywords (places);
- idx_gps_photo, PhotoGPS(photo_id, status): every position of a photo, any status (places);
- idx_staging_folder, ImportStaging(replace(source_path, '\\', '/')): the files of one folder (dates);
- idx_unique_root_path, UniquePhotos(root_id, relative_path): the names taken in one archive folder (filing).
No table, column or row changes.
Why: without them each of those lookups read the whole table, so migration, the places job and
imports slowed with the square of the archive (the 10,000 and 50,000 photo scale runs).
Outcome: the database at schema 5, or unchanged at schema 4 if anything fails. Building the
indexes reads each table once: seconds for 50,000 photos.
"""
from __future__ import annotations

import sqlite3

MARK = "[schema 5]"


def indexes(schema_sql: str) -> list[str]:
    """The CREATE INDEX statements schema 5 added, as schema.sql has them."""
    return [line.split(";", 1)[0].replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1)
            for line in schema_sql.splitlines() if line.startswith("CREATE INDEX") and MARK in line]


def upgrade(conn: sqlite3.Connection, schema_sql: str) -> None:
    """Bring a schema 4 database to schema 5 in one transaction. Safe straight after the 3 to 4 step in the
    same start-up (it reads and changes only indexes, each made only if missing)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        for statement in indexes(schema_sql):
            conn.execute(statement)
        conn.execute("PRAGMA user_version = 5")
        conn.execute("UPDATE DatabaseMetadata SET schema_version = 5 WHERE id = 1")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
