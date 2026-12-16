"""The made-up version 1 database must have today's real schema: sample_v1_schema.sql is compared with
the schema the version 1 code (the repository root) creates on an empty file, table by table, column by
column. Skipped when the version 1 code cannot be imported here."""
from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tests.contracts import sample_v1

REPO = Path(__file__).resolve().parents[4]
MAKE_V1 = """
import os, sqlite3, sys
sys.path.insert(0, sys.argv[1])
from DuplicateFileDetection import PhotoDatabase
import audit_manager, database_metadata, database_schema
out = sys.argv[2]
with PhotoDatabase(out) as db:
    db.initialize_database()
database_metadata.DatabaseMetadata(out)
audit_manager.AuditManager(out)
c = sqlite3.connect(out)
c.executescript(open(os.path.join(sys.argv[1], 'triage', 'migrate_database.sql')).read())
for t in (database_schema.CLOUD_SYNC_STATUS_TABLE, database_schema.FILE_LOCATIONS_TABLE,
          database_schema.CLOUD_UPLOAD_QUEUE_TABLE):
    c.execute(t)
c.commit()
"""


def _shape(path: Path) -> dict[str, list[tuple]]:
    conn = sqlite3.connect(path)
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                        "AND name != 'sqlite_sequence'")]
    shape = {n: [tuple(r[1:]) for r in conn.execute(f'PRAGMA table_info("{n}")')] for n in names}
    conn.close()
    return shape


def test_fixture_schema_is_todays_schema(tmp_path):
    if not (REPO / "DuplicateFileDetection.py").exists():
        pytest.skip("the version 1 code is not beside v2/")
    live = tmp_path / "live.db"
    run = subprocess.run([sys.executable, "-c", MAKE_V1, str(REPO), str(live)], cwd=tmp_path,
                         capture_output=True, text=True, timeout=120)
    if run.returncode != 0:
        pytest.skip(f"the version 1 code cannot run here: {run.stderr[-300:]}")
    fixture = tmp_path / "fixture.db"
    conn = sqlite3.connect(fixture)
    conn.executescript(sample_v1.SCHEMA.read_text(encoding="utf-8"))
    conn.close()
    assert _shape(fixture) == _shape(live)
