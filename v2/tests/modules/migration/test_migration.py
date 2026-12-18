"""L9 Migration rules, on a made-up version 1 database (tests/contracts/sample_v1.py)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.db import SCHEMA_VERSION
from core.jobs import service as jobs
from core.migration import _chains, _rows, _run
from core.migration import service as migration
from core.shared import runtime
from tests.contracts import sample_v1
from tests.modules.migration.conftest import fingerprint


def migrate(ctx, old) -> tuple[dict, dict]:
    job_id = migration.start_migration(ctx, str(old.db))
    assert runtime.jobs().wait(job_id, timeout=60) == "succeeded", jobs.get_job(ctx, job_id)
    return jobs.get_job(ctx, job_id), migration.get_migration_report(ctx, job_id)


def q(sql, args=()):
    return [dict(r) for r in runtime.db().query(sql, args)]


def v1(old, sql, args=()):
    conn = sqlite3.connect(old.db)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def v1_write(old, *sql):
    conn = sqlite3.connect(old.db)
    for s in sql:
        conn.execute(s)
    conn.commit()
    conn.close()


def test_old_database_and_files_are_only_read(engine, ctx, old, tmp_path):
    before = fingerprint(old.folder)
    migration.preview_migration(ctx, str(old.db))
    job, report = migrate(ctx, old)
    assert fingerprint(old.folder) == before                 # nothing written, nothing added (no -wal, no -shm)
    assert report["ok"] and job["result"]["files_missing"] == 0
    assert sorted(p.name for p in (tmp_path / "new").iterdir()) == \
        ["v2 migration report %d.txt" % job["job_id"], "v2.db", "v2.db-shm", "v2.db-wal"]   # snapshot removed


def test_every_row_is_accounted_for(engine, ctx, old):
    job, report = migrate(ctx, old)
    tables = {t["table"]: t for t in report["tables"]}
    for t in report["tables"]:
        if t["action"] in ("copy", "copy_with_photo_ids", "convert_paths"):
            assert t["new_rows"] == t["old_rows"], t
    totals = job["result"]["totals"]
    assert totals["migrated"] + totals["not_copied"] + totals["failed"] == totals["old_rows"]
    assert tables["ThumbnailCache"]["action"] == "rebuilt" and tables["ThumbnailCache"]["new_rows"] == 0
    fav = tables["FavoritesArchive"]                                            # dropped: CC-005 item 5
    assert (fav["action"], fav["new_rows"], fav["matches"]) == ("dropped", 0, True)
    assert tables["ProcessedFiles"]["new_rows"] == 2 and tables["ImportRuns"]["new_rows"] == 1   # watcher's file
    text = (Path(runtime.db().path).parent / job["result"]["report_file"]).read_text()
    assert "PhotoDB.db" in text and str(old.folder) not in text.split("Notes")[0]
    assert "UniquePhotos.partial_hash: 8 values not copied" in text


def test_a_row_that_cannot_be_copied_fails_with_its_reason(engine, ctx, old):
    # An older version 1 table without NOT NULL let a blank name in; version 2 refuses it.
    v1_write(old, "ALTER TABLE FileRenameHistory RENAME TO Old",
             "CREATE TABLE FileRenameHistory (id INTEGER PRIMARY KEY, file_hash TEXT NOT NULL, original_filename TEXT,"
             " renamed_filename TEXT, rename_timestamp TEXT)",
             "INSERT INTO FileRenameHistory SELECT * FROM Old", "DROP TABLE Old",
             f"INSERT INTO FileRenameHistory VALUES (9, '{old.hashes['p1']}', NULL, 'x.jpg', '2020-01-01')")
    job, report = migrate(ctx, old)
    t = {x["table"]: x for x in report["tables"]}["FileRenameHistory"]
    assert (t["old_rows"], t["new_rows"], t["matches"]) == (2, 1, False) and not report["ok"]
    assert job["result"]["totals"]["failed"] == 1
    assert job["errors"][0]["id"] == "FileRenameHistory: id 9" and "NOT NULL" in job["errors"][0]["reason"]
    assert "Failures (1)" in (Path(runtime.db().path).parent / job["result"]["report_file"]).read_text()


def test_a_column_version_2_lacks_is_reported(engine, ctx, old):
    v1_write(old, "ALTER TABLE FileRenameHistory ADD COLUMN last_used TEXT",     # a column of an older or newer 2.x
             "UPDATE FileRenameHistory SET last_used = '2021-01-01'")
    job, report = migrate(ctx, old)
    text = (Path(runtime.db().path).parent / job["result"]["report_file"]).read_text()
    assert "FileRenameHistory.last_used: 1 values not copied (3.0 has no such column)" in text


def test_a_table_version_2_does_not_know_is_dropped(engine, ctx, old):
    v1_write(old, "CREATE TABLE PluginNotes (id INTEGER PRIMARY KEY, note TEXT)",
             "INSERT INTO PluginNotes VALUES (1, 'a'), (2, 'b')")
    check = {t["table"]: t for t in migration.preview_migration(ctx, str(old.db))["tables"]}
    assert check["PluginNotes"] == {"table": "PluginNotes", "rows": 2, "action": "dropped"}
    job, report = migrate(ctx, old)
    t = {x["table"]: x for x in report["tables"]}["PluginNotes"]
    assert (t["action"], t["old_rows"], t["new_rows"], t["matches"]) == ("dropped", 2, 0, True) and report["ok"]
    text = (Path(runtime.db().path).parent / job["result"]["report_file"]).read_text()
    line = next(x for x in text.splitlines() if x.strip().startswith("PluginNotes"))
    assert "dropped" in line and "not carried over" in line
    assert "tables marked rebuilt or dropped" in text


def test_one_photo_id_per_revision_chain(engine, ctx, old):
    migrate(ctx, old)
    h = old.hashes
    ids = {r["file_hash"]: r["photo_id"] for r in q("SELECT file_hash, photo_id FROM UniquePhotos")}
    assert ids[h["p2"]] == ids[h["p2_old"]] and len(set(ids.values())) == 7
    first = q("SELECT first_hash, owner_id FROM PhotoIds WHERE photo_id = ?", (ids[h["p2"]],))[0]
    assert first == {"first_hash": h["p2_old"], "owner_id": 1}
    for table in ("AlbumPhotos", "UnreliableDates", "TriageActions", "DeletedFiles"):
        for r in q(f"SELECT file_hash, photo_id FROM {table}"):
            assert r["photo_id"] == ids[r["file_hash"]], table


def test_partial_hashes_are_dropped_and_values_copied_as_they_are(engine, ctx, old):
    migrate(ctx, old)
    cols = [r["name"] for r in q("PRAGMA table_info(UniquePhotos)")]
    assert "partial_hash" not in cols and "partial_hash_bytes" not in cols
    p6 = q("SELECT * FROM UniquePhotos WHERE file_hash = ?", (old.hashes["p6"],))[0]
    assert (p6["create_datetime"], p6["date_source"], p6["metadata_quality_score"]) == ("2017-07-04 12:30:00",
                                                                                       "exif", 50)
    assert q("SELECT COUNT(partial_hash) AS n FROM FileProcessingLog")[0]["n"] == 7   # history keeps it


def test_locations_become_roots_and_relative_paths(engine, ctx, old):
    from core.shared.storage import machine_id, resolve
    migrate(ctx, old)
    roots = {r["kind"]: r["id"] for r in q("SELECT id, kind FROM StorageRoots WHERE kind NOT IN ('album', 'source')")}
    assert set(roots) == {"archive", "video", "prior_revision", "delete_vault", "backup"}
    assert {r["machine_id"] for r in q("SELECT machine_id FROM RootLocations")} == {machine_id()}
    for r in q("SELECT root_id, relative_path FROM UniquePhotos WHERE file_hash != ?", (old.hashes["p7"],)):
        assert resolve(runtime.db(), r["root_id"], r["relative_path"]).is_file()
    p5 = q("SELECT root_id, relative_path, storage_type FROM UniquePhotos WHERE file_hash = ?", (old.hashes["p5"],))
    assert p5 == [{"root_id": roots["archive"], "relative_path": "2018/12/25/IMG_0005.jpg", "storage_type": "archive"}]
    d = q("SELECT archive_root_id, vault_root_id, relative_vault_path FROM DeletedFiles")[0]
    assert (d["archive_root_id"], d["vault_root_id"]) == (roots["archive"], roots["delete_vault"])
    assert resolve(runtime.db(), d["vault_root_id"], d["relative_vault_path"]).is_file()
    src = q("SELECT s.root_id, r.kind FROM SourceDirectories s JOIN StorageRoots r ON r.id = s.root_id")
    assert src[0]["kind"] == "source"
    ud = {r["file_hash"]: r for r in q("SELECT * FROM UnreliableDates")}
    assert ud[old.hashes["p6"]]["original_archive_path"] == "2017/07/05/IMG_0006.jpg"
    assert ud[old.hashes["p6"]]["root_id"] == roots["archive"]


def test_review_status_follows_the_correction(engine, ctx, old):
    migrate(ctx, old)
    h = old.hashes
    status = {r["file_hash"]: r["review_status"] for r in q("SELECT file_hash, review_status FROM UnreliableDates")}
    assert status == {h["p3"]: "Pending", h["p5"]: "Corrected", h["p6"]: "Reorganized",
                      h["v4"]: "Pending"}          # the sample video has no date in it: Needs review (CC-014)


def test_photos_get_fields_folders_and_the_no_date_issue(engine, ctx, old):
    migrate(ctx, old)
    ids = {r["file_hash"]: r["photo_id"] for r in q("SELECT file_hash, photo_id FROM UniquePhotos")}
    f = {r["photo_id"]: r for r in q("SELECT * FROM PhotoFields")}
    h = old.hashes
    assert f[ids[h["p6"]]]["taken_local"] == "2017-07-04T12:30:00" and f[ids[h["p1"]]]["taken_local"] == "2019-06-14"
    assert f[ids[h["p3"]]]["taken_local"] is None and f[ids[h["v4"]]]["media_kind"] == "video"
    assert q("SELECT photo_id, issue FROM PhotoIssues ORDER BY photo_id") == \
        [{"photo_id": ids[h["p3"]], "issue": "no_date"}, {"photo_id": ids[h["v4"]], "issue": "no_date"}]
    folders = q("SELECT photo_id, folder_path, is_original, import_session_id FROM PhotoFolders WHERE photo_id = ?",
                (ids[h["p1"]],))
    assert folders == [{"photo_id": ids[h["p1"]], "folder_path": str(old.folder / "sources/card/DCIM"),
                        "is_original": 1, "import_session_id": "s1"}]


def test_albums_keep_their_copies_and_sub_albums(engine, ctx, old):
    v1_write(old, "INSERT INTO Albums (id, album_name, storage_location, created_timestamp) "
                  "VALUES (4, 'ITALY', '/nowhere/ITALY', '2020-01-01')")
    job, _ = migrate(ctx, old)
    a = {r["id"]: r for r in q("SELECT * FROM Albums")}
    assert a[1]["export_enabled"] == 1 and a[1]["target_type"] == "folder" and a[1]["copy_name_mode"] == "archive"
    assert a[1]["target_ref"] == str(a[1]["storage_root_id"]) and a[1]["membership"] == "hand_picked"
    assert a[3]["parent_id"] == 2 and a[4]["album_name"] == "ITALY (2)"
    text = (Path(runtime.db().path).parent / job["result"]["report_file"]).read_text()
    assert "renamed 'ITALY (2)'" in text
    rel = {r["file_hash"]: r["relative_album_path"] for r in q("SELECT * FROM AlbumPhotos")}
    assert rel[old.hashes["p6"]] == "IMG_0006.jpg"


def test_settings_keep_todays_behaviour(engine, ctx, old):
    from core.shared import features
    migrate(ctx, old)
    m = q("SELECT * FROM DatabaseMetadata")[0]
    assert set(json.loads(m["enabled_features"])) == set(features.ALL_FEATURES) - {"review_before_archive"}
    assert (m["auto_approve_level"], m["new_album_export_default"], m["album_copies_mode"]) == (5, 1, "snapshot")
    assert (m["filename_template"], m["enable_file_rename"]) == ("{original_name}", 0)   # D-20: never renamed
    assert (m["database_name"], m["schema_version"], m["videos_on_own_disks"]) == ("Family photos", SCHEMA_VERSION, 1)
    assert q("SELECT target_type, field FROM ChangeLog") == [{"target_type": "job", "field": "migration"},
                                                             {"target_type": "job", "field": "archive_read"}]


def test_lost_parents_are_copied_and_reported(engine, ctx, old):
    v1_write(old, "INSERT INTO FileProcessingLog (session_id, source_path, operation, status, process_timestamp) "
                  "VALUES ('cleaned-up', 'x.jpg', 'copy', 'success', '2018-01-01')")
    job, report = migrate(ctx, old)
    assert report["ok"]
    text = (Path(runtime.db().path).parent / job["result"]["report_file"]).read_text()
    assert "FileProcessingLog -> ImportSession: 1" in text
    assert runtime.db().query_one("PRAGMA foreign_keys")[0] == 1          # back on for the job's thread


def test_unwritten_wal_changes_are_migrated(engine, ctx, old):
    keep = sqlite3.connect(old.db)                       # today's app still open: its change sits in the -wal file
    keep.execute("PRAGMA wal_autocheckpoint = 0")
    keep.execute("INSERT INTO SavedQueries (name, query_json, created_date) VALUES ('Winter', '{}', '2021-01-01')")
    keep.commit()
    try:
        assert Path(str(old.db) + "-wal").stat().st_size > 0
        check = migration.preview_migration(ctx, str(old.db))
        assert {t["table"]: t["rows"] for t in check["tables"]}["SavedQueries"] == 2
    finally:
        keep.close()


def test_a_rerun_replaces_the_earlier_migration(engine, ctx, old):
    migrate(ctx, old)
    counts = {t: q(f"SELECT COUNT(*) AS n FROM {t}")[0]["n"] for t in ("UniquePhotos", "PhotoIds", "StorageRoots",
                                                                       "Albums", "PhotoFields")}
    migrate(ctx, old)
    assert counts == {t: q(f"SELECT COUNT(*) AS n FROM {t}")[0]["n"] for t in counts}
    runtime.db().write(lambda c: c.execute("INSERT INTO ImportSession (session_id, start_timestamp, job_id) "
                                           "VALUES ('new', '2027-01-01', 1)"))
    with pytest.raises(ServiceError) as e:
        migration.start_migration(ctx, str(old.db))
    assert e.value.code is ErrorCode.CONFLICT


def test_a_database_with_photos_of_its_own_is_refused(engine, ctx, old):
    runtime.db().write(lambda c: c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES ('x', 'now')"))
    with pytest.raises(ServiceError) as e:
        migration.start_migration(ctx, str(old.db))
    assert e.value.code is ErrorCode.CONFLICT
    assert not (Path(runtime.db().path).parent / ".v2.db.migration").exists()


def test_a_version_2_database_is_not_a_version_1_database(engine, ctx, tmp_path):
    from core.db import create_database
    other = create_database(tmp_path / "other.db")
    other.close()
    with pytest.raises(ServiceError) as e:
        migration.preview_migration(ctx, str(tmp_path / "other.db"))
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_paused_migration_resumes_where_it_stopped(engine, ctx, old, tmp_path, monkeypatch):
    straight = sample_v1.build(tmp_path / "straight")
    monkeypatch.setattr(_run, "BATCH_SIZE", 1)                 # 5 rows a batch, so tables take several
    saves = {"n": 0}
    real_save = _run.Run.save

    def save(self, **changes):
        if self.cp["step"] == "tables" and changes.get("after"):
            saves["n"] += 1
            if saves["n"] == 3:      # the batch is written but its checkpoint is lost, then a pause
                runtime.jobs().pause_job(ctx, self.h.job_id)
                return
        real_save(self, **changes)
    monkeypatch.setattr(_run.Run, "save", save)
    job_id = migration.start_migration(ctx, str(old.db))
    assert runtime.jobs().wait(job_id) == "paused"
    partial = migration.get_migration_report(ctx, job_id)
    assert partial["state"] == "paused" and partial["tables"] and not partial["ok"]
    runtime.jobs().resume_job(ctx, job_id)
    assert runtime.jobs().wait(job_id, timeout=60) == "succeeded"
    report = migration.get_migration_report(ctx, job_id)
    assert report["ok"] and jobs.get_job(ctx, job_id)["result"]["totals"]["failed"] == 0
    resumed = {t: [tuple(r) for r in runtime.db().query(f"SELECT * FROM {t} ORDER BY rowid")]
               for t in ("UniquePhotos", "FileProcessingLog", "AlbumPhotos", "PhotoFields")}
    monkeypatch.setattr(_run.Run, "save", real_save)
    migrate(ctx, straight)
    for t, rows in resumed.items():
        assert len(rows) == len(runtime.db().query(f"SELECT * FROM {t}")), t


def test_a_cancelled_migration_removes_its_snapshot(engine, ctx, old, monkeypatch):
    real_save = _run.Run.save

    def save(self, **changes):
        if self.cp["step"] == "tables":
            runtime.jobs().cancel_job(ctx, self.h.job_id)
        real_save(self, **changes)
    monkeypatch.setattr(_run.Run, "save", save)
    job_id = migration.start_migration(ctx, str(old.db))
    assert runtime.jobs().wait(job_id) == "cancelled"
    assert not (Path(runtime.db().path).parent / ".v2.db.migration").exists()


def test_chains_with_lost_versions_and_loops():
    links = {"a": (1, None), "b": (2, "a"), "c": (3, "b"), "x": (4, "gone"), "l1": (5, "l2"), "l2": (6, "l1"),
             "l3": (7, "l1")}
    root, starts, odd = _chains.chain_roots(links)
    assert root["c"] == "a" and root["x"] == "x" and root["l1"] == root["l2"] == root["l3"] == "l1"
    assert starts == ["a", "x", "l1"] and set(odd) == {"x", "l1"}


def test_names_unique_ignoring_case():
    assert _rows.unique_names([(1, "Italy"), (2, "ITALY"), (3, "Italy (2)"), (4, "italy")]) == \
        {2: "ITALY (3)", 4: "italy (4)"}


def test_relative_paths():
    assert _rows.relative_to("D:\\Archive\\2019\\a.jpg", "d:/archive") == "2019/a.jpg"
    assert _rows.relative_to("/arch/2019/a.jpg", "/archive") is None
    assert _rows.relative_to("/Archive/a.jpg", "/archive") is None          # case counts off Windows
    assert _rows.taken_local("1000-01-01") == (None, None)



def test_terminal_run(old, tmp_path, capsys):
    from core.migration.__main__ import main
    assert main([str(old.db), str(tmp_path / "v2.db"), "--preview"]) == 0
    assert "7 photos" in capsys.readouterr().out
    assert main([str(old.db), str(tmp_path / "v2.db")]) == 0
    assert "Everything matches." in capsys.readouterr().out
    assert list(tmp_path.glob("v2 migration report *.txt"))
    blocked = sample_v1.build(tmp_path / "blocked", blocked=True)
    assert main([str(blocked.db), str(tmp_path / "v2.db")]) == 2
    assert "BLOCKED: PendingOperations" in capsys.readouterr().out


def test_saved_searches_become_smart_albums_or_are_listed(engine, ctx, old):
    v1_write(old, "INSERT INTO SavedQueries (name, query_json, is_system, created_date) VALUES "
                  "('italy', '{\"creation_date_from\": \"2019-06-01\"}', 0, '2021-01-01'), "
                  "('Beach', '{\"search_text\": \"beach\"}', 0, '2021-01-01'), "
                  "('All Photos', '{}', 1, '2021-01-01')")
    job, report = migrate(ctx, old)
    t = {x["table"]: x for x in report["tables"]}["SavedQueries"]
    assert (t["action"], t["new_rows"], t["matches"]) == ("rebuilt", 0, True)
    assert q("SELECT COUNT(*) AS n FROM SavedQueries WHERE is_system = 0")[0]["n"] == 0
    smart = q("SELECT album_name, parent_id, membership, rules_json, write_tags FROM Albums WHERE membership = 'filter' "
              "ORDER BY id")
    assert [(a["album_name"], a["parent_id"], a["write_tags"]) for a in smart] == \
        [("italy (smart)", None, 0)]                                 # 'Italy' is an album: names stay unique
    assert json.loads(smart[0]["rules_json"])["root"]["items"][0]["node"]["ranges"] == [{"start": "2019-06-01",
                                                                                           "end": None}]
    text = (Path(runtime.db().path).parent / job["result"]["report_file"]).read_text()
    section = text.split("Saved searches (")[1].split("Failures")[0]
    assert "'Summer': not converted: it uses month, which 3.0 does not know" in section
    assert "Beach': not converted: it searches file names and paths" in section
    assert "All Photos': a search 2.x made itself" in section
    assert "'italy': became the smart album 'italy (smart)'" in section
