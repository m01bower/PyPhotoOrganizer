"""The safety copy before a schema upgrade: made and checked first, the upgrade refused when it cannot be
made, the newest three kept, none for a current or new database, and a copy killed half way is redone."""
from __future__ import annotations

import errno
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.db import SCHEMA_VERSION, create_database, open_database
from core.db import safety_copy

from tests.db.test_upgrade_v4 import BACKUP_COLUMNS, NEW, _as_schema_3, _as_schema_4, _at

V2 = Path(__file__).resolve().parents[2]
PHOTOS = 500


def _library_at_3(path: Path) -> None:
    """A schema 3 database holding some rows (People rows stand in for a library's data)."""
    _as_schema_3(path)
    con = sqlite3.connect(path)
    con.executemany("INSERT INTO People (name, is_operator, created_timestamp) VALUES (?, 0, '2026-01-01T00:00:00Z')",
                    [(f"person {i}",) for i in range(PHOTOS)])
    con.commit()
    con.close()


def _rows(path: Path) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT COUNT(*) FROM People").fetchone()[0]
    finally:
        con.close()


def test_an_upgrade_from_3_makes_a_checked_copy_first(tmp_path, capfd):
    path = tmp_path / "library.db"
    _library_at_3(path)
    open_database(path).close()
    [copy] = safety_copy.copies(path)
    assert copy.name.startswith(f"library.before-schema-{SCHEMA_VERSION}-")
    assert _at(path)[:2] == (SCHEMA_VERSION, SCHEMA_VERSION)
    con = sqlite3.connect(copy)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 3
    assert con.execute("SELECT schema_version FROM DatabaseMetadata").fetchone()[0] == 3
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"     # one file, nothing beside it
    con.close()
    assert _rows(copy) == _rows(path) == PHOTOS + 1
    assert not [p for p in tmp_path.iterdir() if safety_copy.PARTIAL in p.name]
    assert str(copy) in capfd.readouterr().err                               # the engine log names it


def _columns(path: Path) -> set[str]:
    con = sqlite3.connect(path)
    try:
        return {r[1] for r in con.execute("PRAGMA table_info(DatabaseMetadata)")}
    finally:
        con.close()


def test_schema_3_gets_one_checked_copy_then_both_steps_to_5(tmp_path):
    """3 to 4 (the indexes, CC-045) and 4 to 5 (the backup columns, CC-030) in one start, behind one copy of
    the schema 3 database made and checked before either step."""
    path = tmp_path / "library.db"
    _library_at_3(path)
    assert _at(path) == (3, 3, set()) and not BACKUP_COLUMNS & _columns(path)
    from core.db import connection
    seen = []
    step_3, step_4 = connection._UPGRADES[3], connection._UPGRADES[4]
    connection._UPGRADES[3] = lambda conn: seen.append((3, len(safety_copy.copies(path)))) or step_3(conn)
    connection._UPGRADES[4] = lambda conn: seen.append((4, len(safety_copy.copies(path)))) or step_4(conn)
    try:
        db = open_database(path)
    finally:
        connection._UPGRADES[3], connection._UPGRADES[4] = step_3, step_4
    assert db.query_one("SELECT library_id, library_generation, backup_lineage FROM DatabaseMetadata")[:] == (
        None, 0, "[]")
    db.close()
    assert seen == [(3, 1), (4, 1)]                                     # one copy, there before the first step
    assert _at(path) == (SCHEMA_VERSION, SCHEMA_VERSION, NEW) and BACKUP_COLUMNS <= _columns(path)
    [copy] = safety_copy.copies(path)
    assert copy.name.startswith(f"library.before-schema-{SCHEMA_VERSION}-")
    assert _at(copy) == (3, 3, set()) and not BACKUP_COLUMNS & _columns(copy)   # the copy is the schema 3 one
    con = sqlite3.connect(copy)
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()
    assert _rows(copy) == _rows(path) == PHOTOS + 1
    open_database(path).close()                                          # current now: no second copy
    assert len(safety_copy.copies(path)) == 1


def test_schema_4_gets_a_checked_copy_then_the_backup_columns(tmp_path):
    path = tmp_path / "library.db"
    _as_schema_4(path)
    open_database(path).close()
    [copy] = safety_copy.copies(path)
    assert _at(copy) == (4, 4, NEW) and not BACKUP_COLUMNS & _columns(copy)
    assert _at(path) == (SCHEMA_VERSION, SCHEMA_VERSION, NEW) and BACKUP_COLUMNS <= _columns(path)


def test_the_copy_is_made_before_any_upgrade_step(tmp_path, monkeypatch):
    path = tmp_path / "library.db"
    _library_at_3(path)
    from core.db import connection
    seen = []
    monkeypatch.setitem(connection._UPGRADES, 3, lambda conn: seen.append(len(safety_copy.copies(path))) or
                        conn.execute("PRAGMA user_version = 4"))
    open_database(path).close()
    assert seen == [1]


def test_a_copy_that_fails_leaves_the_database_at_3(tmp_path, monkeypatch):
    path = tmp_path / "library.db"
    _library_at_3(path)

    def disk_full(fd):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    monkeypatch.setattr(safety_copy.os, "fsync", disk_full)
    with pytest.raises(ServiceError) as caught:
        open_database(path)
    assert caught.value.code == ErrorCode.EXTERNAL_FAILED
    assert caught.value.message == ("Your library needs a small update, but a safety copy could not be made first "
                                    "(No space left on device). Free some space and start again.")
    assert _at(path) == (3, 3, set())
    assert _rows(path) == PHOTOS + 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["library.db"]     # no half copy left


def test_too_little_free_space_is_refused_before_copying(tmp_path, monkeypatch):
    path = tmp_path / "library.db"
    _library_at_3(path)
    monkeypatch.setattr(safety_copy.shutil, "disk_usage", lambda p: type("U", (), {"free": 10})())
    with pytest.raises(ServiceError, match="not enough free disk space"):
        open_database(path)
    assert _at(path)[:2] == (3, 3)
    assert safety_copy.copies(path) == []


def test_only_the_newest_three_copies_are_kept(tmp_path):
    path = tmp_path / "library.db"
    _library_at_3(path)
    old = [tmp_path / f"library.before-schema-{v}-2025010{d}T000000Z.db" for v, d in ((2, 1), (3, 2), (4, 3))]
    for p in old:
        p.write_bytes(b"older copy")
    other = tmp_path / "other.before-schema-4-20250101T000000Z.db"       # another database's copy
    other.write_bytes(b"not ours")
    open_database(path).close()
    kept = safety_copy.copies(path)
    assert len(kept) == 3
    assert kept[:2] == old[1:]
    assert not old[0].exists()
    assert other.exists()


def test_old_copies_stay_when_the_new_one_fails(tmp_path, monkeypatch):
    path = tmp_path / "library.db"
    _library_at_3(path)
    old = [tmp_path / f"library.before-schema-4-2025010{d}T000000Z.db" for d in (1, 2, 3)]
    for p in old:
        p.write_bytes(b"older copy")
    monkeypatch.setattr(safety_copy, "_check", lambda copy, v: (_ for _ in ()).throw(
        safety_copy.CopyFailed("the copy did not pass its check: broken")))
    with pytest.raises(ServiceError, match="did not pass its check"):
        open_database(path)
    assert safety_copy.copies(path) == old


def test_no_copy_when_already_current(tmp_path):
    path = tmp_path / "library.db"
    create_database(path).close()                                          # a new database: no copy
    assert safety_copy.copies(path) == []
    open_database(path).close()                                            # already current: no copy
    assert safety_copy.copies(path) == []
    assert sorted(p.name for p in tmp_path.iterdir() if not p.name.endswith(("-wal", "-shm"))) == ["library.db"]


KILLED = """
import os, signal, sys
sys.path.insert(0, sys.argv[1])
from core.db import open_database, safety_copy
safety_copy.PAGES_PER_STEP = 1
safety_copy.REPORT_EVERY_S = 0
def die_on_progress(text):
    if text.startswith("progress:"):
        os.kill(os.getpid(), signal.SIGKILL)       # killed while the copy is half written
safety_copy._say = die_on_progress
open_database(sys.argv[2])
"""


def test_a_copy_killed_half_way_is_redone_and_nothing_was_upgraded(tmp_path):
    path = tmp_path / "library.db"
    _library_at_3(path)
    done = subprocess.run([sys.executable, "-c", KILLED, str(V2), str(path)], capture_output=True, timeout=60)
    assert done.returncode != 0                                            # it really died
    assert any(safety_copy.PARTIAL in p.name for p in tmp_path.iterdir())  # a half copy, never a finished name
    assert safety_copy.copies(path) == []
    assert _at(path)[:2] == (3, 3)                                         # no upgrade happened
    open_database(path).close()                                            # the next start
    [copy] = safety_copy.copies(path)
    assert _rows(copy) == PHOTOS + 1
    assert _at(path)[:2] == (SCHEMA_VERSION, SCHEMA_VERSION)
    assert not any(safety_copy.PARTIAL in p.name for p in tmp_path.iterdir())


def test_progress_lines_are_written_for_a_long_copy(tmp_path, monkeypatch, capfd):
    path = tmp_path / "library.db"
    _library_at_3(path)
    monkeypatch.setattr(safety_copy, "PAGES_PER_STEP", 1)
    monkeypatch.setattr(safety_copy, "REPORT_EVERY_S", 0)
    open_database(path).close()
    lines = [x for x in capfd.readouterr().err.splitlines() if x.startswith("progress: ")]
    assert lines and "%" in lines[0]
