"""C3 on a real database: the import step, the evidence panel, rescoring and the settings.

Each test makes real photo files with tests/photo_factory.py, reads them with
ExifTool and writes the rows C1 (step 'read') and C2 (step 'grouped') would
leave, then calls core.dates.service.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.dates import service as dates
from core.dates._weights import RULES_VERSION
from core.db import create_database
from core.db.connection import utc_now
from core.shared import exiftool, fakes, runtime
from tests.photo_factory import make_photo

SESSION = "2026-12-01_001"
pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is not installed")


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def lib(tmp_path):
    """An engine on a fresh database (every other module from its stand-in) and an import session."""
    fakes.reset()
    db = create_database(tmp_path / "lib.db")
    others = {p.parent.name for p in Path(runtime.__file__).parents[1].glob("*/standin.py")} - {"dates"}
    runtime.start_engine(db, standins=others)
    src = tmp_path / "src"
    src.mkdir()
    db.write(lambda c: c.execute("INSERT INTO ImportSession (session_id, start_timestamp, source_directories) "
                                 "VALUES (?, ?, ?)", (SESSION, utc_now(), json.dumps([str(src)]))))
    yield Library(db, src)
    runtime.stop_engine()


class Library:
    def __init__(self, db, src: Path):
        self.db, self.src = db, src

    def add(self, rel: str, *, photo_id: int | None = None, **photo) -> tuple[int, int]:
        """Make a photo under the source folder and record it as C1 and C2 would. Returns (staging_id, photo_id)."""
        path = self.src / rel
        make_photo(path, **photo)
        tags = exiftool.read_tags([path])[0]
        mtime = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        now = utc_now()

        def write(c):
            pid = photo_id
            if pid is None:
                pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
                                (hashlib.sha256(str(path).encode()).hexdigest(), now)).lastrowid
            sid = c.execute(
                "INSERT INTO ImportStaging (session_id, source_path, original_filename, media_kind, file_size, "
                "os_created, os_modified, group_key, photo_id, status, status_timestamp, step) "
                "VALUES (?,?,?,?,?,?,?,?,?,'Staged',?,'grouped')",
                (SESSION, str(path), path.name, "photo", path.stat().st_size, mtime, mtime, f"g{pid}", pid,
                 now)).lastrowid
            for key, value in tags.items():
                if ":" not in key:
                    continue
                group, name = key.split(":", 1)
                c.execute("INSERT INTO MetadataEvidence (session_id, staging_id, photo_id, source_path, origin, "
                          "tag_group, tag_name, value, read_timestamp) VALUES (?,?,?,?,'file',?,?,?,?)",
                          (SESSION, sid, pid, str(path), group, name, str(value), now))
            return sid, pid
        return self.db.write(write)

    def score_all(self, ctx):
        progress = dates.run_score_step(ctx, SESSION, limit=2)
        while progress["remaining"]:
            progress = dates.run_score_step(ctx, SESSION, limit=2)
        return progress

    def staging(self, sid: int):
        return self.db.query_one("SELECT * FROM ImportStaging WHERE id = ?", (sid,))

    def issues(self, pid: int) -> set[str]:
        return {r[0] for r in self.db.query("SELECT issue FROM PhotoIssues WHERE photo_id = ?", (pid,))}


def test_camera_photo_is_level_1(lib, ctx):
    sid, pid = lib.add("2019 Tuscany/IMG_0001.jpg", taken="2019-06-14 10:00:00")
    assert dates.run_score_step(ctx, SESSION) == {"done": 1, "remaining": 0, "failed": []}
    row = lib.staging(sid)
    assert (row["step"], row["date_level"], row["date_precision"]) == ("scored", 1, "time")
    assert row["suggested_date"] == "2019-06-14T10:00:00" and row["date_score"] >= 90
    ev = dates.get_date_evidence(ctx, pid)
    assert ev["date_level"] == 1 and ev["suggested"]["source"] == "camera" and ev["rules_version"] == RULES_VERSION
    assert ev["dates_found"][0]["writer"] == "camera" and ev["reasons"][0].startswith("EXIF (complete camera)")
    assert ev["folder"]["folder"].endswith("/src/2019 Tuscany") and ev["folder"]["dated"] == 1
    assert lib.db.query_one("SELECT COUNT(*) FROM DateEvidence WHERE photo_id = ?", (pid,))[0] >= 2


def test_scan_with_only_a_month_folder(lib, ctx):
    sid, pid = lib.add("Scans/1987-07/scan001.jpg", taken=None, camera=None)
    lib.score_all(ctx)
    row = lib.staging(sid)
    assert (row["date_precision"], row["suggested_date"], row["date_score"], row["date_level"]) == \
        ("month", "1987-07", 45, 3)
    assert "partial_date" in lib.issues(pid)


def test_exif_and_iptc_that_disagree_are_a_conflict(lib, ctx):
    sid, pid = lib.add("Mixed/DSC_0002.jpg", taken="2015-05-05 12:00:00", extra={"IPTC:DateCreated": "2012:01:20"})
    lib.score_all(ctx)
    row = lib.staging(sid)
    assert (row["date_level"], row["conflicts"]) == (4, 1)
    assert "dates_disagree" in lib.issues(pid)
    assert any(r["is_conflict"] and r["family"] == "iptc" for r in dates.get_date_evidence(ctx, pid)["dates_found"])


def test_file_name_that_disagrees_with_exif_lowers_the_score(lib, ctx):
    # Names are hints (Spec 3, rule 3): they take points away but never make a conflict on their own.
    sid, pid = lib.add("Phone/IMG_20190211_101500.jpg", taken="2016-08-08 12:00:00")
    lib.score_all(ctx)
    row = lib.staging(sid)
    assert row["date_level"] == 2 and row["date_score"] < 90 and row["suggested_date"].startswith("2016-08-08")
    name_row = [r for r in dates.get_date_evidence(ctx, pid)["dates_found"] if r["family"] == "filename"][0]
    assert name_row["points"] < 0


def test_no_date_is_level_5(lib, ctx):
    sid, pid = lib.add("Misc/picture.jpg", taken=None, camera=None)
    lib.score_all(ctx)
    row = lib.staging(sid)
    assert row["date_level"] == 5 and row["date_is_limit"] == 1
    ev = dates.get_date_evidence(ctx, pid)
    assert ev["suggested"]["is_limit"] and all(r["role"] != "candidate" for r in ev["dates_found"])
    assert "no_date" in lib.issues(pid)


def test_whatsapp_name(lib, ctx):
    sid, _ = lib.add("WhatsApp Images/IMG-20210305-WA0012.jpg", taken=None, camera=None)
    lib.score_all(ctx)
    row = lib.staging(sid)
    assert (row["suggested_date"], row["date_precision"], row["date_score"], row["date_level"]) == \
        ("2021-03-05", "day", 50, 3)


def test_date_survives_in_another_copy(lib, ctx):
    a, pid = lib.add("Camera/IMG_0100.jpg", taken="2018-03-03 09:00:00", seed="x")
    b, _ = lib.add("Downloads/stripped.jpg", photo_id=pid, taken=None, camera=None, seed="x")
    lib.score_all(ctx)
    ra, rb = lib.staging(a), lib.staging(b)
    assert ra["date_level"] == rb["date_level"] == 1
    assert rb["own_date_score"] < ra["own_date_score"] and (ra["date_from_copy"], rb["date_from_copy"]) == (0, 1)


def test_step_resumes_and_folder_reliability(lib, ctx):
    for i in range(3):
        lib.add(f"2017-05-20 Party/IMG_{i}.jpg", taken=f"2017-05-20 1{i}:00:00")
    first = dates.run_score_step(ctx, SESSION, limit=1)
    assert (first["done"], first["remaining"]) == (1, 2)
    lib.score_all(ctx)
    fr = lib.db.query_one("SELECT * FROM FolderReliability")
    assert (fr["matching_refs"], fr["dated_refs"]) == (3, 3) and fr["reliability"] == pytest.approx(0.8)


def test_rescore_after_a_weight_change_moves_photos(lib, ctx):
    scan, scan_pid = lib.add("Scans/1987-07/scan001.jpg", taken=None, camera=None)
    cam, _ = lib.add("2019/IMG_1.jpg", taken="2019-06-14 10:00:00")
    lib.score_all(ctx)
    w = dates.get_score_weights(ctx)
    new = {**w, "level_2_min": 40}
    p = dates.preview_score_weights(ctx, new)
    assert p["photos_rescored"] == 2 and p["moves"] == [{"from_level": 3, "to_level": 2, "count": 1}]
    assert len(p["examples"]) == 1 and dates.get_score_weights(ctx) == w
    saved = dates.set_score_weights(ctx, new)
    assert runtime.jobs().wait(saved["rescore_job_id"]) == "succeeded"
    assert lib.staging(scan)["date_level"] == 2 and lib.staging(cam)["date_level"] == 1
    assert dates.get_score_weights(ctx)["level_2_min"] == 40
    assert lib.db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE target_id = 'score_weights'")[0] == 1
    assert dates.set_score_weights(ctx, new)["rescore_job_id"] is None
    # back to the shipped defaults: stored as '{}' again
    dates.set_score_weights(ctx, w)
    assert lib.db.query_one("SELECT score_weights FROM DatabaseMetadata")[0] == "{}"


def test_rescore_skips_approved_and_updates_archived_pending(lib, ctx):
    a, pa = lib.add("Scans/1987-07/a.jpg", taken=None, camera=None, seed="a")
    b, pb = lib.add("Scans/1987-07/b.jpg", taken=None, camera=None, seed="b")
    lib.score_all(ctx)
    now = utc_now()
    lib.db.write(lambda c: (
        c.execute("UPDATE ImportStaging SET status = 'Approved' WHERE id = ?", (a,)),
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, photo_id, date_score, date_level, "
                  "date_precision) VALUES ('hb', 1, 'b.jpg', ?, 45, 3, 'month')", (pb,)),
        c.execute("INSERT INTO UnreliableDates (file_hash, source_path, photo_id, review_status, date_level) "
                  "VALUES ('hb', 'x', ?, 'Pending', 3)", (pb,))))
    lib.db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET score_weights = ?",
                                     (json.dumps({"level_2_min": 40}),)))
    job = dates.start_rescore(ctx, photo_ids=[pa, pb, 999])
    assert runtime.jobs().wait(job) == "succeeded"
    result = runtime.jobs().get_job(ctx, job)["result"]
    assert (result["changed"], result["skipped"], [f["id"] for f in result["failed"]]) == (1, 1, [999])
    assert lib.db.query_one("SELECT date_level FROM UniquePhotos WHERE photo_id = ?", (pb,))[0] == 2
    assert lib.staging(a)["date_level"] == 3
    assert lib.db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE target_type = 'photo' AND field = 'date_level'")[0] == 1


def test_start_rescore_unknown_session(lib, ctx):
    with pytest.raises(ServiceError) as e:
        dates.start_rescore(ctx, session_id="nope")
    assert e.value.code is ErrorCode.NOT_FOUND


def test_profiles_are_stored_and_audited(lib, ctx):
    dates.create_score_profile(ctx, "Old scans", {**dates.get_score_weights(ctx), "names_cap": 70})
    names = [p["name"] for p in dates.list_score_profiles(ctx)["items"]]
    assert names == ["Standard", "Old scans"]
    page = dates.list_score_profiles(ctx, page_size=1)
    assert dates.list_score_profiles(ctx, cursor=page["next_cursor"])["items"][0]["weights"]["names_cap"] == 70
    with pytest.raises(ServiceError) as e:
        dates.create_score_profile(ctx, "standard")
    assert e.value.code is ErrorCode.CONFLICT
    dates.delete_score_profile(ctx, "OLD SCANS")
    assert lib.db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE target_id = 'score_profiles'")[0] == 2


def test_clock_shift_batch_against_gps(lib, ctx):
    for i in range(4):
        lib.add(f"Trip/IMG_{i}.jpg", taken=f"2013-07-2{i} 12:00:00", offset="+00:00", camera=("Canon", "EOS 7D"),
                extra={"GPS:GPSDateStamp": f"2014:07:2{i}", "GPS:GPSTimeStamp": "12:00:00"})
    lib.score_all(ctx)
    page = dates.find_clock_shift_batches(ctx, session_id=SESSION)
    assert len(page["items"]) == 1
    b = page["items"][0]
    assert (b["camera"], b["shift"], b["reference"], b["photo_count"]) == ("Canon EOS 7D", {"years": 1}, "gps", 4)


def test_review_accuracy(lib, ctx):
    _, pid = lib.add("x/a.jpg")
    rows = [("Approved", 2, None, None), ("Corrected", 2, "2001-01-01", None), ("Pending", 3, None, None),
            ("Archived", 1, None, "spot_check"), ("Approved", 1, None, "date_level_1")]
    lib.db.write(lambda c: (
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, photo_id) VALUES ('h', 1, 'a', ?)", (pid,)),
        [c.execute("INSERT INTO UnreliableDates (file_hash, source_path, review_status, date_level, corrected_date, "
                   "flag_reason) VALUES ('h', 'x', ?, ?, ?, ?)", r) for r in rows]))
    acc = {a["level"]: a for a in dates.get_review_accuracy(ctx)}
    assert (acc[1]["decided"], acc[1]["accepted_unchanged"]) == (1, 1)
    assert (acc[2]["decided"], acc[2]["accepted_unchanged"], acc[2]["rate"]) == (2, 1, 0.5)
    assert acc[3]["rate"] is None and acc[5]["decided"] == 0

