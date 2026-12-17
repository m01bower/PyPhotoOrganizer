"""The migration job: preview, start, and the work in resumable steps.

What: start_migration checks the old database and the target, copies the old
database into a snapshot beside the PyPhotoOrganizer 3.0 database, and submits a
"migration" job. The job works in steps, saving a checkpoint after each batch:
  prepare    empty the target (a rerun starts from scratch), settings, storage roots
  photo_ids  one photo ID per revision chain
  tables     every table copied in batches, keeping today's row IDs
  derived    PhotoFields, PhotoFolders and the no-date issue for each photo
  check      row counts, the files, the report
  archive    every archive file read, as 3.0's import reads it (_archive_read, CC-014)
Why: a migration of a large archive must survive a pause or a restart and be
repeatable; every row of today's database must end up migrated, deliberately
not copied, or failed with a reason (Spec 3, Schema and migration guarantee).
Outcome: the version 2 database filled; the old database and the archive
files untouched (only read); a report in the job and a text report file.

Rows keep today's rowid, so a resumed table first removes what the
interrupted batch may have written past the checkpoint and carries on.
Foreign keys are off on the job's connection while it copies, so a row whose
parent today's app already lost (an import session cleaned up by retention,
for example) is still copied; the check step lists such references.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import BATCH_SIZE, utc_now
from core.migration import _archive_read, _chains, _old, _plan, _queries, _report, _rows
from core.migration._plan import Source
from core.shared import audit_route, features, runtime, storage
from core.shared.jobs import JobHandle

JOB_TYPE = "migration"
ACTIVE = ("queued", "running", "paused", "cancelling", "interrupted")
KEEP_TABLES = {"Jobs", "ChangeLog", "DatabaseMetadata", "People", "sqlite_sequence"}
"""Not emptied by a rerun: the job records, the change audit, the settings row (updated) and the people (CC-004)."""


def _v2_path() -> Path:
    return Path(runtime.db().path)


# --- preview and start -----------------------------------------------------------------------

def _snapshot_and_check(old_database: Any, folder: Path) -> dict[str, Any]:
    """Copy the old database into folder and check it (the MigrationCheck)."""
    old = _old.check_place(old_database)
    _old.take_snapshot(old, folder)
    snap = _old.open_snapshot(folder)
    try:
        return _old.check(snap, old.name)
    finally:
        snap.close()


def preview(ctx: RequestContext, old_database: Any) -> dict[str, Any]:
    folder = _old.work_folder(_v2_path(), "preview-" + uuid.uuid4().hex)
    try:
        return _snapshot_and_check(old_database, folder)
    finally:
        _old.remove_folder(folder)


def _check_target() -> None:
    """CONFLICT while a migration runs, or when the target holds photos that did not come from one."""
    db = runtime.db()
    running = db.query_one(f"SELECT id FROM Jobs WHERE type = ? AND state IN ({','.join('?' * len(ACTIVE))})",
                           (JOB_TYPE, *ACTIVE))
    if running is not None:
        raise ServiceError(ErrorCode.CONFLICT, "a migration is already running", {"job_id": running[0]})
    migrated = db.query_one("SELECT 1 FROM Jobs WHERE type = ?", (JOB_TYPE,)) is not None
    if migrated:
        if db.query_one("SELECT 1 FROM ImportSession WHERE job_id IS NOT NULL") is not None:
            raise ServiceError(ErrorCode.CONFLICT, "photos were imported after the migration; a new migration "
                               "would remove them. Migrate into a new, empty database instead", {})
    elif any(db.query_one(f"SELECT 1 FROM {t} LIMIT 1") for t in ("PhotoIds", "UniquePhotos", "ImportSession",
                                                                   "Albums")):
        raise ServiceError(ErrorCode.CONFLICT, "this 3.0 database already holds photos; migrate into a "
                           "new, empty database", {})


def start(ctx: RequestContext, old_database: Any) -> int:
    token = uuid.uuid4().hex
    folder = _old.work_folder(_v2_path(), token)
    try:
        check = _snapshot_and_check(old_database, folder)
        if check["blockers"]:
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, "the old database has unfinished work",
                               {"tables": [b["table"] for b in check["blockers"]]})
        _check_target()
        return runtime.jobs().submit(ctx, JOB_TYPE, {"name": check["old_database_name"], "token": token})
    except BaseException:
        _old.remove_folder(folder)
        raise


# --- the job ---------------------------------------------------------------------------------

class Run:
    """One migration job's state while it works."""

    def __init__(self, h: JobHandle):
        self.h = h
        self.db = runtime.db()
        self.folder = _old.work_folder(_v2_path(), h.params["token"])
        self.cp: dict[str, Any] = h.checkpoint or {"step": "prepare", "table": 0, "after": 0, "tables": {},
                                                   "roots": None, "done": 0}
        self.snap = _old.open_snapshot(self.folder)
        self.notes = _report.Notes(self.folder)
        self.total = sum(self.snap.count(s) for s in self.copy_sources())

    # checkpoints ----------------------------------------------------------------------------
    def save(self, **changes: Any) -> None:
        self.cp.update(changes)
        self.h.save_checkpoint(self.cp)

    def stopped(self) -> bool:
        return self.h.should_stop()

    # step: prepare ------------------------------------------------------------------------------
    def prepare(self) -> None:
        main = self.snap.main
        meta_cols = _old.columns(main, "DatabaseMetadata")
        meta = main.execute("SELECT * FROM DatabaseMetadata WHERE id = 1").fetchone()
        meta = dict(meta) if meta is not None else {}
        machine, now = storage.machine_id(), utc_now()
        roots: dict[str, Any] = {"kinds": {}, "locations": {}, "sources": {}, "albums": {}}
        by_path: dict[tuple[str, str], int] = {}

        def root(conn: sqlite3.Connection, kind: str, name: str, path: str, position: int | None = None) -> int:
            key = (kind, _rows.norm(path))
            if key not in by_path:
                rid = int(conn.execute(
                    "INSERT INTO StorageRoots (kind, name, position, fill_limit_pct, status, created_timestamp) "
                    "VALUES (?, ?, ?, ?, 'active', ?)",
                    (kind, name, position, 90 if kind in ("archive", "video") else None, now)).lastrowid)
                conn.execute("INSERT INTO RootLocations (root_id, machine_id, path, verified_timestamp) "
                             "VALUES (?, ?, ?, NULL)", (rid, machine, path))
                by_path[key] = rid
                roots["locations"][str(rid)] = path
            return by_path[key]

        def write(conn: sqlite3.Connection) -> None:
            for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
                if t not in KEEP_TABLES:
                    conn.execute(f'DELETE FROM "{t}"')
            # emptied tables count from 1 again, so a rerun gives the same storage root and row IDs
            conn.execute(f"DELETE FROM sqlite_sequence WHERE name NOT IN ({','.join('?' * len(KEEP_TABLES))})",
                         tuple(KEEP_TABLES))
            for col, kind, name in _plan.LOCATION_ROOTS:
                if meta.get(col):
                    roots["kinds"][kind] = root(conn, kind, name, meta[col], 1 if kind in ("archive", "video") else None)
            if "SourceDirectories" in self._tables():
                for r in main.execute("SELECT id, path FROM SourceDirectories ORDER BY id"):
                    roots["sources"][str(r["id"])] = root(conn, "source", _name(r["path"]), r["path"])
            if "Albums" in self._tables():
                for r in main.execute("SELECT id, album_name, storage_location FROM Albums ORDER BY id"):
                    if r["storage_location"]:
                        roots["albums"][str(r["id"])] = root(conn, "album", _name(r["storage_location"]),
                                                             r["storage_location"])
            self._settings(conn, meta, meta_cols)
        self.db.write(write)
        if not meta:
            self.notes.add("DatabaseMetadata", 0, "today's database has no settings row; 3.0 defaults kept")
        self.save(step="photo_ids", roots=roots)

    def _tables(self) -> set[str]:
        return {s.table for s in self.snap.sources if s.db == "main"}

    def _settings(self, conn: sqlite3.Connection, meta: dict[str, Any], meta_cols: list[str]) -> None:
        v2_cols = {r[1] for r in conn.execute("PRAGMA table_info(DatabaseMetadata)")}
        dropped = _plan.DROPPED["DatabaseMetadata"]
        values = {c: meta[c] for c in meta_cols if c in v2_cols and c not in dropped and c != "id" and c in meta}
        values.update(  # after migration: every feature but Review before archive, today's behaviour
            enabled_features=json.dumps([f for f in features.ALL_FEATURES if f != "review_before_archive"]),
            auto_approve_level=5, new_album_export_default=1, album_copies_mode="snapshot",
            videos_on_own_disks=1 if meta.get("separate_video_archive") and meta.get("video_archive_location") else 0)
        sets = ", ".join(f'"{c}" = ?' for c in values)
        conn.execute(f"UPDATE DatabaseMetadata SET {sets} WHERE id = 1", tuple(values.values()))

    # step: photo IDs ----------------------------------------------------------------------------
    def photo_ids(self) -> None:
        links = _chains.load_links(self.snap.main)
        _, starts, odd = _chains.chain_roots(links)
        now = utc_now()

        def write(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM PhotoIds")
            conn.executemany("INSERT INTO PhotoIds (photo_id, first_hash, created_timestamp) VALUES (?, ?, ?)",
                             [(i + 1, h, now) for i, h in enumerate(starts)])
        self.db.write(write)
        for h in odd:
            self.notes.add("UniquePhotos", links[h][0], f"revised_photo of {h} points at a version that is not "
                           "there (or loops); it starts its own photo")
        self.save(step="tables", table=0, after=0)

    def context(self) -> _rows.Context:
        roots = self.cp["roots"]
        main = self.snap.main
        links = _chains.load_links(main)
        root_of, starts, _ = _chains.chain_roots(links)
        pid = {h: i + 1 for i, h in enumerate(starts)}
        renamed = {}
        for table, col in _plan.UNIQUE_NAMES.items():
            if table in self._tables():
                rows = [(r[0], r[1]) for r in main.execute(f"SELECT rowid, {col} FROM {table} ORDER BY rowid")]
                renamed[table] = _rows.unique_names(rows)
        parents: dict[int, int] = {}
        if "SourceDirectorySubAlbums" in self._tables():
            parents = {r[0]: r[1] for r in main.execute(
                "SELECT sub_album_id, parent_album_id FROM SourceDirectorySubAlbums ORDER BY id")}
        sessions: dict[str, str] = {}
        if {"FileProcessingLog", "ImportSession"} <= self._tables():
            for r in main.execute("SELECT f.file_hash, f.session_id FROM FileProcessingLog f JOIN ImportSession s "
                                  "ON s.session_id = f.session_id WHERE f.operation IN ('copy', 'move') "
                                  "AND f.file_hash IS NOT NULL ORDER BY f.id DESC"):
                sessions[r[0]] = r[1]          # the earliest one wins
        photo_root = {r[0]: r[1] for r in self.db.query("SELECT file_hash, root_id FROM UniquePhotos")}
        return _rows.Context(
            kinds=roots["kinds"], locations={int(k): v for k, v in roots["locations"].items()},
            source_roots={int(k): v for k, v in roots["sources"].items()},
            album_roots={int(k): v for k, v in roots["albums"].items()}, album_parent=parents, renamed=renamed,
            photo_id={h: pid[root_of[h]] for h in links}, session_of=sessions, photo_root=photo_root)

    # step: tables -------------------------------------------------------------------------------
    def copy_sources(self) -> list[Source]:
        order = {t: i for i, t in enumerate(_plan.ORDER)}
        todo = [s for s in self.snap.sources if s.action in ("copy", "copy_with_photo_ids", "convert_paths")
                and s.table != "DatabaseMetadata"]
        return sorted(todo, key=lambda s: (order.get(s.table, len(order)), s.name))

    def tables(self) -> None:
        sources = self.copy_sources()
        cx = self.context()
        while self.cp["table"] < len(sources):
            src = sources[self.cp["table"]]
            if src.table == "UnreliableDates" or src.table == "DeletedFiles":
                cx.photo_root = {r[0]: r[1] for r in self.db.query("SELECT file_hash, root_id FROM UniquePhotos")}
            if not self.copy_table(src, cx):
                return
            self.save(table=self.cp["table"] + 1, after=0)
        self.save(step="derived", after=0)

    def copy_table(self, src: Source, cx: _rows.Context) -> bool:
        """Copy one table from the checkpoint on. False when asked to stop."""
        conn_old = self.snap.conn(src)
        v2 = self.db.connection()
        v2_cols = [r[1] for r in v2.execute(f'PRAGMA table_info("{src.table}")')]
        int_pk = any(r[5] == 1 and r[2].upper() == "INTEGER" for r in v2.execute(f'PRAGMA table_info("{src.table}")'))
        old_cols = _old.columns(conn_old, src.table)
        dropped = _plan.DROPPED.get(src.table, {})
        keep = [c for c in old_cols if c in v2_cols and c not in dropped]
        stats = self.cp["tables"].setdefault(src.name, {"migrated": 0, "failed": 0, "action": src.action})
        after = self.cp["after"]
        self.db.write(lambda c: c.execute(f'DELETE FROM "{src.table}" WHERE rowid > ?', (after,)))
        self.notes.forget(src.name, after)
        while True:
            rows = conn_old.execute(f'SELECT rowid AS _rowid_, * FROM "{src.table}" WHERE rowid > ? '
                                    f"ORDER BY rowid LIMIT ?", (after, BATCH_SIZE * 5)).fetchall()
            if not rows:
                return True
            batch = [dict(r) for r in rows]
            migrated, failed = self.db.write(lambda c: self._insert(c, src, batch, keep, int_pk, cx))
            stats["migrated"] += migrated
            stats["failed"] += failed
            after = batch[-1]["_rowid_"]
            self.save(after=after, done=self.cp["done"] + len(batch))
            self.h.progress(self.cp["done"], self.total, f"Copying {src.name}")
            if self.stopped():
                return False

    def _insert(self, conn: sqlite3.Connection, src: Source, batch: list[dict[str, Any]], keep: list[str],
                int_pk: bool, cx: _rows.Context) -> tuple[int, int]:
        migrated = failed = 0
        for row in batch:
            rowid = row["_rowid_"]
            try:
                values, notes = _rows.transform(src.table, row, keep, cx)
                if not int_pk:
                    values["rowid"] = rowid
                cols = ", ".join(f'"{c}"' for c in values)
                conn.execute(f'INSERT INTO "{src.table}" ({cols}) VALUES ({", ".join("?" * len(values))})',
                             tuple(values.values()))
            except (sqlite3.IntegrityError, sqlite3.InterfaceError) as exc:
                failed += 1
                self.notes.fail(src.name, rowid, _report.row_key(row), str(exc))
                continue
            migrated += 1
            for note in notes:
                self.notes.add(src.name, rowid, note, _report.row_key(row))
        return migrated, failed

    # step: derived ------------------------------------------------------------------------------
    def derived(self) -> None:
        """2.x saved searches as smart albums (first), then PhotoFields (kind and taken date), the original folder
        and the no-date issue, per photo."""
        after = self.cp["after"]
        if after == 0:
            self.searches()
        for t in ("PhotoFields", "PhotoFolders", "PhotoIssues"):
            self.db.write(lambda c, t=t: c.execute(f"DELETE FROM {t} WHERE photo_id > ?", (after,)))
        while True:
            ids = [r[0] for r in self.db.query("SELECT photo_id FROM PhotoIds WHERE photo_id > ? ORDER BY photo_id "
                                               "LIMIT ?", (after, BATCH_SIZE * 5))]
            if not ids:
                break
            self.db.write(lambda c: _write_derived(c, ids))
            after = ids[-1]
            self.save(after=after)
            if self.stopped():
                return
        self.save(step="check", after=0)

    def searches(self) -> None:
        """Each 2.x saved search 3.0 can read becomes a top-level smart album that owns its rules, named as the
        schema 3 upgrade names them (CC-020: "<name> (smart)" when taken), last at the top level, Write as tags
        off; 2.x's own built-in searches and the ones that cannot be converted are listed with the reason.
        Repeatable: the migration makes no other smart album, so they are removed first."""
        import core.filters.service as filters
        if "SavedQueries" not in self._tables():
            return
        archive = [self.cp["roots"]["locations"][str(rid)] for kind, rid in self.cp["roots"]["kinds"].items()
                   if kind in ("archive", "video")]
        rows = [dict(r) for r in self.snap.main.execute("SELECT rowid AS _rowid_, * FROM SavedQueries ORDER BY rowid")]
        self.db.write(lambda c: c.execute("DELETE FROM Albums WHERE membership = 'filter'"))
        self.notes.forget("SavedQueries", 0)
        taken = {r[0].lower() for r in self.db.query("SELECT album_name FROM Albums")}
        order = self.db.query_one("SELECT COALESCE(MAX(sort_order), -1) FROM Albums WHERE parent_id IS NULL")[0]
        made: list[tuple[str, str, str]] = []
        for row in rows:
            key = f"search {row['name']!r}"
            if _queries.builtin(row):
                self.notes.add("SavedQueries", row["_rowid_"], "a search 2.x made itself; 3.0 has its own", key)
                continue
            rules, why = _queries.convert(row.get("query_json"), archive)
            if rules is not None:
                try:
                    filters.preview_filter(self.h.ctx, rules)      # checked as 3.0 checks any rules
                except ServiceError as exc:
                    rules, why = None, f"3.0 refused its rules ({exc.message})"
            if rules is None:
                self.notes.add("SavedQueries", row["_rowid_"], f"not converted: {why}", key)
                continue
            name = _queries.smart_name(row["name"], taken)
            taken.add(name.lower())
            made.append((name, json.dumps(rules), row.get("created_date") or utc_now()))   # when it was saved
            self.notes.add("SavedQueries", row["_rowid_"], f"became the smart album {name!r}", key)
        self.db.write(lambda c: c.executemany(
            "INSERT INTO Albums (album_name, created_timestamp, parent_id, owner_id, membership, rules_json, "
            "write_tags, sort_order) VALUES (?, ?, NULL, 1, 'filter', ?, 0, ?)",
            [(name, created, rules, order + 1 + i) for i, (name, rules, created) in enumerate(made)]))

    # step: check --------------------------------------------------------------------------------
    def check(self) -> dict[str, Any]:
        report = _report.build(self)
        changes = {"migrated": report["totals"]["migrated"], "failed": report["totals"]["failed"],
                   "old_database_name": self.h.params["name"]}
        self.db.write(lambda c: audit_route.record_change(self.h.ctx, c, "job", self.h.job_id, "migration",
                                                          None, changes))
        return report


def _name(path: str) -> str:
    return _rows.norm(path).rsplit("/", 1)[-1] or path


def _write_derived(conn: sqlite3.Connection, ids: list[int]) -> None:
    now = utc_now()
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT u.photo_id, u.file_hash, u.file_name, u.relative_path, u.storage_type, u.create_datetime, "
        f"u.source_path, u.import_session_id, u.revised_photo, u.revision_timestamp FROM UniquePhotos u "
        f"WHERE u.photo_id IN ({marks}) ORDER BY u.photo_id, u.rowid", ids).fetchall()
    by_photo: dict[int, list[Any]] = {}
    for r in rows:
        by_photo.setdefault(r["photo_id"], []).append(r)
    for pid, versions in by_photo.items():
        revised = {v["revised_photo"] for v in versions}
        current = [v for v in versions if v["file_hash"] not in revised] or versions
        cur = max(current, key=lambda v: v["revision_timestamp"] or "")
        first = next((v for v in versions if v["revised_photo"] is None), versions[0])
        taken, _ = _rows.taken_local(cur["create_datetime"])
        conn.execute("INSERT INTO PhotoFields (photo_id, media_kind, taken_local) VALUES (?, ?, ?)",
                     (pid, _rows.media_kind(cur["relative_path"] or cur["file_name"], cur["storage_type"]), taken))
        if taken is None:
            conn.execute("INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) "
                         "VALUES (?, 'no_date', 'migrated from 2.x without a date', ?)", (pid, now))
        source = first["source_path"]
        if source:
            folder = _rows.norm(source).rpartition("/")[0] or "/"
            conn.execute("INSERT INTO PhotoFolders (photo_id, folder_path, is_original, import_session_id, "
                         "added_timestamp) VALUES (?, ?, 1, ?, ?)", (pid, folder, first["import_session_id"], now))


def run(h: JobHandle) -> dict[str, Any] | None:
    """The job handler: the copy, then reading the archive's files (CC-014), each resumable."""
    if (h.checkpoint or {}).get("step") != _archive_read.STEP:
        report = _copy(h)
        if report is None:
            return None
        h.save_checkpoint({"step": _archive_read.STEP, "report": report})
        _old.remove_folder(_old.work_folder(_v2_path(), h.params["token"]))   # only now: a resume no longer needs it
    return _archive_read.run(h)


def _copy(h: JobHandle) -> dict[str, Any] | None:
    """Copy and check. Foreign keys are off on this thread's connection meanwhile (see the module notes).
    The snapshot stays until run() has saved the checkpoint that no longer needs it."""
    conn = runtime.db().connection()
    conn.execute("PRAGMA foreign_keys = OFF")
    r: Run | None = None
    try:
        r = Run(h)
        steps = {"prepare": r.prepare, "photo_ids": r.photo_ids, "tables": r.tables, "derived": r.derived}
        while r.cp["step"] in steps:
            steps[r.cp["step"]]()
            if r.stopped():
                r.snap.close()
                if _state(h.job_id) == "cancelling":
                    _old.remove_folder(r.folder)
                return None
        report = r.check()
        r.snap.close()
        return report
    except BaseException:
        if r is not None:
            r.snap.close()
        _old.remove_folder(_old.work_folder(_v2_path(), h.params["token"]))
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _state(job_id: int) -> str:
    row = runtime.db().query_one("SELECT state FROM Jobs WHERE id = ?", (job_id,))
    return row[0] if row else "missing"
