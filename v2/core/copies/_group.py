"""Step 4b: copy groups and photo IDs, then similar shots for imports with review on.

Waits until no active file of the session is before 'hashed', so every copy has its
hashes. Per file (Spec 3, Step 4; D-01):
- a copy of an archived photo (same file or content hash as a UniquePhotos row) takes
  that photo's ID; its group key is the archived file hash; DuplicateMapping and a
  'duplicate detected' log row are written as today;
- otherwise a file whose birth certificate (CC-080, _exported) names this library and an
  archived photo is filed with that photo: its group key is the photo's current file hash,
  and an 'exported copy' log row is written (no DuplicateMapping: it is not the same file);
- otherwise the group key is the content hash when another copy in this import shares
  it, else the file's own hash; the photo ID is the one an earlier copy (in any import)
  already has, else a new PhotoIds row.
The batch that groups the session's last file also forms the similar-shot groups, in
the same transaction, so a restart never forms them twice.
"""
from __future__ import annotations

import bisect
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError
from core.contracts.shapes import SessionId, StepProgress
from core.copies import _exported, _small
from core.copies._common import INACTIVE_SQL, SOURCE_COLUMNS, log_file, require_session, source_file
from core.shared.image_hash import sharpness, to_unsigned
from core.db.connection import Database, utc_now
from core.shared import features, similar_log, storage, workers

_ACTIVE = f"session_id = ? AND status NOT IN {INACTIVE_SQL}"


# -- copy groups ------------------------------------------------------------------------

def _archived(conn: sqlite3.Connection, file_hash: str, content_hash: str | None) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT file_hash, photo_id, relative_path, file_name FROM UniquePhotos "
        "WHERE file_hash = ? OR (? IS NOT NULL AND content_hash = ?) ORDER BY file_hash = ? DESC LIMIT 1",
        (file_hash, content_hash, content_hash, file_hash)).fetchone()


def _record_duplicate(conn: sqlite3.Connection, session_id: str, row: sqlite3.Row, arch: sqlite3.Row) -> None:
    now = utc_now()
    original_path = arch["relative_path"] or arch["file_name"]
    conn.execute(
        "INSERT INTO DuplicateMapping (original_hash, original_path, duplicate_source_path, first_seen_session, "
        "first_seen_timestamp, times_seen) VALUES (?, ?, ?, ?, ?, 1) "
        "ON CONFLICT (original_hash, duplicate_source_path) DO UPDATE SET times_seen = times_seen + 1, "
        "last_seen_session = excluded.first_seen_session, last_seen_timestamp = excluded.first_seen_timestamp",
        (arch["file_hash"], original_path, row["source_path"], session_id, now))
    same_file = arch["file_hash"] == row["file_hash"]
    log_file(conn, session_id, row["source_path"], "duplicate detected", "duplicate",
             file_hash=row["file_hash"], content_hash=row["content_hash"], file_size=row["file_size"],
             duplicate_of_hash=arch["file_hash"] if same_file else None,
             content_duplicate_of_hash=None if same_file else arch["file_hash"])


def _photo_id(conn: sqlite3.Connection, row: sqlite3.Row) -> int:
    known = conn.execute(
        "SELECT photo_id FROM ImportStaging WHERE photo_id IS NOT NULL "
        "AND (file_hash = ? OR (? IS NOT NULL AND content_hash = ?)) ORDER BY id LIMIT 1",
        (row["file_hash"], row["content_hash"], row["content_hash"])).fetchone()
    if known is None:
        known = conn.execute("SELECT photo_id FROM PhotoIds WHERE first_hash = ?", (row["file_hash"],)).fetchone()
    if known is not None:
        return int(known[0])
    cur = conn.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
                       (row["file_hash"], utc_now()))
    return int(cur.lastrowid)


def _exported_copy(conn: sqlite3.Connection, session_id: str, row: sqlite3.Row,
                   library: str | None) -> tuple[str, int] | None:
    """(group key, photo ID) for a copy this library exported (CC-080), else None."""
    found = _exported.marker(conn, row["id"], library)
    if found is None:
        return None
    pid = found[0]
    key = _exported.current_hash(conn, pid)
    if key is None:
        return None
    what = _exported.kind(conn, pid, row["file_hash"], row["content_hash"])
    log_file(conn, session_id, row["source_path"], "exported copy" if what == "exported_copy"
             else "exported copy edited elsewhere", "duplicate", file_hash=row["file_hash"],
             content_hash=row["content_hash"], file_size=row["file_size"])
    return key, pid


def _group_file(conn: sqlite3.Connection, session_id: str, row: sqlite3.Row, library: str | None = None) -> None:
    arch = _archived(conn, row["file_hash"], row["content_hash"])
    exported = None if arch is not None else _exported_copy(conn, session_id, row, library)
    if arch is not None:
        key, photo_id = arch["file_hash"], int(arch["photo_id"])
        _record_duplicate(conn, session_id, row, arch)
    elif exported is not None:
        key, photo_id = exported
    else:
        shared = row["content_hash"] is not None and conn.execute(
            f"SELECT 1 FROM ImportStaging WHERE {_ACTIVE} AND step != 'failed' AND content_hash = ? AND id != ?",
            (session_id, row["content_hash"], row["id"])).fetchone()
        key = row["content_hash"] if shared else row["file_hash"]
        photo_id = _photo_id(conn, row)
        _small.flag(conn, session_id, row, photo_id)          # a small picture kept: asked about (CC-101)
    conn.execute("UPDATE ImportStaging SET group_key = ?, photo_id = ?, step = 'grouped' WHERE id = ?",
                 (key, photo_id, row["id"]))


# -- similar shots ------------------------------------------------------------------------

def _when(text: object) -> datetime | None:
    """A taken time from EXIF ('2019:06:14 10:00:00') or the archive ('2019-06-14 10:00:00')."""
    s = str(text or "").strip()[:19]
    if len(s) < 19:
        return None
    try:
        return datetime.fromisoformat(s[:10].replace(":", "-") + "T" + s[11:])
    except ValueError:
        return None


class _Shot:
    def __init__(self, photo_id: int, phash: int, taken: datetime, in_archive: bool, path: Path | None):
        self.photo_id, self.phash, self.taken, self.in_archive, self.path = photo_id, phash, taken, in_archive, path


def _import_shots(conn: sqlite3.Connection, session_id: str) -> list[_Shot]:
    rows = conn.execute(
        f"SELECT photo_id, MIN(id) AS id, perceptual_hash, {SOURCE_COLUMNS} FROM ImportStaging "
        f"WHERE {_ACTIVE} AND step != 'failed' AND photo_id IS NOT NULL AND perceptual_hash IS NOT NULL "
        f"GROUP BY photo_id", (session_id,)).fetchall()
    shots = []
    for r in rows:
        taken = None
        for ev in conn.execute(
                "SELECT value FROM MetadataEvidence WHERE staging_id = ? AND origin = 'file' "
                "AND tag_name IN ('DateTimeOriginal', 'CreateDate') ORDER BY tag_name = 'DateTimeOriginal' DESC",
                (r["id"],)):
            taken = taken or _when(ev[0])
        if taken is not None:
            shots.append(_Shot(r["photo_id"], r["perceptual_hash"], taken, False, source_file(r)))
    return shots


def _archive_shots(conn: sqlite3.Connection, db: Database, near: list[_Shot], window: timedelta) -> list[_Shot]:
    years = sorted({str(d.year) for s in near for d in (s.taken - window, s.taken + window)})
    own = {s.photo_id for s in near}
    rows = conn.execute(
        f"SELECT photo_id, perceptual_hash, create_datetime, root_id, relative_path FROM UniquePhotos "
        f"WHERE perceptual_hash IS NOT NULL AND create_year IN ({','.join('?' * len(years))}) "
        f"ORDER BY photo_id, file_hash", years).fetchall()
    # Every revision's hash (CC-079): after Apply rotations the new file's pixels are turned or straightened,
    # while a copy arriving later is most often the photo as it was; the prior revision keeps that hash.
    shots: dict[tuple[int, int], _Shot] = {}
    for r in rows:
        taken = _when(r["create_datetime"])
        key = (r["photo_id"], r["perceptual_hash"])
        if r["photo_id"] in own or key in shots or taken is None:
            continue
        path = None
        if r["root_id"] is not None and r["relative_path"]:
            try:
                path = storage.resolve(db, r["root_id"], r["relative_path"])
            except ServiceError:
                path = None
        shots[key] = _Shot(r["photo_id"], r["perceptual_hash"], taken, True, path)
    return list(shots.values())


def _distances(base: int, others: np.ndarray) -> np.ndarray:
    xor = np.bitwise_xor(others, np.uint64(to_unsigned(base)))
    return np.unpackbits(xor.view(np.uint8).reshape(-1, 8), axis=1).sum(axis=1)


def _clusters(shots: list[_Shot], window: timedelta, threshold: int) -> list[list[_Shot]]:
    """Shots within the time window whose hashes differ by at most threshold bits, linked
    transitively; each group holds at least one photo of this import and two photos."""
    shots.sort(key=lambda s: (s.taken, s.photo_id))
    times = [s.taken for s in shots]
    hashes = np.array([to_unsigned(s.phash) for s in shots], dtype=np.uint64)
    parent = list(range(len(shots)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, s in enumerate(shots):
        end = bisect.bisect_right(times, s.taken + window)
        if end <= i + 1:
            continue
        close = np.nonzero(_distances(s.phash, hashes[i + 1:end]) <= threshold)[0]
        for j in (i + 1 + close).tolist():
            if not (s.in_archive and shots[j].in_archive):
                parent[root(j)] = root(i)
    groups: dict[int, dict[int, _Shot]] = {}
    for i, s in enumerate(shots):
        groups.setdefault(root(i), {}).setdefault(s.photo_id, s)      # a photo once, though it has two hashes
    return [list(g.values()) for g in groups.values() if len(g) > 1 and any(not s.in_archive for s in g.values())]


def _form_similar_groups(conn: sqlite3.Connection, db: Database, session_id: str) -> None:
    window_s, threshold = conn.execute(
        "SELECT similar_time_window, similar_threshold FROM DatabaseMetadata WHERE id = 1").fetchone()
    window = timedelta(seconds=window_s)
    own = _import_shots(conn, session_id)
    if not own:
        return
    now = utc_now()
    groups = _clusters(own + _archive_shots(conn, db, own, window), window, threshold)
    members = [s for g in groups for s in g]          # each photo's sharpness, side by side on the workers
    sharp = {s.photo_id: v or -1.0 for s, v in zip(members, workers.map(lambda s: sharpness(s.path), members))}
    for group in groups:
        pick = max(group, key=lambda s: (sharp[s.photo_id], not s.in_archive, -s.photo_id))
        gid = conn.execute("INSERT INTO SimilarGroups (kind, session_id, pick_photo_id, status, created_timestamp, "
                           "made_with) VALUES ('similar', ?, ?, 'open', ?, ?)",
                           (session_id, pick.photo_id, now, similar_log.made_with(conn))).lastrowid
        conn.executemany("INSERT INTO SimilarGroupMembers (group_id, photo_id, closeness_bits) VALUES (?, ?, ?)",
                         [(gid, s.photo_id, int(_distances(pick.phash, np.array([to_unsigned(s.phash)],
                                                                                 dtype=np.uint64))[0]))
                          for s in group])


def _similar_wanted(db: Database, session: sqlite3.Row) -> bool:
    on_import = db.query_one("SELECT similar_on_import FROM DatabaseMetadata WHERE id = 1")[0]
    return bool(session["review_before_archive"]) and bool(on_import) and features.is_on(db, "similar_photos")


# -- the step -------------------------------------------------------------------------------

def run(ctx: RequestContext, db: Database, session_id: SessionId, limit: int) -> StepProgress:
    session = require_session(db, session_id)
    count = f"SELECT COUNT(*) FROM ImportStaging WHERE {_ACTIVE} AND step "
    earlier = db.query_one(count + "IN ('found', 'read', 'filtered')", (session_id,))[0]
    waiting = db.query_one(count + "= 'hashed'", (session_id,))[0]
    if earlier or not waiting:
        return {"done": 0, "remaining": earlier + waiting, "failed": []}
    rows = db.query(f"SELECT id, source_path, file_hash, content_hash, file_size FROM ImportStaging "
                    f"WHERE {_ACTIVE} AND step = 'hashed' ORDER BY id LIMIT ?", (session_id, limit))
    similar = _similar_wanted(db, session)

    def write(conn: sqlite3.Connection) -> int:
        library = _exported.library_id(conn)
        for r in rows:
            _group_file(conn, session_id, r, library)
        left = conn.execute(count + "= 'hashed'", (session_id,)).fetchone()[0]
        if not left and similar:
            _form_similar_groups(conn, db, session_id)
        return left

    remaining = db.write(write)
    return {"done": len(rows), "remaining": remaining, "failed": []}
