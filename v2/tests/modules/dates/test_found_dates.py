"""Dates found beside a photo whose EXIF was stripped (CC-057): a timestamp file name and Mylio's display copy.

Every file is made here with tests/photo_factory.py (Pillow and ExifTool); the stripped "originals" have no
date of their own, only a file date, as an Apple Photos export through Mylio leaves them.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.dates import _evidence as ev
from core.dates import _found
from core.dates import service as dates
from core.db import create_database
from core.db.connection import utc_now
from core.imports import _read
from core.imports import service as imports
from core.shared import exiftool, fakes, runtime
from tests.photo_factory import make_photo

SESSION = "2026-12-01_001"
TODAY = date(2026, 12, 18)
EXPORT_DAY = "2025-11-26 09:00:00"          # the file date every stripped file has: the export day
APPLE = "758995815.870493"                   # 2025-01-19 16:10:15 UTC
pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is not installed")


# -- the names alone ---------------------------------------------------------------


def test_apple_core_data_name():
    assert ev.timestamp_name_date(APPLE, TODAY) == (datetime(2025, 1, 19, 16, 10, 15), "Apple Photos")
    [c] = ev.filename_dates(APPLE + ".jpg", TODAY)
    assert (c.value, c.precision, c.key, c.utc_offset, c.role) == \
        ("2025-01-19T16:10:15", "time", "filename_full", "Z", "candidate")
    assert c.label == "Date in the file name (Apple Photos time, UTC)"


def test_unix_epoch_name():
    for stem in ("WYZE_1737914903.312804", "1737914903", "1737914903.31", "WYZE_1737914903.9829311"):
        assert ev.timestamp_name_date(stem, TODAY) == (datetime(2025, 1, 26, 18, 8, 23), "Unix"), stem
    [c] = ev.filename_dates("WYZE_1737914903.312804.jpg", TODAY)
    assert c.value == "2025-01-26T18:08:23" and c.label == "Date in the file name (Unix time, UTC)"


@pytest.mark.parametrize("stem", [
    "6175551234",                 # a phone number: 2165
    "call 2125551234",            # one inside words
    "5551234567_x1",              # an ID with more after it
    "0012345678",                 # 1970: before 2001
    "999999999.999999",           # Apple time in 2032: after tomorrow
    "12345678.123456",            # 8 digits, not 9
    "IMG_0061", "067e9d22-5867-4ae4-8910-2ac0260149c4", "1737914903_2025",
])
def test_numbers_that_are_not_timestamps(stem):
    assert ev.timestamp_name_date(stem, TODAY) is None
    assert not any("UTC" in c.label for c in ev.filename_dates(stem + ".jpg", TODAY))


def test_a_timestamp_tomorrow_counts_and_the_day_after_does_not():
    tomorrow = int((datetime(2026, 12, 19, 12) - datetime(1970, 1, 1)).total_seconds())
    later = int((datetime(2026, 12, 20, 12) - datetime(1970, 1, 1)).total_seconds())
    assert ev.timestamp_name_date(str(tomorrow), TODAY) is not None
    assert ev.timestamp_name_date(str(later), TODAY) is None


# -- a real database -----------------------------------------------------------------


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def lib(tmp_path):
    """Real dates and imports code, every other module from its stand-in."""
    fakes.reset()
    db = create_database(tmp_path / "lib.db")
    others = {p.parent.name for p in Path(runtime.__file__).parents[1].glob("*/standin.py")} - {"dates", "imports"}
    runtime.start_engine(db, standins=others)
    src = tmp_path / "Mylio" / "Apple Photos" / "iPhone Library"
    src.mkdir(parents=True)
    db.write(lambda c: c.execute("INSERT INTO ImportSession (session_id, start_timestamp, source_directories) "
                                 "VALUES (?, ?, ?)", (SESSION, utc_now(), json.dumps([str(src)]))))
    yield Library(db, src)
    runtime.stop_engine()


def stripped(path: Path, **kw) -> Path:
    """A phone photo whose EXIF is gone: only the export day as its file date."""
    return make_photo(path, taken=None, camera=None, file_time=EXPORT_DAY, **kw)


def display_copy(original: Path, taken: str = "2025-01-19 11:10:15", offset: str | None = "-05:00",
                 suffix: str = "_display.jpeg") -> Path:
    """Mylio's display copy beside it, with the camera's EXIF."""
    return make_photo(original.parent / (original.stem + suffix), taken=taken, camera=("Apple", "iPhone 13"),
                      offset=offset, size=(600, 450), seed=original.name)


class Library:
    def __init__(self, db, src: Path):
        self.db, self.src = db, src

    def add(self, path: Path) -> tuple[int, int]:
        """Record a file as C1 (step 2, with the real read code) and C2 would. Returns (staging_id, photo_id)."""
        mtime = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%dT%H:%M:%SZ")
        now = utc_now()

        def write(c):
            pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
                            (str(path), now)).lastrowid
            sid = c.execute(
                "INSERT INTO ImportStaging (session_id, source_path, original_filename, media_kind, file_size, "
                "os_created, os_modified, group_key, photo_id, file_hash, status, status_timestamp, step) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,'Staged',?,'grouped')",
                (SESSION, str(path), path.name, "photo", path.stat().st_size, mtime, mtime, f"g{pid}", pid,
                 f"h{pid}", now)).lastrowid
            return sid, pid
        sid, pid = self.db.write(write)
        [result] = _read.read_batch([_read.FileToRead(sid, path, [], mtime, mtime, None, [])])
        self.db.write(lambda c: c.executemany(
            "INSERT INTO MetadataEvidence (session_id, staging_id, photo_id, source_path, origin, sidecar_path, "
            "tag_group, tag_name, value, read_timestamp) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(SESSION, sid, pid, str(path), e.origin, e.sidecar_path, e.tag_group, e.tag_name, e.value, now)
             for e in result.evidence if e.value is not None]))
        return sid, pid

    def score_all(self, ctx):
        while dates.run_score_step(ctx, SESSION, limit=10)["remaining"]:
            pass

    def staging(self, sid: int):
        return self.db.query_one("SELECT * FROM ImportStaging WHERE id = ?", (sid,))

    def found(self, ctx, pid: int) -> list[dict]:
        return [r for r in dates.get_date_evidence(ctx, pid)["dates_found"] if r["role"] == "candidate"]


def test_import_scores_an_apple_name(lib, ctx):
    sid, pid = lib.add(stripped(lib.src / f"{APPLE}.jpg"))
    lib.score_all(ctx)
    row = lib.staging(sid)
    assert (row["suggested_date"], row["date_precision"], row["date_score"], row["date_level"]) == \
        ("2025-01-19T16:10:15", "time", 50, 3)
    e = dates.get_date_evidence(ctx, pid)
    assert e["suggested"]["source"] == "filename"
    os_row = [r for r in e["dates_found"] if r["family"] == "os"][0]
    assert os_row["role"] == "limit" and not os_row["is_conflict"]     # the export day comes after: no penalty


def test_import_scores_a_unix_name(lib, ctx):
    sid, _ = lib.add(stripped(lib.src / "WYZE_1737914903.312804.jpg"))
    lib.score_all(ctx)
    assert (lib.staging(sid)["suggested_date"], lib.staging(sid)["date_level"]) == ("2025-01-26T18:08:23", 3)


def test_import_reads_the_display_copy(lib, ctx):
    original = stripped(lib.src / f"{APPLE}.jpg")
    display_copy(original)
    sid, pid = lib.add(original)
    lines = lib.db.query("SELECT tag_name, value, sidecar_path, origin, sidecar_id FROM MetadataEvidence "
                         "WHERE staging_id = ? AND tag_group = 'Sibling'", (sid,))
    assert {r["tag_name"]: r["value"] for r in lines} == {
        "DateTimeOriginal": "2025:01:19 11:10:15", "CreateDate": "2025:01:19 11:10:15",
        "OffsetTimeOriginal": "-05:00", "SiblingFile": f"{APPLE}_display.jpeg"}
    assert all(r["origin"] == "sidecar" and r["sidecar_id"] is None and r["sidecar_path"].endswith("_display.jpeg")
               for r in lines)
    lib.score_all(ctx)
    row = lib.staging(sid)
    assert (row["suggested_date"], row["date_precision"]) == ("2025-01-19T11:10:15", "time")
    assert row["date_score"] == 100 and row["conflicts"] == 0     # 85 for the copy, +15 the name agrees
    e = dates.get_date_evidence(ctx, pid)
    assert {k: e["suggested"][k] for k in ("value", "precision", "source")} == \
        {"value": "2025-01-19T11:10:15", "precision": "time", "source": "sidecar"}
    base = [r for r in e["dates_found"] if r["family"] == "sidecar"][0]
    assert base["label"] == f"Date from a copy beside the original ({APPLE}_display.jpeg)"
    assert base["standalone_value"] == 85 and base["writer"] == "camera"


def test_display_copy_any_case_and_jpg(lib, ctx):
    original = stripped(lib.src / "IMG_0061.JPG")
    display_copy(original, taken="2024-07-04 20:30:00", offset=None, suffix="_Display.JPG")
    sid, _ = lib.add(original)
    lib.score_all(ctx)
    assert (lib.staging(sid)["suggested_date"], lib.staging(sid)["date_level"]) == ("2024-07-04T20:30:00", 2)


def test_no_display_copy_and_a_plain_name_stay_undated(lib, ctx):
    sid, pid = lib.add(stripped(lib.src / "067e9d22-5867-4ae4-8910-2ac0260149c4.jpg"))
    lib.add(stripped(lib.src / "6175551234.jpg", seed="phone"))
    lib.score_all(ctx)
    assert lib.db.query_one("SELECT COUNT(*) FROM MetadataEvidence WHERE tag_group = 'Sibling'")[0] == 0
    assert lib.db.query_one("SELECT COUNT(*) FROM DateEvidence WHERE family IN ('filename', 'sidecar')")[0] == 0
    assert lib.staging(sid)["date_level"] == 5


def test_a_display_copy_is_not_read_for_itself(lib, ctx):
    original = stripped(lib.src / f"{APPLE}.jpg")
    copy = display_copy(original)
    sid, _ = lib.add(copy)
    assert lib.db.query_one("SELECT COUNT(*) FROM MetadataEvidence WHERE staging_id = ? AND tag_group = 'Sibling'",
                            (sid,))[0] == 0
    lib.score_all(ctx)
    assert lib.staging(sid)["suggested_date"] == "2025-01-19T11:10:15"   # its own EXIF


def test_the_files_own_exif_wins(lib, ctx):
    original = make_photo(lib.src / f"{APPLE}.jpg", taken="2019-06-14 10:00:00", camera=("Apple", "iPhone 8"))
    display_copy(original)
    sid, pid = lib.add(original)
    lib.score_all(ctx)
    row = lib.staging(sid)
    assert row["suggested_date"] == "2019-06-14T10:00:00" and row["date_level"] == 4   # the copy disagrees
    assert dates.get_date_evidence(ctx, pid)["suggested"]["source"] == "camera"


# -- photos imported before ----------------------------------------------------------


def archive(lib: Library, sid: int, pid: int, *, source: str = "os", status: str = "Pending",
            taken: str = "2025-11-26T09:00:00", score: int = 10) -> None:
    """File a scored photo as it was filed before 3.0.x knew the clues: dated by its file date, waiting in
    Needs review with the file date as its suggestion."""
    def write(c):
        c.execute("DELETE FROM DateEvidence WHERE photo_id = ? AND family IN ('filename', 'sidecar')", (pid,))
        c.execute("DELETE FROM MetadataEvidence WHERE photo_id = ? AND tag_group = 'Sibling'", (pid,))
        c.execute("UPDATE ImportStaging SET status = 'Archived', step = 'filed' WHERE id = ?", (sid,))
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, source_path, photo_id, create_datetime, "
                  "date_source, date_score, date_level, date_precision) VALUES (?, 1, ?, ?, ?, ?, ?, ?, 5, 'day')",
                  (f"h{pid}", f"f{pid}.jpg", lib.staging(sid)["source_path"], pid, taken, source, score))
        c.execute("INSERT INTO UnreliableDates (file_hash, source_path, photo_id, review_status, date_score, "
                  "date_level, suggested_date, suggested_precision, suggested_is_limit, date_source) "
                  "VALUES (?, 'x', ?, ?, ?, 5, '2025-11-26', 'day', 1, 'os')", (f"h{pid}", pid, status, score))
    lib.db.write(write)


def review(lib: Library, pid: int):
    return lib.db.query_one("SELECT * FROM UnreliableDates WHERE photo_id = ? ORDER BY id DESC LIMIT 1", (pid,))


def test_photos_imported_before_wait_in_review_with_the_date_found(lib, ctx):
    named = stripped(lib.src / f"{APPLE}.jpg")
    beside = stripped(lib.src / "IMG_0061.JPG", seed="b")
    plain = stripped(lib.src / "IMG_0062.JPG", seed="c")
    mine = stripped(lib.src / "WYZE_1737914903.312804.jpg", seed="d")
    ids = {name: lib.add(p) for name, p in (("named", named), ("beside", beside), ("plain", plain), ("mine", mine))}
    lib.score_all(ctx)
    for name, (sid, pid) in ids.items():
        archive(lib, sid, pid, **({"source": "operator", "status": "Corrected", "taken": "2020-02-02",
                                   "score": 100} if name == "mine" else {}))
    display_copy(beside, taken="2024-07-04 20:30:00", offset=None)    # Mylio's copy: there now, read only now
    before = {p: p.stat().st_mtime for p in lib.src.iterdir()}

    result = _found.find(ctx)
    assert {k: result[k] for k in ("looked_at", "from_names", "from_copies", "found")} == \
        {"looked_at": 3, "from_names": 1, "from_copies": 1, "found": 2}
    assert runtime.jobs().wait(result["rescore_job_id"]) == "succeeded"

    r = review(lib, ids["named"][1])
    assert (r["review_status"], r["suggested_date"], r["suggested_precision"], r["suggested_is_limit"],
            r["date_source"], r["date_score"], r["date_level"]) == \
        ("Pending", "2025-01-19T16:10:15", "time", 0, "filename", 50, 3)
    r = review(lib, ids["beside"][1])
    assert (r["suggested_date"], r["date_source"], r["date_level"]) == ("2024-07-04T20:30:00", "sidecar", 2)
    assert review(lib, ids["plain"][1])["suggested_date"] == "2025-11-26"
    # the archive date waits for the operator; the operator's own date is never touched
    dated = {row["photo_id"]: (row["create_datetime"], row["date_source"])
             for row in lib.db.query("SELECT * FROM UniquePhotos")}
    assert dated[ids["named"][1]] == ("2025-11-26T09:00:00", "os")
    assert dated[ids["mine"][1]] == ("2020-02-02", "operator")
    r = review(lib, ids["mine"][1])
    assert (r["review_status"], r["suggested_date"]) == ("Corrected", "2025-11-26")
    assert {p: p.stat().st_mtime for p in lib.src.iterdir() if p in before} == before   # sources only read

    # again: nothing new to find, nothing read twice, no job
    evidence = lib.db.query_one("SELECT COUNT(*) FROM MetadataEvidence")[0]
    again = _found.find(ctx)
    assert (again["looked_at"], again["found"], again["rescore_job_id"]) == (1, 0, None)
    assert lib.db.query_one("SELECT COUNT(*) FROM MetadataEvidence")[0] == evidence


def test_a_level_1_suggestion_still_waits_in_review(lib, ctx):
    original = stripped(lib.src / f"{APPLE}.jpg")
    sid, pid = lib.add(original)
    lib.score_all(ctx)
    archive(lib, sid, pid)
    display_copy(original)                       # copy and name agree: 100, Level 1
    job = _found.find(ctx)["rescore_job_id"]
    assert runtime.jobs().wait(job) == "succeeded"
    r = review(lib, pid)
    assert (r["suggested_date"], r["date_score"], r["date_level"]) == ("2025-01-19T11:10:15", 100, 2)


def test_a_disk_not_plugged_in_gives_nothing(lib, ctx):
    original = stripped(lib.src / "IMG_0070.JPG")
    sid, pid = lib.add(original)
    lib.score_all(ctx)
    archive(lib, sid, pid)
    lib.db.write(lambda c: c.execute("UPDATE ImportStaging SET source_path = ? WHERE id = ?",
                                     ("/no/such/disk/IMG_0070.JPG", sid)))
    assert imports.run_read_siblings(ctx, [pid]) == []
    assert _found.find(ctx)["found"] == 0


def test_read_siblings_checks_its_input(lib, ctx):
    from core.contracts.errors import ErrorCode, ServiceError
    for bad in ("1", [True], [1.5], list(range(10_001))):
        with pytest.raises(ServiceError) as e:
            imports.run_read_siblings(ctx, bad)
        assert e.value.code is ErrorCode.INVALID_INPUT
