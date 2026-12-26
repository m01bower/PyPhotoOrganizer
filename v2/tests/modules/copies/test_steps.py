"""C2 rules on real files: filter, hash and group steps, and the lists they feed.

C1 is not built yet, so `_import` plays steps 1 and 2: it makes the session, one
ImportStaging row per file at step 'read', and the evidence ExifTool reads.
Every other module is served from its stand-in.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.copies import service as copies
from core.db import create_database
from core.db.connection import utc_now
from core.shared import exiftool, runtime
from tests.photo_factory import make_photo, make_video

OTHERS = {"imports", "dates", "merge", "archive", "images", "filewriter", "similar", "storage", "audit"}


@pytest.fixture
def engine(tmp_path):
    db = create_database(tmp_path / "c2.db")
    runtime.start_engine(db, standins=OTHERS)
    yield db
    runtime.stop_engine()


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


def _import(db, files: list[Path], session_id: str = "s1", review: bool = False) -> dict[str, int]:
    """Steps 1 and 2 as C1 will do them. Returns file_id by file name."""
    tags = exiftool.read_tags(files)
    now = utc_now()

    def write(conn):
        conn.execute("INSERT INTO ImportSession (session_id, start_timestamp, review_before_archive) VALUES (?, ?, ?)",
                     (session_id, now, int(review)))
        ids = {}
        for f, t in zip(files, tags):
            kind = "video" if f.suffix.lower() in (".mp4", ".mov") else "photo"
            fid = conn.execute(
                "INSERT INTO ImportStaging (session_id, source_path, original_filename, media_kind, file_size, "
                "status, status_timestamp, step) VALUES (?, ?, ?, ?, ?, 'Staged', ?, 'read')",
                (session_id, str(f), f.name, kind, f.stat().st_size, now)).lastrowid
            ids[f.name] = fid
            for key, value in t.items():
                if ":" not in key:
                    continue
                group, name = key.split(":", 1)
                conn.execute("INSERT INTO MetadataEvidence (session_id, staging_id, source_path, origin, tag_group, "
                             "tag_name, value, read_timestamp) VALUES (?, ?, ?, 'file', ?, ?, ?, ?)",
                             (session_id, fid, str(f), group, name, json.dumps(value) if isinstance(value, list)
                              else str(value), now))
        return ids

    return db.write(write)


def _run_steps(ctx, session_id: str = "s1") -> None:
    for step in (copies.run_filter_step, copies.run_hash_step, copies.run_group_step):
        while step(ctx, session_id, limit=2)["remaining"]:
            pass


def _row(db, fid: int):
    return db.query_one("SELECT * FROM ImportStaging WHERE id = ?", (fid,))


def test_identical_and_resaved_copies_share_one_photo(engine, ctx, tmp_path):
    a = make_photo(tmp_path / "card/a.jpg", seed="beach")
    b = tmp_path / "backup/a.jpg"
    b.parent.mkdir()
    b.write_bytes(a.read_bytes())                                            # identical file
    c = make_photo(tmp_path / "phone/a_copy.jpg", seed="beach", taken="2019-06-14 10:00:09")  # same pixels, other bytes
    d = make_photo(tmp_path / "card/other.jpg", seed="mountain")
    _import(engine, [a, b, c, d])
    _run_steps(ctx)
    ra, rb, rc, rd = (engine.query_one("SELECT * FROM ImportStaging WHERE source_path = ?", (str(f),))
                      for f in (a, b, c, d))
    assert {r["step"] for r in (ra, rb, rc, rd)} == {"grouped"}
    assert ra["file_hash"] == rb["file_hash"] != rc["file_hash"]
    assert ra["content_hash"] == rc["content_hash"] == ra["group_key"] == rc["group_key"]
    assert ra["photo_id"] == rb["photo_id"] == rc["photo_id"] != rd["photo_id"]
    assert rd["group_key"] == rd["file_hash"]                                # a single file keys on its own hash
    assert engine.query_one("SELECT COUNT(*) FROM PhotoIds")[0] == 2
    groups = copies.list_copy_groups(ctx, "s1")["items"]
    assert [(g["photo_id"], g["copy_count"], g["already_in_archive"]) for g in groups] == [(ra["photo_id"], 3, False)]
    assert {m["file_id"] for m in copies.get_copy_group(ctx, ra["photo_id"])["members"]} == \
        {ra["id"], rb["id"], rc["id"]}
    assert copies.get_copy_group(ctx, rd["photo_id"])["copy_count"] == 1


def test_filter_leaves_out_icons_but_not_camera_photos_or_videos(engine, ctx, tmp_path):
    icon = make_photo(tmp_path / "web/favicon.png", camera=None, taken=None, size=(64, 64))
    square = make_photo(tmp_path / "web/pic.png", camera=None, taken=None, size=(200, 200))
    small_camera = make_photo(tmp_path / "card/thumb_IMG1.jpg", size=(640, 480))   # small, name pattern, but a camera
    video = make_video(tmp_path / "card/clip.mp4")
    ids = _import(engine, [icon, square, small_camera, video])
    _run_steps(ctx)
    assert _row(engine, ids["favicon.png"])["status"] == "Filtered"
    assert _row(engine, ids["pic.png"])["status"] == "Filtered"
    assert _row(engine, ids["thumb_IMG1.jpg"])["status"] == "Staged"
    v = _row(engine, ids["clip.mp4"])
    assert v["status"] == "Staged" and v["step"] == "grouped" and v["content_hash"] is None and v["photo_id"]
    assert _row(engine, ids["favicon.png"])["photo_id"] is None              # filtered files go no further
    log = {r["source_path"].rsplit("/", 1)[-1]: (r["operation"], r["filter_reason"])
           for r in engine.query("SELECT * FROM FileProcessingLog")}
    assert log["favicon.png"] == ("skip_filtered", "filename_pattern")
    assert log["pic.png"] == ("skip_filtered", "file_size_too_small")
    assert log["thumb_IMG1.jpg"] == ("kept_by_camera", None)


def test_camera_override_off_and_filter_settings(engine, ctx, tmp_path):
    copies.update_photo_filter_settings(ctx, {"camera_overrides_size": False, "min_file_size": 0,
                                              "excluded_name_patterns": ["Logo", " logo "]})
    assert copies.get_photo_filter_settings(ctx)["excluded_name_patterns"] == ["logo"]
    stored = engine.query_one("SELECT photo_filter, camera_overrides_size FROM DatabaseMetadata")
    assert json.loads(stored[0]) == {"min_file_size": 0, "excluded_name_patterns": ["logo"]} and stored[1] == 0
    audited = engine.query_one("SELECT COUNT(*) FROM ChangeLog WHERE target_type = 'setting'")[0]
    copies.update_photo_filter_settings(ctx, {"min_file_size": 0})            # no change, no record
    assert engine.query_one("SELECT COUNT(*) FROM ChangeLog WHERE target_type = 'setting'")[0] == audited == 3
    tiny = make_photo(tmp_path / "card/IMG2.jpg", size=(300, 200))       # a camera's, but the override is off
    ids = _import(engine, [tiny])
    _run_steps(ctx)
    row = engine.query_one("SELECT filter_reason FROM FileProcessingLog WHERE source_path = ?", (str(tiny),))
    assert _row(engine, ids["IMG2.jpg"])["status"] == "Filtered" and row[0] == "dimensions_out_of_range"


def test_copy_of_an_archived_photo_takes_its_id(engine, ctx, tmp_path):
    archived = make_photo(tmp_path / "archive/2019/x.jpg", seed="lake")
    again = make_photo(tmp_path / "card/x2.jpg", seed="lake", taken="2019-06-14 10:00:30")  # same pixels
    from core.copies._hashing import fingerprint
    fp = fingerprint(archived, False, False)

    def seed(conn):
        conn.execute("INSERT INTO ImportSession (session_id, start_timestamp) VALUES ('old', ?)", (utc_now(),))
        pid = conn.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
                           (fp.file_hash, utc_now())).lastrowid
        conn.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, content_hash, relative_path, photo_id, "
                     "import_session_id) VALUES (?, 1, 'x.jpg', ?, '2019/x.jpg', ?, 'old')",
                     (fp.file_hash, fp.content_hash, pid))
        return pid

    pid = engine.write(seed)
    ids = _import(engine, [again])
    _run_steps(ctx)
    row = _row(engine, ids["x2.jpg"])
    assert row["photo_id"] == pid and row["group_key"] == fp.file_hash
    assert engine.query_one("SELECT COUNT(*) FROM PhotoIds")[0] == 1
    dup = engine.query_one("SELECT * FROM DuplicateMapping")
    assert dup["original_hash"] == fp.file_hash and dup["original_path"] == "2019/x.jpg"
    assert dup["duplicate_source_path"] == str(again)
    log = engine.query_one("SELECT * FROM FileProcessingLog WHERE operation = 'duplicate detected'")
    assert log["content_duplicate_of_hash"] == fp.file_hash and log["duplicate_of_hash"] is None
    groups = copies.list_copy_groups(ctx, "s1", already_in_archive=True)["items"]
    assert [g["photo_id"] for g in groups] == [pid] and groups[0]["kept_file_id"] is None
    assert copies.list_copy_groups(ctx, "s1", already_in_archive=False)["items"] == []
    assert copies.list_copy_groups(ctx, already_in_archive=True)["total"] == 1


def test_burst_is_grouped_as_similar_shots_when_review_is_on(engine, ctx, tmp_path):
    one = make_photo(tmp_path / "card/b1.jpg", seed="burst", taken="2019-06-14 10:00:00")
    two = make_photo(tmp_path / "card/b2.jpg", seed="burst", size=(1000, 750), taken="2019-06-14 10:00:02")
    other = make_photo(tmp_path / "card/b3.jpg", seed="different", taken="2019-06-14 10:00:03")
    late = make_photo(tmp_path / "card/b4.jpg", seed="burst", size=(1100, 825), taken="2019-06-14 12:00:00")
    ids = _import(engine, [one, two, other, late], review=True)
    _run_steps(ctx)
    page = copies.list_import_similar_groups(ctx, "s1")
    assert page["total"] == 1
    g = page["items"][0]
    pids = {_row(engine, ids[n])["photo_id"] for n in ("b1.jpg", "b2.jpg")}
    assert {m["photo_id"] for m in g["members"]} == pids and len(pids) == 2
    assert g["suggested_photo_id"] in pids and g["status"] == "open" and not g["looks_like_archived"]
    assert all(m["closeness_bits"] <= 10 and not m["in_archive"] for m in g["members"])
    assert copies.run_group_step(ctx, "s1")["remaining"] == 0                  # called again: nothing twice
    assert engine.query_one("SELECT COUNT(*) FROM SimilarGroups")[0] == 1


def test_no_similar_groups_with_review_off_or_feature_off(engine, ctx, tmp_path):
    a = make_photo(tmp_path / "card/b1.jpg", seed="burst")
    b = make_photo(tmp_path / "card/b2.jpg", seed="burst", size=(1000, 750), taken="2019-06-14 10:00:01")
    _import(engine, [a, b])
    _run_steps(ctx)
    assert copies.list_import_similar_groups(ctx, "s1")["items"] == []
    assert engine.query_one("SELECT COUNT(*) FROM SimilarGroups")[0] == 0
    engine.write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = '[]'"))
    with pytest.raises(ServiceError) as e:
        copies.list_import_similar_groups(ctx, "s1")
    assert e.value.code is ErrorCode.NOT_AVAILABLE


def test_grouping_waits_for_every_file_to_be_hashed(engine, ctx, tmp_path):
    files = [make_photo(tmp_path / f"card/p{i}.jpg", seed=f"p{i}") for i in range(3)]
    _import(engine, files)
    copies.run_filter_step(ctx, "s1", limit=10)
    assert copies.run_hash_step(ctx, "s1", limit=1) == {"done": 1, "remaining": 2, "failed": []}
    assert copies.run_group_step(ctx, "s1") == {"done": 0, "remaining": 3, "failed": []}
    copies.run_hash_step(ctx, "s1", limit=10)
    assert copies.run_group_step(ctx, "s1")["done"] == 3


def test_an_unreadable_file_fails_alone(engine, ctx, tmp_path):
    good = make_photo(tmp_path / "card/ok.jpg")
    gone = make_photo(tmp_path / "card/gone.jpg", seed="gone")
    ids = _import(engine, [good, gone])
    copies.run_filter_step(ctx, "s1")
    gone.unlink()
    progress = copies.run_hash_step(ctx, "s1")
    assert progress["done"] == 1 and [f["id"] for f in progress["failed"]] == [ids["gone.jpg"]]
    row = _row(engine, ids["gone.jpg"])
    assert row["step"] == "failed" and row["problem"]
    assert copies.run_group_step(ctx, "s1")["done"] == 1


def test_errors(engine, ctx):
    for fn in (copies.run_filter_step, copies.run_hash_step, copies.run_group_step):
        with pytest.raises(ServiceError) as e:
            fn(ctx, "nope")
        assert e.value.code is ErrorCode.NOT_FOUND
    with pytest.raises(ServiceError) as e:
        copies.list_copy_groups(ctx, cursor="garbage!!")
    assert e.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(ServiceError) as e:
        copies.get_copy_group(ctx, 42)
    assert e.value.code is ErrorCode.NOT_FOUND
