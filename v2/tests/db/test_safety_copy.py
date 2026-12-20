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


@pytest.mark.parametrize("what", ["file", "folder"])
@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="POSIX permissions, not as root")
def test_a_read_only_database_is_refused_in_plain_words_before_any_copy(tmp_path, what, capfd):
    folder = tmp_path / "lib"
    folder.mkdir()
    path = folder / "library.db"
    _library_at_3(path)
    before = path.read_bytes()
    locked = path if what == "file" else folder
    locked.chmod(0o444 if what == "file" else 0o555)
    try:
        with pytest.raises(ServiceError) as e:
            open_database(path)
    finally:
        locked.chmod(0o644 if what == "file" else 0o755)
    assert e.value.code is ErrorCode.EXTERNAL_FAILED and "read-only" in e.value.message
    assert "Nothing was changed" in e.value.message
    assert safety_copy.copies(path) == [] and not [p for p in folder.iterdir() if safety_copy.PARTIAL in p.name]
    assert path.read_bytes() == before
    assert "progress: " not in capfd.readouterr().err


def test_a_database_written_while_it_is_copied_is_copied_once_as_it_was(tmp_path, monkeypatch):
    """SQLite's backup starts again whenever the source changes between two of its steps: written to after
    every step, the copy went round at its first percent for ever. One read transaction for the whole copy
    copies the database as it was when the copy began, in one pass."""
    path = tmp_path / "library.db"
    _library_at_3(path)
    source = sqlite3.connect(path, isolation_level=None)
    source.execute("PRAGMA journal_mode = WAL")
    writer = sqlite3.connect(path, isolation_level=None)
    done: list[int] = []

    def progress(self, detail: str) -> None:  # type: ignore[no-untyped-def]
        done.append(int(detail.split("(")[1].split()[0]))
        assert len(done) < 500, f"the copy keeps starting again: {done[:10]}"
        writer.execute("INSERT INTO People (name, is_operator, created_timestamp) "
                       "VALUES (?, 0, '2026-01-01T00:00:00Z')", (f"later {len(done)}",))
    monkeypatch.setattr(safety_copy, "PAGES_PER_STEP", 2)
    monkeypatch.setattr(safety_copy._Progress, "__call__", progress)
    copy = safety_copy.make(source, path, 3, SCHEMA_VERSION)
    assert done == sorted(done) and len(done) > 3                    # always forward, never from the start
    assert _rows(copy) == PHOTOS + 1                                 # the database as the copy began
    assert _rows(path) == PHOTOS + 1 + len(done)
    assert not source.in_transaction
    source.close()
    writer.close()


# -- a new version of the app, the same layout (CC-091) ---------------------------------------------

def _of_another_build(path: Path, people: int = PHOTOS) -> None:
    """A current library that an earlier build of the app (which noted nothing) worked on."""
    db = create_database(path)
    db.write(lambda c: c.executemany("INSERT INTO People (name, is_operator, created_timestamp) VALUES "
                                     "(?, 0, '2026-01-01T00:00:00Z')", [(f"person {i}",) for i in range(people)]))
    db.connection().execute("PRAGMA application_id = 0")
    db.close()


def _versions(path: Path) -> list[Path]:
    return safety_copy.copies(path, "version")


def test_a_new_version_copies_the_database_once_though_the_layout_is_the_same(tmp_path, monkeypatch):
    path = tmp_path / "library.db"
    _of_another_build(path)
    open_database(path).close()
    assert _versions(path) == []                                           # only the app opening its library
    db = open_database(path, copy_for_new_version=True)
    assert db.version_copy_problem is None
    [copy] = _versions(path)
    assert _rows(copy) == PHOTOS + 1 and _at(copy)[0] == SCHEMA_VERSION
    assert copy.name.startswith("library.before-version-") and safety_copy.copies(path) == []
    db.write(lambda c: c.execute("DELETE FROM People WHERE is_operator = 0"))
    db.close()
    open_database(path, copy_for_new_version=True).close()                 # the same build again
    assert _versions(path) == [copy] and _rows(copy) == PHOTOS + 1
    monkeypatch.setattr(safety_copy, "build_id", lambda: 7)                # the next build
    monkeypatch.setattr(safety_copy, "datetime", type("D", (), {"now": staticmethod(
        lambda tz: __import__("datetime").datetime(2031, 1, 1, tzinfo=tz))}))
    open_database(path, copy_for_new_version=True).close()
    assert len(_versions(path)) == 2 and "before-version-00000007-" in _versions(path)[-1].name


def test_the_newest_two_version_copies_stay_and_the_layout_copies_are_not_touched(tmp_path):
    path = tmp_path / "library.db"
    _of_another_build(path)
    old = [tmp_path / f"library.before-version-0000000{d}-2025010{d}T000000Z.db" for d in (1, 2, 3)]
    layout = [tmp_path / f"library.before-schema-9-2025010{d}T000000Z.db" for d in (1, 2, 3)]
    for p in old + layout:
        p.write_bytes(b"older copy")
    open_database(path, copy_for_new_version=True).close()
    kept = _versions(path)
    assert len(kept) == safety_copy.KEEP_VERSIONS == 2 and kept[0] == old[2]
    assert safety_copy.copies(path) == layout


@pytest.mark.parametrize("what", ["full", "fsync"])
def test_a_full_disk_never_stops_the_app_from_opening(tmp_path, monkeypatch, what):
    path = tmp_path / "library.db"
    _of_another_build(path)
    with monkeypatch.context() as m:
        if what == "full":      # room for the copy, but not for working on afterwards
            m.setattr(safety_copy.shutil, "disk_usage", lambda p: type("U", (), {"free": safety_copy.LEAVE_FREE})())
        else:
            m.setattr(safety_copy.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device")))
        db = open_database(path, copy_for_new_version=True)
        assert "space" in (db.version_copy_problem or "") and db.query_one("SELECT COUNT(*) FROM People")[0] == PHOTOS + 1
        db.close()
        assert _versions(path) == [] and not [p for p in tmp_path.iterdir() if safety_copy.PARTIAL in p.name]
    db = open_database(path, copy_for_new_version=True)                    # the next start tries again
    assert db.version_copy_problem is None and len(_versions(path)) == 1
    db.close()


def test_a_new_library_gets_no_copy_and_the_build_number_follows_the_source(tmp_path):
    path = tmp_path / "library.db"
    create_database(path).close()
    open_database(path, copy_for_new_version=True).close()
    assert _versions(path) == []
    assert 0 < safety_copy.build_id() < 2 ** 31


def test_a_layout_update_by_a_new_version_makes_one_copy_not_two(tmp_path):
    path = tmp_path / "library.db"
    _library_at_3(path)
    open_database(path, copy_for_new_version=True).close()
    open_database(path, copy_for_new_version=True).close()
    assert len(safety_copy.copies(path)) == 1 and _versions(path) == []
