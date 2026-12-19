"""C7 real code: thumbnails from real JPEG, PNG, HEIC and TIFF files under a temporary archive root."""
from __future__ import annotations

import hashlib
import io
import json

import pytest
from PIL import Image

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.db.connection import utc_now
from core.images import _cache
from core.images import service as images
from core.shared import fakes, runtime, storage
from tests.photo_factory import make_photo


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def archive(tmp_path, monkeypatch):
    """A real engine with one archive root on this machine; returns a helper that files a photo."""
    monkeypatch.setenv(_cache.CACHE_ENV, str(tmp_path / "thumbs"))
    fakes.reset()
    db = create_database(tmp_path / "real.db")
    runtime.start_engine(db, standins=set())
    root = tmp_path / "archive"
    root.mkdir()
    now = utc_now()
    root_id = db.write(lambda c: c.execute(
        "INSERT INTO StorageRoots (kind, name, created_timestamp) VALUES ('archive', 'Archive', ?)", (now,)).lastrowid)
    db.write(lambda c: c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                                 (root_id, storage.machine_id(), str(root))))

    def add(name: str, *, orientation: int | None = None, media_kind: str = "photo", **kw) -> int:  # type: ignore[no-untyped-def]
        path = root / "2019" / name
        if media_kind == "video":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"\x00\x00\x00\x18ftypmp42 not a real movie " + name.encode())
        else:
            make_photo(path, **kw)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()

        def write(c):  # type: ignore[no-untyped-def]
            pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)", (digest, now)).lastrowid
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, root_id) "
                      "VALUES (?,?,?,?,?,?)", (digest, path.stat().st_size, name, f"2019/{name}", pid, root_id))
            if orientation is not None or media_kind == "video":
                c.execute("INSERT INTO PhotoFields (photo_id, media_kind, orientation) VALUES (?,?,?)",
                          (pid, media_kind, orientation or 1))
            return pid
        return int(db.write(write))

    add.db = db  # type: ignore[attr-defined]
    add.root = root  # type: ignore[attr-defined]
    yield add
    runtime.stop_engine()


def _pixels(t) -> Image.Image:  # type: ignore[no-untyped-def]
    return Image.open(io.BytesIO(t["data"])).convert("RGB")


@pytest.mark.parametrize("name", ["a.jpg", "b.png", "c.heic", "d.tif"])
def test_every_format_gives_browser_bytes(archive, ctx, name):
    pid = archive(name, size=(1200, 900))
    for size, long_side in (("phone", 160), ("small", 200), ("medium", 400), ("large", 800)):
        t = images.get_thumbnail(ctx, pid, size)
        assert (t["width"], t["height"]) == (long_side, long_side * 3 // 4)
        if size == "phone":
            assert t["media_type"] == "image/webp" and t["data"][8:12] == b"WEBP"
            assert len(t["data"]) < 15_000
        else:
            assert t["media_type"] == "image/jpeg" and t["data"][:2] == b"\xff\xd8"
    screen = images.get_image(ctx, pid)
    full = images.get_image(ctx, pid, "full")
    assert screen["data"][:2] == full["data"][:2] == b"\xff\xd8"   # never the HEIC/TIFF/PNG original
    assert (full["width"], full["height"]) == (1200, 900) and screen["width"] == 1200


def test_orientation_flag_is_honoured(archive, ctx):
    from_file = archive("turned.jpg", size=(600, 300), extra={"EXIF:Orientation": 6})
    t = images.get_thumbnail(ctx, from_file, "medium")
    assert (t["width"], t["height"]) == (200, 400)
    # the database's flag wins: the operator turned it back upright
    upright = archive("upright.jpg", size=(600, 300), extra={"EXIF:Orientation": 6}, orientation=1)
    assert (images.get_thumbnail(ctx, upright, "medium")["width"]) == 400
    # a HEIC is shown by its container's turn (irot), never by its EXIF flag: this one has no irot box,
    # so its pixels are shown as stored, and the database's flag 1 leaves them so
    heic = archive("turned.heic", size=(600, 300), extra={"EXIF:Orientation": 6}, orientation=1)
    assert images.get_thumbnail(ctx, heic, "medium")["width"] == 400


def test_cache_hit_returns_same_etag_and_bytes(archive, ctx):
    pid = archive("a.jpg")
    first = images.get_thumbnail(ctx, pid, "small")
    (archive.root / "2019" / "a.jpg").unlink()          # a hit never reads the original
    again = images.get_thumbnail(ctx, pid, "small")
    assert again["etag"] == first["etag"] and again["data"] == first["data"]
    assert images.get_thumbnail_cache(ctx)["files"] == 1
    with pytest.raises(ServiceError) as e:
        images.get_thumbnail(ctx, pid, "medium")
    assert e.value.code is ErrorCode.EXTERNAL_FAILED


def test_edit_raises_version_and_changes_address(archive, ctx):
    pid = archive("a.jpg", size=(1200, 900))
    db = archive.db
    before = images.get_thumbnail_address(ctx, pid)
    assert images.run_make_thumbnails(ctx, [pid]) == {"changed": 1, "failed": []}
    assert images.run_make_thumbnails(ctx, [pid]) == {"changed": 0, "failed": []}
    old = images.get_thumbnail(ctx, pid, "medium")
    db.write(lambda c: c.execute(
        "INSERT INTO PhotoEdits (photo_id, position, kind, params, request_id, created_timestamp) "
        "VALUES (?, 1, 'crop', ?, 'r1', ?)",
        (pid, json.dumps({"left": 0, "top": 0, "right": 0.5, "bottom": 1}), utc_now())))
    assert images.run_make_thumbnails(ctx, [pid])["changed"] == 1
    after = images.get_thumbnail_address(ctx, pid)
    assert after["thumbnail_version"] == before["thumbnail_version"] + 1
    new = images.get_thumbnail(ctx, pid, "medium")
    assert new["etag"] != old["etag"] and (new["width"], new["height"]) == (267, 400)  # left half of 1200x900
    versions = {r[0] for r in db.query("SELECT thumbnail_version FROM ThumbnailCache")}
    assert versions == {after["thumbnail_version"]}     # old version's files dropped
    assert db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE field = 'thumbnail_version'")[0] == 1


def test_straighten_and_colour_edits_apply(archive, ctx):
    pid = archive("a.jpg", size=(800, 600), colour=(100, 100, 100))
    archive.db.write(lambda c: c.executemany(
        "INSERT INTO PhotoEdits (photo_id, position, kind, params, request_id, created_timestamp) "
        "VALUES (?, ?, ?, ?, 'r', ?)",
        [(pid, 1, "straighten", '{"angle": 10}', utc_now()), (pid, 2, "brightness", '{"amount": -100}', utc_now())]))
    t = images.get_image(ctx, pid, "full")
    assert t["width"] < 800 and abs(t["width"] / t["height"] - 4 / 3) < 0.02
    assert max(_pixels(t).getextrema()[0]) < 10                       # brightness -100 is black


def test_video_without_ffmpeg_gets_placeholder(archive, ctx, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    pid = archive("clip.mp4", media_kind="video")
    t = images.get_thumbnail(ctx, pid, "small")
    assert t["data"][:2] == b"\xff\xd8" and t["width"] == 200


def test_unknown_missing_root_and_vault(archive, ctx):
    pid = archive("a.jpg")
    db = archive.db
    with pytest.raises(ServiceError) as e:
        images.get_thumbnail(ctx, 999, "small")
    assert e.value.code is ErrorCode.NOT_FOUND
    file_hash = db.query_one("SELECT file_hash FROM UniquePhotos WHERE photo_id = ?", (pid,))[0]
    db.write(lambda c: c.execute("INSERT INTO DeletedFiles (file_hash, deletion_timestamp, photo_id, purged_timestamp) "
                                 "VALUES (?, ?, ?, ?)", (file_hash, utc_now(), pid, utc_now())))
    with pytest.raises(ServiceError) as e:
        images.get_thumbnail(ctx, pid, "small")
    assert e.value.code is ErrorCode.NOT_FOUND
    other = archive("b.jpg")
    db.write(lambda c: c.execute("DELETE FROM RootLocations"))
    with pytest.raises(ServiceError) as e:
        images.get_thumbnail(ctx, other, "small")
    assert e.value.code is ErrorCode.PRECONDITION_FAILED


def test_eviction_drops_least_recently_used(archive, ctx, monkeypatch):
    ids = [archive(f"p{i}.jpg", size=(1200, 900)) for i in range(3)]
    for pid in ids:
        images.get_thumbnail(ctx, pid, "large")
    db = archive.db
    sizes = [r[0] for r in db.query("SELECT file_size_bytes FROM ThumbnailCache ORDER BY id")]
    db.write(lambda c: c.execute("UPDATE ThumbnailCache SET last_accessed_timestamp = '2000-01-01T00:00:00Z' "
                                 "WHERE id = (SELECT MIN(id) FROM ThumbnailCache)"))
    # with "1 MB" shrunk, a 100 MB limit holds the two newest thumbnails but not all three
    monkeypatch.setattr(_cache, "MB", (sizes[1] + sizes[2]) // 100 + 1)
    info = images.set_thumbnail_cache_limit(ctx, 100)
    assert info["files"] == 2 and info["limit_mb"] == 100
    left = db.query("SELECT thumbnail_path FROM ThumbnailCache")
    assert all((_cache.folder() / r[0]).exists() for r in left)
    assert len([p for p in _cache.folder().rglob("*.jpg")]) == 2
    assert images.get_thumbnail_cache(ctx)["limit_mb"] == 100       # kept in the machine's settings folder


def test_rebuild_job_remakes_and_lists_failures(archive, ctx):
    a, b = archive("a.jpg"), archive("b.heic")
    (archive.root / "2019" / "b.heic").write_bytes(b"broken")
    job = images.start_rebuild_thumbnails(ctx, [a, b, 424242])
    assert runtime.jobs().wait(job) == "succeeded"
    result = runtime.jobs().get_job(ctx, job)["result"]
    assert result["changed"] == 1 and result["thumbnails"] == 4
    assert {f["id"]: f["code"] for f in result["failed"]} == {b: "EXTERNAL_FAILED", 424242: "NOT_FOUND"}
    whole = images.start_rebuild_thumbnails(ctx)
    assert runtime.jobs().wait(whole) == "succeeded"
    assert runtime.jobs().get_job(ctx, whole)["result"]["changed"] == 1
    assert images.get_thumbnail_cache(ctx)["files"] == 4


# --- Playing a video (CC-070) -------------------------------------------------


def test_a_video_streams_its_own_file_read_only(archive, ctx):
    pid = archive("clip.MOV", media_kind="video")
    path = archive.root / "2019" / "clip.MOV"
    before = path.read_bytes()
    v = images.get_video(ctx, pid)
    assert v["path"] == str(path) and v["size"] == len(before) and v["media_type"] == "video/quicktime"
    assert path.read_bytes() == before                      # nothing written, nothing converted
    mp4 = archive("clip2.mp4", media_kind="video")
    assert images.get_video(ctx, mp4)["media_type"] == "video/mp4"


def test_a_video_whose_disk_is_away_or_a_photo_says_why(archive, ctx):
    pid = archive("away.mp4", media_kind="video")
    (archive.root / "2019" / "away.mp4").unlink()
    with pytest.raises(ServiceError) as e:
        images.get_video(ctx, pid)
    assert e.value.code is ErrorCode.EXTERNAL_FAILED and "disk" in e.value.message
    photo = archive("still.jpg")
    with pytest.raises(ServiceError) as e:
        images.get_video(ctx, photo)
    assert e.value.code is ErrorCode.INVALID_INPUT
