"""Schema 3 to 4 (CC-045): the large-archive indexes are added in one transaction, a failed or killed upgrade
leaves schema 3 and the next start finishes it, and the hot lookups use the indexes."""
from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from core.db import SCHEMA_VERSION, create_database, open_database
from core.db import upgrade_v4
from core.db.connection import _schema_sql

NEW = {"idx_evidence_staging", "idx_clues_staging", "idx_gps_photo", "idx_staging_folder", "idx_unique_root_path"}
V2 = Path(__file__).resolve().parents[2]


def _indexes(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}


BACKUP_COLUMNS = {"library_id", "library_generation", "backup_lineage"}


def _as_schema_4(path) -> None:
    """A database as schema 4 had it: without schema 5's backup columns (CC-030), DatabaseMetadata rebuilt as
    schema.sql has it minus those columns, its row kept."""
    create_database(path).close()
    schema = _schema_sql()
    start = schema.index("CREATE TABLE DatabaseMetadata (")
    table = schema[start:schema.index("\n);", start) + 3]
    v4 = table[:table.index("    -- the library's identity for its backup")].rstrip().rstrip("-").rstrip()
    v4 = v4[:v4.rindex("--")].rstrip().rstrip(",") + "\n);"
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA foreign_keys = OFF")
    con.execute("ALTER TABLE DatabaseMetadata RENAME TO DatabaseMetadataNew")
    con.execute(v4)
    cols = [r[1] for r in con.execute("PRAGMA table_info(DatabaseMetadata)")]
    assert not BACKUP_COLUMNS & set(cols)
    con.execute(f"INSERT INTO DatabaseMetadata ({', '.join(cols)}) SELECT {', '.join(cols)} FROM DatabaseMetadataNew")
    con.execute("DROP TABLE DatabaseMetadataNew")
    con.execute("PRAGMA user_version = 4")
    con.execute("UPDATE DatabaseMetadata SET schema_version = 4")
    con.close()


def _as_schema_3(path) -> None:
    """A database as schema 3 had it: without the schema 4 indexes and schema 5's backup columns."""
    _as_schema_4(path)
    con = sqlite3.connect(path)
    for name in NEW:
        con.execute(f"DROP INDEX {name}")
    con.execute("PRAGMA user_version = 3")
    con.execute("UPDATE DatabaseMetadata SET schema_version = 3")
    con.commit()
    con.close()


def _at(path) -> tuple[int, int, set[str]]:
    con = sqlite3.connect(path)
    try:
        return (con.execute("PRAGMA user_version").fetchone()[0],
                con.execute("SELECT schema_version FROM DatabaseMetadata").fetchone()[0], NEW & _indexes(con))
    finally:
        con.close()


def test_schema_4_names_the_new_indexes():
    assert SCHEMA_VERSION >= 4
    assert {s.split()[5] for s in upgrade_v4.indexes(_schema_sql())} == NEW


def test_a_schema_3_database_gets_the_indexes(tmp_path):
    path = tmp_path / "v3.db"
    _as_schema_3(path)
    open_database(path).close()
    assert _at(path) == (SCHEMA_VERSION, SCHEMA_VERSION, NEW)


def test_a_failed_upgrade_leaves_schema_3(tmp_path, monkeypatch):
    path = tmp_path / "v3.db"
    _as_schema_3(path)
    real = upgrade_v4.indexes
    monkeypatch.setattr(upgrade_v4, "indexes", lambda sql: [*real(sql), "CREATE INDEX broken ON NoSuchTable(x)"])
    with pytest.raises(sqlite3.OperationalError):
        open_database(path)
    assert _at(path) == (3, 3, set())


KILLED = """
import os, signal, sys
sys.path.insert(0, sys.argv[1])
from core.db import open_database, upgrade_v4
real = upgrade_v4.indexes
def two_then_die(sql):
    for i, statement in enumerate(real(sql)):
        if i == 2:
            os.kill(os.getpid(), signal.SIGKILL)     # killed with two indexes made, nothing committed
        yield statement
upgrade_v4.indexes = two_then_die
open_database(sys.argv[2])
"""


def test_a_killed_upgrade_resumes_cleanly(tmp_path):
    path = tmp_path / "v3.db"
    _as_schema_3(path)
    done = subprocess.run([sys.executable, "-c", KILLED, str(V2), str(path)], capture_output=True, timeout=60)
    assert done.returncode != 0                                # it really died
    assert _at(path) == (3, 3, set())                          # nothing half done
    db = open_database(path)                                   # the next start
    assert db.query("PRAGMA integrity_check")[0][0] == "ok"
    db.close()
    assert _at(path) == (SCHEMA_VERSION, SCHEMA_VERSION, NEW)


@pytest.mark.parametrize("sql, index", [
    ("SELECT * FROM MetadataEvidence WHERE staging_id IN (1, 2)", "idx_evidence_staging"),
    ("SELECT * FROM ImportStaging s JOIN EventClues e ON e.staging_id = s.id WHERE s.photo_id IN (1, 2)",
     "idx_clues_staging"),
    ("SELECT 1 FROM PhotoGPS WHERE photo_id = 1 AND (status = 'approved' OR method = 'camera')", "idx_gps_photo"),
    ("SELECT * FROM ImportStaging WHERE replace(source_path, '\\', '/') >= 'a/' "
     "AND replace(source_path, '\\', '/') < 'a0'", "idx_staging_folder"),
    ("SELECT relative_path FROM UniquePhotos WHERE root_id = 1 AND relative_path >= '2019/06/' "
     "AND relative_path < '2019/060'", "idx_unique_root_path"),
])
def test_the_hot_lookups_use_them(db, sql, index):
    plan = " ".join(r[3] for r in db.query("EXPLAIN QUERY PLAN " + sql))
    assert index in plan, plan


def test_try_write_never_waits_behind_another_writer(tmp_path):
    import threading
    import time
    db = create_database(tmp_path / "w.db")
    holding, release = threading.Event(), threading.Event()

    def other() -> None:
        with db.transaction() as c:
            c.execute("UPDATE DatabaseMetadata SET database_name = 'busy' WHERE id = 1")
            holding.set()
            release.wait(5)
        db.close()
    t = threading.Thread(target=other)
    t.start()
    holding.wait(5)
    started = time.monotonic()
    assert db.try_write(lambda c: c.execute("UPDATE DatabaseMetadata SET database_name = 'mine'")) is False
    assert time.monotonic() - started < 0.5
    release.set()
    t.join()
    assert db.try_write(lambda c: c.execute("UPDATE DatabaseMetadata SET database_name = 'mine'")) is True
    assert db.query_one("SELECT database_name FROM DatabaseMetadata")[0] == "mine"
    assert db.query_one("PRAGMA busy_timeout")[0] == 5000
