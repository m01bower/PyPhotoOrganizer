"""An import reads only the sources it is given; Stop takes effect within about 2 seconds in every
stage and leaves nothing half done; a stopped import never marks a source it did not read as
imported; and every outcome (nothing found, all already in the archive) is in the result.
Generated files only (tests/photo_factory.py)."""
from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

import core.archive.service as archive
import core.copies.service as copies
import core.filters.service as filters
from core.db import create_database
from core.imports import _job, _read, _scan, service as imports
from core.jobs import service as jobs
from core.shared import fakes, runtime
from tests.modules.imports.conftest import add_archive_root
from tests.photo_factory import make_photo

STOP_WITHIN = 2.0


def _many(folder: Path, n: int) -> Path:
    """n small photos: one generated JPEG, copied under n names (enough files for a slow stage)."""
    first = make_photo(folder / "IMG_0000.jpg", size=(64, 48))
    for i in range(1, n):
        shutil.copyfile(first, folder / f"IMG_{i:04d}.jpg")
    return folder


def _session_rows(sid: str) -> dict[str, int]:
    return {r[0]: r[1] for r in runtime.db().query(
        "SELECT step, COUNT(*) FROM ImportStaging WHERE session_id = ? GROUP BY step", (sid,))}


def _stop_and_time(ctx, job_id: int, reached: threading.Event) -> float:  # type: ignore[no-untyped-def]
    assert reached.wait(30), "the import never reached the stage"
    asked = time.monotonic()
    jobs.cancel_job(ctx, job_id)
    assert runtime.jobs().wait(job_id, timeout=30) == "cancelled"
    return time.monotonic() - asked


# -- which sources an import reads ------------------------------------------------------------


def test_an_import_reads_only_the_source_it_is_given(engine, ctx, tmp_path):
    make_photo(tmp_path / "Old" / "IMG_1.jpg")
    make_photo(tmp_path / "Older" / "IMG_2.jpg")
    make_photo(tmp_path / "New" / "IMG_3.jpg")
    saved = [imports.add_import_source(ctx, str(tmp_path / n), kind="folder")["root_id"] for n in ("Old", "Older")]
    new = imports.add_import_source(ctx, str(tmp_path / "New"), kind="folder")["root_id"]
    assert all(r[0] == 1 for r in engine.query("SELECT COALESCE(enabled, 1) FROM SourceDirectories"))

    job_id = imports.start_import(ctx, {"sources": [{"root_id": new}]})
    assert runtime.jobs().wait(job_id) == "succeeded"
    [sid] = jobs.get_job(ctx, job_id)["result"]["session_ids"]
    assert imports.get_import_session(ctx, sid)["source_root_id"] == new
    assert {s["source_root_id"] for s in imports.list_import_sessions(ctx)["items"]} == {new}

    # looking in the saved folders as well is its own choice: they are named in the request
    both = imports.start_import(ctx, {"sources": [{"root_id": new}, *({"root_id": r} for r in saved)]})
    assert runtime.jobs().wait(both) == "succeeded"
    sids = jobs.get_job(ctx, both)["result"]["session_ids"]
    assert sorted(imports.get_import_session(ctx, s)["source_root_id"] for s in sids) == sorted([new, *saved])


# -- Stop in every stage ------------------------------------------------------------------------


def test_stop_while_looking_for_files(engine, ctx, tmp_path, monkeypatch):
    rid = imports.add_import_source(ctx, str(_many(tmp_path / "Card", 300)), kind="card")["root_id"]
    reached = threading.Event()
    classify = _scan._classify

    def slow(name, opts):  # type: ignore[no-untyped-def]
        reached.set()
        time.sleep(0.02)                   # a slow network drive: 300 files take 6 s to list
        return classify(name, opts)
    monkeypatch.setattr(_scan, "_classify", slow)
    job_id = imports.start_import(ctx, {"sources": [{"root_id": rid}]})
    assert _stop_and_time(ctx, job_id, reached) < STOP_WITHIN
    sid = engine.query_one("SELECT session_id FROM ImportSession WHERE job_id = ?", (job_id,))[0]
    assert imports.get_import_session(ctx, sid)["state"] == "cancelled"
    assert _session_rows(sid) == {}                       # nothing half written
    assert imports.list_import_sources(ctx)["items"][0]["last_imported"] is None


def test_stop_while_reading(engine, ctx, tmp_path, monkeypatch):
    rid = imports.add_import_source(ctx, str(_many(tmp_path / "Card", 300)), kind="card")["root_id"]
    reached = threading.Event()

    def slow(files):  # type: ignore[no-untyped-def]
        reached.set()
        time.sleep(0.05 * len(files))      # large HEIC files on a slow disk: 15 s for all of them
        return [_read.ReadResult(f.staging_id, f.path) for f in files]
    monkeypatch.setattr(_read, "read_batch", slow)
    job_id = imports.start_import(ctx, {"sources": [{"root_id": rid}]})
    assert _stop_and_time(ctx, job_id, reached) < STOP_WITHIN
    sid = engine.query_one("SELECT session_id FROM ImportSession WHERE job_id = ?", (job_id,))[0]
    rows = _session_rows(sid)
    assert set(rows) <= {"found", "read"} and rows.get("found", 0) > 0 and sum(rows.values()) == 300
    assert imports.get_import_session(ctx, sid)["state"] == "cancelled"
    # the files never read are new again for the next import
    assert imports.list_import_sources(ctx)["items"][0]["new_photo_count"] == 300


def test_stop_while_finding_copies(engine, ctx, tmp_path, monkeypatch):
    rid = imports.add_import_source(ctx, str(_many(tmp_path / "Card", 200)), kind="card")["root_id"]
    reached = threading.Event()
    calls: list[int] = []

    def slow_hash(ctx, session_id, limit=100):  # type: ignore[no-untyped-def]
        reached.set()
        calls.append(limit)
        db = runtime.db()
        ids = [r[0] for r in db.query("SELECT id FROM ImportStaging WHERE session_id = ? AND status = 'Staged' "
                                      "AND step IN ('read', 'filtered') ORDER BY id LIMIT ?", (session_id, limit))]
        time.sleep(0.04 * len(ids))        # hashing large files: 100 files take 4 s
        db.write(lambda c: c.executemany("UPDATE ImportStaging SET step = 'hashed' WHERE id = ?", [(i,) for i in ids]))
        left = db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND status = 'Staged' "
                            "AND step IN ('read', 'filtered')", (session_id,))[0]
        return {"done": len(ids), "remaining": left, "failed": []}
    monkeypatch.setattr(copies, "run_hash_step", slow_hash)
    job_id = imports.start_import(ctx, {"sources": [{"root_id": rid}]})
    assert _stop_and_time(ctx, job_id, reached) < STOP_WITHIN
    assert max(calls) < 100                               # the batch follows the pace, not a fixed 100
    sid = engine.query_one("SELECT session_id FROM ImportSession WHERE job_id = ?", (job_id,))[0]
    rows = _session_rows(sid)
    assert rows.get("hashed", 0) > 0 and rows.get("read", 0) + rows.get("filtered", 0) > 0   # stopped part way


def test_a_stopped_import_does_not_mark_an_unread_source_as_imported(engine, ctx, tmp_path, monkeypatch):
    first = imports.add_import_source(ctx, str(_many(tmp_path / "Old", 50)), kind="folder")["root_id"]
    make_photo(tmp_path / "New" / "IMG_9.jpg")
    second = imports.add_import_source(ctx, str(tmp_path / "New"), kind="folder")["root_id"]
    reached, read_batch = threading.Event(), _read.read_batch

    def slow(files):  # type: ignore[no-untyped-def]
        reached.set()
        time.sleep(0.05 * len(files))
        return [_read.ReadResult(f.staging_id, f.path) for f in files]
    monkeypatch.setattr(_read, "read_batch", slow)
    job_id = imports.start_import(ctx, {"sources": [{"root_id": first}, {"root_id": second}]})
    _stop_and_time(ctx, job_id, reached)
    last = {s["root_id"]: s["last_imported"] for s in imports.list_import_sources(ctx)["items"]}
    assert last == {first: None, second: None}
    unread = engine.query_one("SELECT session_id FROM ImportSession WHERE job_id = ? AND source_directories = ?",
                              (job_id, f"[{second}]"))[0]
    assert imports.get_import_session(ctx, unread)["state"] == "cancelled"
    assert _session_rows(unread) == {}

    # the next import of the new folder reads it: one file found
    monkeypatch.setattr(_read, "read_batch", read_batch)
    again = imports.start_import(ctx, {"sources": [{"root_id": second}]})
    assert runtime.jobs().wait(again) == "succeeded"
    [sid] = jobs.get_job(ctx, again)["result"]["session_ids"]
    assert imports.get_import_session(ctx, sid)["totals"]["found"] == 1
    assert {s["root_id"]: s["last_imported"] for s in imports.list_import_sources(ctx)["items"]}[second]


# -- every module real: the result of an import with nothing new ---------------------------------


@pytest.fixture
def real(tmp_path):
    fakes.reset()
    runtime.start_engine(create_database(tmp_path / "real.db"), standins=set())
    add_archive_root(runtime.db(), tmp_path / "archive")
    yield runtime.db()
    runtime.stop_engine()


def _import(ctx, root_id: int) -> dict:  # type: ignore[no-untyped-def, type-arg]
    job_id = imports.start_import(ctx, {"sources": [{"root_id": root_id}], "skip_folder_names": []})
    assert runtime.jobs().wait(job_id, timeout=120) == "succeeded", jobs.get_job(ctx, job_id)
    [sid] = jobs.get_job(ctx, job_id)["result"]["session_ids"]
    return imports.get_import_session(ctx, sid)


def _trip(folder: Path) -> Path:
    for i in range(3):
        make_photo(folder / f"IMG_{i:04d}.jpg", taken=f"2019-06-{10 + i} 10:00:00")
    return folder


def test_an_empty_folder_finds_nothing_and_says_so(real, ctx, tmp_path):
    (tmp_path / "Empty").mkdir()
    rid = imports.add_import_source(ctx, str(tmp_path / "Empty"), kind="folder")["root_id"]
    s = _import(ctx, rid)
    assert s["state"] == "finished" and s["totals"]["found"] == 0 and s["totals"]["added"] == 0
    assert imports.get_import_settings(ctx)["file_endings"]         # what the screen says it looked for


def test_a_folder_of_photos_already_in_the_archive_reports_them(real, ctx, tmp_path):
    first = _import(ctx, imports.add_import_source(ctx, str(_trip(tmp_path / "Trip")), kind="folder")["root_id"])
    assert first["totals"]["added"] == 3
    shutil.copytree(tmp_path / "Trip", tmp_path / "Trip duplicates")
    rid = imports.add_import_source(ctx, str(tmp_path / "Trip duplicates"), kind="folder")["root_id"]
    again = _import(ctx, rid)
    t = again["totals"]
    assert (t["found"], t["added"], t["waiting"], t["already_in_archive"]) == (3, 0, 0, 3)
    dupes = [f for f in imports.list_import_files(ctx, again["session_id"])["items"] if f["already_in_archive"]]
    assert sorted(f["photo_id"] for f in dupes) == sorted(
        f["photo_id"] for f in imports.list_import_files(ctx, first["session_id"], status="Archived")["items"])


def test_just_imported_shows_the_new_photos_of_the_latest_import(real, ctx, tmp_path):
    s = _import(ctx, imports.add_import_source(ctx, str(_trip(tmp_path / "Trip")), kind="folder")["root_id"])
    recent = filters.get_node_filter(ctx, "library:recent")
    shown = {p["photo_id"] for p in filters.list_photos(ctx, recent, page_size=50)["items"]}
    archived = {f["photo_id"] for f in imports.list_import_files(ctx, s["session_id"], status="Archived")["items"]}
    assert shown == archived and len(shown) == 3


def test_stop_while_filing_leaves_only_checked_copies(real, ctx, tmp_path, monkeypatch):
    rid = imports.add_import_source(ctx, str(_trip(tmp_path / "Trip")), kind="folder")["root_id"]
    reached, file_step = threading.Event(), archive.run_file_step

    def slow(ctx, session_id, limit=100):  # type: ignore[no-untyped-def]
        out = file_step(ctx, session_id, 1)
        reached.set()
        time.sleep(0.3)
        return out
    monkeypatch.setattr(archive, "run_file_step", slow)
    job_id = imports.start_import(ctx, {"sources": [{"root_id": rid}], "skip_folder_names": []})
    assert _stop_and_time(ctx, job_id, reached) < STOP_WITHIN
    db = runtime.db()
    sid = db.query_one("SELECT session_id FROM ImportSession WHERE job_id = ?", (job_id,))[0]
    copies_made = [p for p in (tmp_path / "archive").rglob("*.jpg")]
    assert copies_made                                                     # filing had begun
    for copy in copies_made:                                               # every copy there is whole
        with Image.open(copy) as img:
            img.load()                                                     # a cut-off copy fails to decode
    filed = db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND status = 'Archived'", (sid,))[0]
    assert len(copies_made) == filed                                       # no copy without its record
    assert db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND status = 'Archived'",
                        (sid,))[0] < 3
    for f in (tmp_path / "Trip").iterdir():                              # the source is untouched
        assert f.is_file()
