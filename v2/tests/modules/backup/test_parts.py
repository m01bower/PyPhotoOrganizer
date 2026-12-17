"""The backup's parts on their own (D-45): history kept, deleted files' grace, the lineage verdict, a torn
pointer, a lost or damaged journal, the schema 4 upgrade, the service's status, folder choice, a separate
line, restoring one file, and the watcher's decisions."""
from __future__ import annotations

import errno
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.backup import _api, _identity, _journal, _layout, _prune, _run
from core.backup import jobs as backup_jobs
from core.backup import service as backup
from core.backup._fs import FS
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import _schema_sql, create_database, open_database
from core.shared import runtime
from tests.modules.backup.faults import FaultyFS, Invariants, flip_byte, manifest_of
from tests.modules.backup.library import ARCHIVE, VAULT, Lib, populate, sha


def _ref(sid: str, gen: int, made: datetime, full: bool = False) -> _layout.SnapshotRef:
    return _layout.SnapshotRef("main", sid, gen, Path(sid), {"made": made.strftime("%Y-%m-%dT%H:%M:%SZ")}, full)


def test_history_kept():
    now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
    snaps = []
    for i in range(0, 500):                          # one every 12 hours, newest first
        snaps.append(_ref(f"s{i}", 1000 - i, now - timedelta(hours=12 * i), full=(i == 300)))
    settings = {"keep_all_days": 7, "keep_daily_days": 30, "keep_monthly_months": 12}
    keep = _prune.keep_set(snaps, settings, now, "s5")
    assert "s0" in keep and "s5" in keep and "s300" in keep             # newest, pointer, newest fully checked
    assert {f"s{i}" for i in range(15)} <= keep                         # every one of the last 7 days
    days = {(now - timedelta(hours=12 * i)).date() for i in range(60) if f"s{i}" in keep}
    assert len(days) >= 30                                              # one a day for 30 days
    old = [s for s in snaps if s.snapshot_id in keep and now - _prune._made(s) > timedelta(days=31)]
    assert 6 <= len(old) <= 12                                          # one a month after that
    assert len(keep) < 70
    future = [_ref("f", 2000, now + timedelta(days=400))] + snaps
    assert "f" in _prune.keep_set(future, {**settings, "keep_all_days": 0, "keep_daily_days": 0,
                                           "keep_monthly_months": 0}, now, None)


def test_lineage_verdict():
    me = _identity.Identity("lib", 5, ["a", "b", "c"], "x")
    assert _identity.judge(me, None, 0) is None
    assert _identity.judge(me, "b", 2) is None
    assert _identity.judge(me, "z", 9) == "older_database"
    assert _identity.judge(me, "z", 5) == "different_database"


@pytest.fixture
def lib(tmp_path):
    lib = Lib(tmp_path / "laptop")
    populate(lib, 12)
    yield lib
    lib.close()


def test_torn_pointer_falls_back_to_the_newest_sealed_snapshot(lib, tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    root = server / _layout.FOLDER_NAME
    sid = _run.run(lib.env(server))["snapshot_id"]
    (root / "lines" / "main" / "latest.json").write_bytes(b'{"snapshot_id": "half')
    ref = _layout.find_latest(FS(), root)
    assert ref is not None and ref.snapshot_id == sid
    (root / "lines" / "main" / "snapshots" / f".incoming-x").mkdir()          # never a snapshot
    assert [s.snapshot_id for s in _layout.list_snapshots(FS(), root, "main")] == [sid]
    lib.import_photo()
    assert _run.run(lib.env(server))["outcome"] == "checked"                  # the pointer is written whole again
    assert _layout.read_pointer(FS(), root, "main") is not None


@pytest.mark.parametrize("how", ["lost", "damaged"])
def test_a_lost_or_damaged_journal_is_rebuilt_from_the_folder(lib, tmp_path, how):
    server = tmp_path / "server"
    server.mkdir()
    first = _run.run(lib.env(server))
    folder = lib.journal().folder
    lib._journal.close()
    lib._journal = None
    if how == "lost":
        shutil.rmtree(folder)
    else:
        (folder / "journal.db-wal").unlink(missing_ok=True)
        (folder / "journal.db").write_bytes(b"this is not a database" * 100)
    lib.journal().put("settings", {})
    result = _run.run(lib.env(server))
    assert result["outcome"] == "checked" and result["files_copied"] == 0          # nothing copied again
    assert result["verified"] >= first["files_copied"]                              # everything read back first
    if how == "damaged":
        assert list(folder.glob("journal.db.damaged-*"))
    Invariants(server / _layout.FOLDER_NAME).check()


def test_deleted_files_stay_through_the_vault_and_the_grace_period(lib, tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    root = server / _layout.FOLDER_NAME
    gone = lib.current(3)["file_hash"]
    clock = {"now": datetime(2026, 1, 1, tzinfo=timezone.utc)}

    def run() -> None:
        e = lib.env(server, keep_all_days=0, keep_daily_days=0, keep_monthly_months=0, deleted_grace_days=30)
        e.now = lambda: clock["now"]
        assert _run.run(e)["outcome"] in ("checked", "nothing_new")

    run()
    lib.delete(3)                                                   # into the vault: still backed up
    clock["now"] += timedelta(days=100)
    run()
    assert _layout.object_path(root, gone).exists()
    assert (VAULT, lib.db.query_one("SELECT relative_vault_path FROM DeletedFiles")[0]) in manifest_of(
        _layout.find_latest(FS(), root))
    lib.purge(3)                                                    # the vault is emptied
    for days in (1, 2, 3):
        lib.import_photo()
        clock["now"] += timedelta(days=1)
        run()
        assert _layout.object_path(root, gone).exists(), f"removed {days} days after the purge"
    for _ in range(2):
        lib.import_photo()
        clock["now"] += timedelta(days=20)
        run()
    assert not _layout.object_path(root, gone).exists()            # purged, 30 days on, two snapshots later
    Invariants(root).check()


def test_schema_3_database_gains_the_backup_columns(tmp_path):
    """A schema 3 database (DatabaseMetadata as version 3 has it, holding its row) is upgraded in place."""
    path = tmp_path / "old.db"
    create_database(path).close()
    schema = _schema_sql()
    start = schema.index("CREATE TABLE DatabaseMetadata (")
    table = schema[start:schema.index("\n);", start) + 3]
    cut = table.index("    -- the library's identity for its backup")
    v3 = table[:cut].rstrip().rstrip("-").rstrip()
    v3 = v3[:v3.rindex("--")].rstrip().rstrip(",") + "\n);"
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA foreign_keys = OFF")
    con.execute("ALTER TABLE DatabaseMetadata RENAME TO DatabaseMetadataNew")
    con.execute(v3)
    cols = [r[1] for r in con.execute("PRAGMA table_info(DatabaseMetadata)")]
    assert "library_id" not in cols and "scheduler_running_job_id" in cols
    con.execute(f"INSERT INTO DatabaseMetadata ({', '.join(cols)}) SELECT {', '.join(cols)} FROM DatabaseMetadataNew")
    con.execute("DROP TABLE DatabaseMetadataNew")
    con.execute("PRAGMA user_version = 3")
    con.execute("UPDATE DatabaseMetadata SET schema_version = 3")
    con.close()
    db = open_database(path)
    me = _identity.identity(db)
    assert (me.library_id, me.generation, me.lineage) == (None, 0, [])
    assert db.query_one("PRAGMA user_version")[0] == 4
    assert db.query_one("SELECT schema_version FROM DatabaseMetadata")[0] == 4
    db.close()


def test_lineage_keeps_the_newest_ids_only(lib):
    for _ in range(3):
        _identity.bump(lib.db, lambda g: f"id-{g}")
    assert _identity.identity(lib.db).lineage == ["id-1", "id-2", "id-3"]
    old = _identity.LINEAGE_KEEP
    try:
        _identity.LINEAGE_KEEP = 2
        _identity.bump(lib.db, lambda g: f"id-{g}")
    finally:
        _identity.LINEAGE_KEEP = old
    assert _identity.identity(lib.db).lineage == ["id-3", "id-4"] and _identity.identity(lib.db).generation == 4


# -- through the service, with the engine --------------------------------------------------------

@pytest.fixture
def engine(lib, ctx):
    runtime.start_engine(lib.db, standins=set())
    yield lib
    runtime.stop_engine()
    _api.FS_FACTORY = FS
    for j in list(_api._journals.values()):
        j.close()
    _api._journals.clear()


def _wait(ctx, job_id):  # type: ignore[no-untyped-def]
    assert runtime.jobs().wait(job_id, timeout=120) == "succeeded"
    return runtime.jobs().get_job(ctx, job_id)["result"]


def test_status_words_and_states(engine, ctx, tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    assert backup.get_backup_status(ctx)["state"] == "not_set_up"
    assert backup.set_backup_folder(ctx, str(server))["state"] == "never_run"
    estimate = backup.preview_backup(ctx)
    assert estimate["files_to_copy"] == len(engine.truth()) and estimate["words"].startswith("About")
    _wait(ctx, backup.start_backup_now(ctx))
    s = backup.get_backup_status(ctx)
    assert s["state"] == "ok" and s["words"].endswith("· everything checked") and not s["remind"]
    assert s["files"] == len(engine.truth()) and s["full_check_due"]
    # Away from home: the folder cannot be reached.
    server.rename(tmp_path / "unmounted")
    s = backup.get_backup_status(ctx)
    assert s["state"] == "unreachable" and "cannot be reached" in s["words"]
    assert _wait(ctx, backup.start_backup_now(ctx))["outcome"] == "unreachable"
    (tmp_path / "unmounted").rename(server)
    # Old: the reminder.
    pub = _api.journal().get("published")
    for v in pub.values():
        v["made"] = (datetime.now(timezone.utc) - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _api.journal().put("published", pub)
    s = backup.get_backup_status(ctx)
    assert s["remind"] and s["days_since_good"] == 5 and any(p["kind"] == "backup_old" for p in s["problems"])
    assert s["state"] == "problem"


def test_choosing_the_folder(engine, ctx, tmp_path):
    archive = engine.dirs[ARCHIVE]
    with pytest.raises(ServiceError) as e:
        backup.set_backup_folder(ctx, str(archive / "2001"))
    assert e.value.code is ErrorCode.INVALID_INPUT
    other = Lib(tmp_path / "other", seed=5, name="other.db")
    server = tmp_path / "server"
    server.mkdir()
    _run.run(other.env(server))                                     # another library's backup is there
    other.close()
    with pytest.raises(ServiceError) as e:
        backup.set_backup_folder(ctx, str(server))
    assert e.value.code is ErrorCode.CONFLICT and e.value.details["reason"] == "other_library"
    unsafe = tmp_path / "unsafe"
    unsafe.mkdir()

    class LyingShare(FaultyFS):
        def __init__(self) -> None:
            super().__init__(unsafe)
            self.rename_noop = True
    _api.FS_FACTORY = LyingShare
    with pytest.raises(ServiceError) as e:
        backup.set_backup_folder(ctx, str(unsafe))
    assert e.value.code is ErrorCode.PRECONDITION_FAILED and e.value.details["reason"] == "folder_unsafe"
    _api.FS_FACTORY = FS
    assert backup.get_backup_settings(ctx)["folder"] is None


def test_a_separate_line_after_an_older_database(engine, ctx, tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    backup.set_backup_folder(ctx, str(server))
    _wait(ctx, backup.start_backup_now(ctx))
    # Make the backup newer than this database: another snapshot of the line this database never made.
    root = server / _layout.FOLDER_NAME
    latest = _layout.find_latest(FS(), root)
    fake = latest.folder.with_name(latest.snapshot_id.replace("-g1-", "-g9-")[:-8] + "abcdef12")
    shutil.copytree(latest.folder, fake)
    checked = {**latest.checked, "snapshot_id": fake.name, "generation": 9}
    (fake / "CHECKED.json").write_bytes(_layout.sealed(checked))
    out = _wait(ctx, backup.start_backup_now(ctx))
    assert out["outcome"] == "refused"
    s = backup.get_backup_status(ctx)
    assert s["state"] == "refused" and s["refusal"]["kind"] == "older_database" and s["refusal"]["can_start_new_line"]
    s = backup.create_backup_line(ctx)
    assert s["refusal"] is None and s["line"].startswith("line-")
    assert _wait(ctx, backup.start_backup_now(ctx))["outcome"] == "checked"
    snaps = backup.list_backup_snapshots(ctx)["items"]
    assert {x["line"] for x in snaps} == {"main", s["line"]} and fake.exists()


def test_restore_one_damaged_file_through_the_service(engine, ctx, tmp_path, monkeypatch):
    server = tmp_path / "server"
    server.mkdir()
    backup.set_backup_folder(ctx, str(server))
    _wait(ctx, backup.start_backup_now(ctx))
    cur = engine.current(2)
    path = engine.path(ARCHIVE, cur["relative_path"])
    flip_byte(path)
    monkeypatch.setattr(_run, "SPOT_MIN", 10_000)
    engine.import_photo()
    _wait(ctx, backup.start_backup_now(ctx))
    _wait(ctx, backup.start_backup_check(ctx))
    problem = next(p for p in backup.get_backup_status(ctx)["problems"] if p["kind"] == "damaged_here")
    assert problem["can_restore_file"] and problem["relative_path"] == cur["relative_path"]
    out = backup.restore_file_from_backup(ctx, problem["root_id"], problem["relative_path"])
    assert sha(path.read_bytes()) == cur["file_hash"] and out["damaged_copy"]
    assert (engine.dirs[ARCHIVE] / out["damaged_copy"]).exists()
    assert not [p for p in backup.get_backup_status(ctx)["problems"] if p["kind"] == "damaged_here"]
    with pytest.raises(ServiceError) as e:
        backup.restore_file_from_backup(ctx, problem["root_id"], problem["relative_path"])
    assert e.value.code is ErrorCode.CONFLICT


def test_the_watcher_decides(engine, ctx, tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    assert backup_jobs.due() is None                                 # no folder
    backup.set_backup_folder(ctx, str(server))
    assert backup_jobs.due() == "backup"
    job = backup_jobs.tick()
    _wait(ctx, job)
    assert backup_jobs.due() == "check"                              # backed up, never fully checked
    _wait(ctx, backup_jobs.tick())
    assert backup_jobs.due() is None
    backup.set_backup_settings(ctx, {"automatic": False})
    j = _api.journal()
    with j.tx() as c:
        c.execute("UPDATE runs SET finished = '2000-01-01T00:00:00Z'")
    assert backup_jobs.due() is None
    backup.set_backup_settings(ctx, {"automatic": True})
    assert backup_jobs.due() == "backup"


def test_journal_settings_defaults(tmp_path):
    j = _journal.Journal(tmp_path / "j")
    assert j.settings() == _journal.DEFAULTS
    j.close()


def test_errno_words():
    from core.backup._safe import target_error
    assert target_error(OSError(errno.ENOSPC, "x"), "f").kind == "full"
    assert target_error(OSError(errno.EROFS, "x"), "f").kind == "read_only"
    assert target_error(OSError(errno.ENOTCONN, "x"), "f").kind == "gone"
    assert target_error(OSError(errno.EIO, "x"), "f").kind == "failed"
