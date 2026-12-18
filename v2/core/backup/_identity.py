"""The library's identity and its line of snapshots (D-45, rule 5).

What: DatabaseMetadata.library_id (a UUID given on the first backup and never changed),
library_generation (raised by one for every snapshot, never lowered) and backup_lineage (the IDs
of the snapshots this database has made, newest last; never trimmed). Written by core.backup only, in
one transaction, just before the snapshot is taken, so each snapshot holds its own ID. A run that
fails before its snapshot is published leaves an unpublished ID; drop() takes it out again (the run
does so when it fails, and the next run does for one a crash left), so failed runs never push a
published ID out and the lineage's newest ID is always a published snapshot.
Why: a database restored from an old copy, or a copy on another laptop, must never overwrite a
newer backup. The backup's newest checked snapshot must be one this database made (its ID is in
the lineage): then this database descends from it. Otherwise it is older (its generation is lower)
or a different copy, and is refused in plain words.
Outcome: identity(), bump(), drop(), and judge() for the refusal.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from typing import Any

from core.db.connection import Database

LINEAGE_KEEP: int | None = None
"""No cap (review 2): a published snapshot's ID is never trimmed, since a backup folder whose newest snapshot
left the lineage would refuse this database. Only published IDs stay (unpublished ones are dropped), so it
grows by one per snapshot actually made: about 40 bytes each."""


@dataclass
class Identity:
    library_id: str | None
    generation: int
    lineage: list[str]
    name: str


def identity(db: Database) -> Identity:
    row = db.query_one("SELECT library_id, library_generation, backup_lineage, database_name FROM DatabaseMetadata "
                       "WHERE id = 1")
    try:
        lineage = json.loads(row["backup_lineage"] or "[]")
    except ValueError:
        lineage = []
    return Identity(row["library_id"], int(row["library_generation"] or 0),
                    [x for x in lineage if isinstance(x, str)], row["database_name"])


def ensure_id(db: Database) -> str:
    """The library's ID, given now if it has none yet."""
    def give(c: sqlite3.Connection) -> str:
        row = c.execute("SELECT library_id FROM DatabaseMetadata WHERE id = 1").fetchone()
        if row[0]:
            return str(row[0])
        new = uuid.uuid4().hex
        c.execute("UPDATE DatabaseMetadata SET library_id = ? WHERE id = 1", (new,))
        return new
    return str(db.write(give))


def bump(db: Database, snapshot_name: Any) -> tuple[int, str]:
    """Raise the generation and add the new snapshot's ID to the lineage, in one transaction.
    snapshot_name(generation) gives the ID. Returns (generation, snapshot_id)."""
    def write(c: sqlite3.Connection) -> tuple[int, str]:
        row = c.execute("SELECT library_generation, backup_lineage FROM DatabaseMetadata WHERE id = 1").fetchone()
        gen = int(row[0] or 0) + 1
        try:
            lineage = [x for x in json.loads(row[1] or "[]") if isinstance(x, str)]
        except ValueError:
            lineage = []
        sid = snapshot_name(gen)
        lineage = lineage + [sid]
        c.execute("UPDATE DatabaseMetadata SET library_generation = ?, backup_lineage = ? WHERE id = 1",
                  (gen, json.dumps(lineage)))
        return gen, sid
    return db.write(write)


def drop(db: Database, ids: set[str]) -> None:
    """Take snapshot IDs that were never published out of the lineage (one transaction). The generation
    stays raised: it is never lowered."""
    if not ids:
        return

    def write(c: sqlite3.Connection) -> None:
        row = c.execute("SELECT backup_lineage FROM DatabaseMetadata WHERE id = 1").fetchone()
        try:
            lineage = [x for x in json.loads(row[0] or "[]") if isinstance(x, str)]
        except ValueError:
            return
        kept = [x for x in lineage if x not in ids]
        if kept != lineage:
            c.execute("UPDATE DatabaseMetadata SET backup_lineage = ? WHERE id = 1", (json.dumps(kept),))
    db.write(write)


LINEAGE_TAIL = 64               # the newest lineage IDs each snapshot records (CHECKED.json lineage_tail)


def judge(me: Identity, newest_id: str | None, newest_generation: int,
          newest_tail: list[str] | None = None, unpublished: set[str] | frozenset[str] = frozenset()) -> str | None:
    """None when this database may add to the line whose newest snapshot is newest_id; else
    "older_database" (this database is an earlier state of the one that made it: its newest published
    snapshot is in that snapshot's lineage) or "different_database" (a copy changed separately). IDs in
    unpublished (snapshots a run gave and did not see published) are passed over for "mine". A newest
    snapshot is accepted only by this database's own lineage, never by the journal beside it: a database
    restored from an old copy finds the newer journal there. Without the newest snapshot's
    lineage (its seal unreadable), the generations decide."""
    if newest_id is None or newest_id in me.lineage:
        return None                                        # this database made it (a renamed ID is never dropped)
    if newest_tail is not None:
        mine = next((x for x in reversed(me.lineage) if x not in unpublished), None)
        return "older_database" if mine is not None and mine in newest_tail else "different_database"
    return "older_database" if newest_generation > me.generation else "different_database"
