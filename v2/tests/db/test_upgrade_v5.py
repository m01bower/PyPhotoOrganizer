"""Schema 4 to 5 (CC-045): the large-archive indexes are added in one transaction, and the hot lookups use them."""
from __future__ import annotations

import sqlite3

import pytest

from core.db import SCHEMA_VERSION, create_database, open_database
from core.db import upgrade_v5
from core.db.connection import _schema_sql

NEW = {"idx_evidence_staging", "idx_clues_staging", "idx_gps_photo", "idx_staging_folder", "idx_unique_root_path"}


def _indexes(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}


def _older(path, version: int) -> None:
    """A database as schema `version` had it: without the schema 5 indexes."""
    create_database(path).close()
    con = sqlite3.connect(path)
    for name in NEW:
        con.execute(f"DROP INDEX {name}")
    con.execute(f"PRAGMA user_version = {version}")
    con.execute("UPDATE DatabaseMetadata SET schema_version = ?", (version,))
    con.commit()
    con.close()


def test_schema_5_names_the_new_indexes():
    assert SCHEMA_VERSION == 5
    assert {s.split()[5] for s in upgrade_v5.indexes(_schema_sql())} == NEW


@pytest.mark.parametrize("version", [4, 3])      # 3: straight after the 3 to 4 step, in one start-up
def test_an_older_database_gets_the_indexes(tmp_path, version):
    path = tmp_path / "old.db"
    _older(path, version)
    db = open_database(path)
    assert db.query_one("PRAGMA user_version")[0] == 5
    assert db.query_one("SELECT schema_version FROM DatabaseMetadata")[0] == 5
    assert NEW <= {r[0] for r in db.query("SELECT name FROM sqlite_master WHERE type = 'index'")}
    db.close()


def test_a_failed_upgrade_leaves_schema_4(tmp_path, monkeypatch):
    path = tmp_path / "v4.db"
    _older(path, 4)
    real = upgrade_v5.indexes
    monkeypatch.setattr(upgrade_v5, "indexes", lambda sql: [*real(sql), "CREATE INDEX broken ON NoSuchTable(x)"])
    with pytest.raises(sqlite3.OperationalError):
        open_database(path)
    con = sqlite3.connect(path)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 4
    assert not NEW & _indexes(con)
    con.close()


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
