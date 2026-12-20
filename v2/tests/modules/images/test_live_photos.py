"""CC-075 with the real engine: Live Photos are paired at import (Apple's content identifier, else the same
name, folder and time), shown as one item, and the motion clip follows its still; videos the app's Chromium
cannot play are converted on play, in memory only. Every file here is made up with ffmpeg and ExifTool."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError
from core.db import create_database
from core.db.connection import utc_now
from core.images import _live, _playback
from core.shared import fakes, live, runtime
from tests.modules.edits.iphone_kit import save_jpeg, textured
from tests.modules.imports.conftest import add_archive_root

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("exiftool")),
                                reason="needs ffmpeg and ExifTool to make the videos")


def _clip(path: Path, seconds: float, taken: str, ident: str | None = None, hevc: bool = False) -> Path:
    """A made-up clip: test pattern and a tone, its QuickTime dates at taken (local, +02:00)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    codec = ["-c:v", "libx265", "-tag:v", "hvc1", "-x265-params", "log-level=none"] if hevc else ["-c:v", "libx264"]
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size=480x360:rate=15:duration={seconds}", "-f", "lavfi", "-i",
                    f"sine=frequency=440:duration={seconds}", *codec, "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", "-f", "mov", str(path)], check=True)
    tags = [f"-Keys:CreationDate={taken}+02:00", f"-QuickTime:CreateDate={taken}"]
    if ident:
        tags.append(f"-Keys:ContentIdentifier={ident}")
    subprocess.run(["exiftool", "-q", "-overwrite_original", *tags, str(path)], check=True)
    return path


def _still(path: Path, taken: str, seed: int) -> Path:
    return save_jpeg(textured((800, 600), seed), path, taken)


@pytest.fixture
def real(tmp_path):
    fakes.reset()
    runtime.start_engine(create_database(tmp_path / "lib.db"), standins=set())
    add_archive_root(runtime.db(), tmp_path / "archive")
    yield tmp_path
    _playback.stop_all()
    runtime.stop_engine()


def _import(ctx: RequestContext, folder: Path) -> None:
    import core.imports.service as imports
    rid = imports.add_import_source(ctx, str(folder), name=folder.name, kind="card")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid}], "skip_folder_names": []})
    assert runtime.jobs().wait(job, timeout=180) == "succeeded"


def _pid(name: str) -> int:
    return runtime.db().query_one("SELECT photo_id FROM ImportStaging WHERE source_path LIKE ? AND photo_id IS NOT "
                                  "NULL ORDER BY id DESC", ("%/" + name,))[0]


def _phone(folder: Path) -> None:
    """IMG_0001: a Live Photo (still and 3 s clip, same name, a second apart); IMG_0002: a 6 s film;
    IMG_0003: a still and a short clip of the same name ten minutes apart (not one photo);
    IMG_0009: a Live Photo's clip with Apple's identifier whose still is not here."""
    _still(folder / "IMG_0001.JPG", "2021:06:14 18:32:05", 1)
    _clip(folder / "IMG_0001.MOV", 3, "2021:06:14 18:32:04", ident="1111-AAAA", hevc=True)
    _clip(folder / "IMG_0002.MOV", 6, "2021:06:14 18:40:00")
    _still(folder / "IMG_0003.JPG", "2021:06:14 19:00:00", 3)
    _clip(folder / "IMG_0003.MOV", 2, "2021:06:14 19:10:00")
    _clip(folder / "IMG_0009.MOV", 2, "2021:06:14 19:20:00", ident="9999-ZZZZ")


ALL = {"version": 1, "root": {"type": "group", "negate": False, "items": []}, "include_in_review": True}


def _grid_ids(ctx: RequestContext) -> list[int]:
    import core.filters.service as filters
    out, cursor = [], None
    while True:
        page = filters.list_photos(ctx, ALL, cursor=cursor)
        out += [p["photo_id"] for p in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            return out


def test_a_live_photo_is_one_item_and_its_clip_follows_it(real):
    ctx = RequestContext.new("screen")
    folder = real / "phone"
    _phone(folder)
    before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
    _import(ctx, folder)
    db = runtime.db()
    still, clip, film = _pid("IMG_0001.JPG"), _pid("IMG_0001.MOV"), _pid("IMG_0002.MOV")
    far_still, far_clip, orphan = _pid("IMG_0003.JPG"), _pid("IMG_0003.MOV"), _pid("IMG_0009.MOV")
    rows = {r[0]: (r[1], r[2]) for r in db.query("SELECT motion_id, photo_id, how FROM LivePhotos")}
    assert rows == {clip: (still, "name_and_time"), orphan: (None, "identifier")}
    assert far_clip not in rows and far_still not in rows.values()

    # one item: the clip is not in the grid; the still carries it; a film shows its length
    grid = _grid_ids(ctx)
    assert clip not in grid and {still, film, far_still, far_clip, orphan} <= set(grid)
    import core.filters.service as filters
    cells = {c["photo_id"]: c for c in filters.list_photos(ctx, ALL)["items"]}
    assert cells[still]["live_motion_id"] == clip
    assert cells[film]["live_motion_id"] is None and round(cells[film]["duration_seconds"]) == 6
    assert cells[orphan]["motion_without_photo"] is True and "motion_without_photo" not in cells[film]

    # the clip follows: tags, title, album, owner, delete and restore
    import core.albums.service as albums
    import core.archive.service as archive
    import core.ratings.service as ratings
    import core.settings.service as settings
    import core.vault.service as vault
    assert ratings.add_tags(ctx, [still], ["Trips|Italy"])["changed"] == 1
    assert {r[0] for r in db.query("SELECT photo_id FROM PhotoTags WHERE tag_path = 'Trips|Italy' "
                                   "AND removed_timestamp IS NULL")} == {still, clip}
    ratings.set_photo_text(ctx, [still], title="Sunset")
    assert db.query_one("SELECT title FROM PhotoFields WHERE photo_id = ?", (clip,))[0] == "Sunset"
    ratings.undo_last_apply(ctx)                       # one Undo step takes both back
    assert db.query_one("SELECT title FROM PhotoFields WHERE photo_id = ?", (clip,))[0] is None
    album = albums.create_album(ctx, {"name": "Holiday"})["album_id"]
    assert albums.add_to_album(ctx, album, [still])["changed"] == 1
    assert albums.get_album(ctx, album)["photo_count"] == 1
    assert [p["photo_id"] for p in albums.list_album_photos(ctx, album)["items"]] == [still]
    person = settings.add_person(ctx, "Anna")["person_id"]
    assert archive.set_photo_owner(ctx, [still], person)["changed"] == 1
    assert db.query_one("SELECT owner_id FROM PhotoIds WHERE photo_id = ?", (clip,))[0] == person
    assert vault.run_send_to_vault(ctx, [still], "deleted")["changed"] == 1
    gone = {r[0] for r in db.query("SELECT photo_id FROM DeletedFiles WHERE is_restored = 0")}
    assert {still, clip} <= gone
    assert [p["photo"]["photo_id"] for p in vault.list_deleted_photos(ctx)["items"]] == [still]
    assert vault.restore_deleted_photos(ctx, [still])["changed"] == 1
    assert not {r[0] for r in db.query("SELECT photo_id FROM DeletedFiles WHERE is_restored = 0")} & {still, clip}

    # originals never changed
    assert before == {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}

    # Export: "Photo only" by default, "Photo and motion" under one name
    import core.checkout.service as checkout
    for motion, out in ((False, real / "out1"), (True, real / "out2")):
        out.mkdir()
        job = checkout.start_export(ctx, [still], str(out), mode="original", motion=motion)
        assert runtime.jobs().wait(job, timeout=60) == "succeeded"
        assert runtime.jobs().get_job(ctx, job)["result"]["changed"] == 1
        names = sorted(p.name for p in out.iterdir() if p.suffix.lower() in (".jpg", ".mov"))
        assert len(names) == (2 if motion else 1)
        if motion:
            assert Path(names[0]).stem == Path(names[1]).stem


def test_pairing_by_identifier_and_never_two_different_photos(real):
    """Apple's identifier pairs a still and clip whatever their names; two stills sharing one identifier with
    no name to choose between them are left alone; pairing again adds nothing; an orphan gets its still."""
    ctx = RequestContext.new("screen")
    folder = real / "phone"
    _still(folder / "A.JPG", "2021:07:01 10:00:00", 5)
    _clip(folder / "B.MOV", 3, "2021:07:01 10:00:00", ident="5555-AAAA")
    _still(folder / "C.JPG", "2021:07:02 10:00:00", 6)
    _still(folder / "D.JPG", "2021:07:02 10:00:01", 7)
    _clip(folder / "E.MOV", 3, "2021:07:02 10:00:00", ident="6666-BBBB")
    _import(ctx, folder)
    db = runtime.db()
    a, b, c, d, e = (_pid(n) for n in ("A.JPG", "B.MOV", "C.JPG", "D.JPG", "E.MOV"))
    assert {r[0]: r[1] for r in db.query("SELECT motion_id, photo_id FROM LivePhotos")} == {b: None, e: None}

    def evidence(pid: int, ident: str) -> None:
        sid = db.query_one("SELECT session_id FROM ImportStaging WHERE photo_id = ?", (pid,))[0]
        db.write(lambda conn: conn.execute(
            "INSERT INTO MetadataEvidence (session_id, photo_id, source_path, origin, tag_group, tag_name, value, "
            "read_timestamp) VALUES (?, ?, 'x', 'file', 'Apple', 'ContentIdentifier', ?, ?)",
            (sid, pid, ident, utc_now())))
    evidence(a, "5555-AAAA")
    evidence(c, "6666-BBBB")
    evidence(d, "6666-BBBB")
    import core.images.service as images
    got = images.run_pair_live_photos(ctx)
    assert got["identifier"] == 1 and got["ambiguous"] == 1
    rows = {r[0]: (r[1], r[2]) for r in db.query("SELECT motion_id, photo_id, how FROM LivePhotos")}
    assert rows == {b: (a, "identifier"), e: (None, "identifier")}
    again = images.run_pair_live_photos(ctx)
    assert again["identifier"] == 0 and again["name_and_time"] == 0


def test_hevc_plays_converted_in_memory_and_streams(real, monkeypatch):
    ctx = RequestContext.new("screen")
    folder = real / "phone"
    _clip(folder / "IMG_0100.MOV", 3, "2021:06:14 18:32:04", hevc=True)
    _import(ctx, folder)
    import core.images.service as images
    pid = _pid("IMG_0100.MOV")
    play = images.get_video_playback(ctx, pid)
    assert play["video_codec"] == "hevc" and play["plays_in_app"] is False
    assert play["media_type"].startswith('video/mp4; codecs="hvc1') and play["can_convert"] is True
    files_before = {p for p in real.rglob("*")}
    got = images.get_converted_video(ctx, pid, "small")
    data = b"".join(got["chunks"])
    assert data[4:8] == b"ftyp" and b"moof" in data                 # a fragmented MP4: it plays as it comes
    whole = images.get_converted_video(ctx, pid, "small")["whole"]
    assert whole == data                                          # from memory the second time
    assert {p for p in real.rglob("*")} == files_before           # nothing written to disk
    out = real / "probe.mp4"
    out.write_bytes(data)
    info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,height", "-of", "csv=p=0",
                           str(out)], capture_output=True, text=True).stdout
    assert "h264" in info and "aac" in info
    with pytest.raises(ServiceError) as e:
        images.get_converted_video(ctx, pid, "huge")  # type: ignore[arg-type]
    assert e.value.code == "INVALID_INPUT"
    monkeypatch.setattr(_playback, "program", lambda: None)       # no ffmpeg: Open in my video player
    _playback.stop_all()
    with pytest.raises(ServiceError) as e:
        images.get_converted_video(ctx, pid, "full")
    assert e.value.code == "NOT_AVAILABLE"


def test_the_memory_cache_drops_the_oldest_clip(real, monkeypatch):
    monkeypatch.setattr(_playback, "CACHE_LIMIT", 1)
    folder = real / "v"
    a = _clip(folder / "a.mov", 1, "2021:01:01 10:00:00")
    b = _clip(folder / "b.mov", 1, "2021:01:01 10:00:00")
    b"".join(_playback.stream(str(a), "small", 1.0))
    b"".join(_playback.stream(str(b), "small", 1.0))
    assert _playback.cache_info()["clips"] <= 1 and _playback.cached(str(a), "small") is None


def test_probe_words_and_the_live_helpers():
    text = ("Input #0, avi, from 'x.avi':\n  Duration: 00:00:42.50, start: 0.000000, bitrate: 1 kb/s\n"
            "  Stream #0:0: Video: msmpeg4v3 (MP43 / 0x3334504D), yuv420p, 640x480, 25 fps\n"
            "  Stream #0:1: Audio: mp3 (U[0][0][0] / 0x0055), 44100 Hz\n")
    p = _playback.parse_probe(text)
    assert (p.container, p.video_codec, p.audio_codec, p.width, p.height) == ("avi", "msmpeg4v3", "mp3", 640, 480)
    assert p.duration == 42.5 and p.plays_in_chromium("x.avi") is False
    assert p.media_type("x.avi").startswith("video/x-msvideo")
    assert live.only_stills({"changed": 4, "failed": [{"id": 9, "code": "X", "reason": ""}]}, {9}, 3) == \
        {"changed": 3, "failed": []}
    assert _live._stem("folder/IMG_0001.HEIC") == _live._stem("IMG_0001.mov") == "img_0001"


def test_the_converter_is_judged_by_what_it_can_do_and_found_without_a_restart(real, ctx, monkeypatch):
    """Nothing is bundled: the computer's own ffmpeg, judged by its lists (not its version); one installed
    while the app runs is used when asked again."""
    decoders = " V..... = Video\n ------\n V....D hevc                 HEVC (High Efficiency Video Coding)\n"
    lists = _playback.parse_codec_list(decoders)
    assert lists == {"hevc": "V....D"}
    encoders = _playback.parse_codec_list(" V....D h264_nvenc  NVIDIA\n V....D h264_vaapi  VAAPI\n A....D aac  AAC\n")
    assert _playback.judge(lists, encoders, lambda n: False) == (True, None, "aac")     # listed, no hardware
    assert _playback.judge(lists, encoders, lambda n: n == "h264_nvenc") == (True, "h264_nvenc", "aac")
    assert _playback.judge({}, encoders)[0] is False
    cmd = _playback.command("ffmpeg", "x.mov", "small", "h264_nvenc", "aac")
    assert cmd[cmd.index("-g") + 1] == "60" and cmd[cmd.index("-c:v") + 1] == "h264_nvenc"
    import core.images.service as images

    monkeypatch.setenv("PATH", str(real / "nothing-here"))
    monkeypatch.delenv(_playback.FFMPEG_ENV, raising=False)
    assert images.get_video_converter(ctx)["state"] == "not_found"
    assert images.get_video_converter(ctx)["platform"] == "linux"
    monkeypatch.setenv(_playback.FFMPEG_ENV, shutil.which("ffmpeg", path="/usr/bin:/usr/local/bin:/opt/homebrew/bin") or "")
    assert images.get_video_converter(ctx)["state"] == "ready"                         # installed: no restart


def test_check_my_library_looks_at_the_live_photos(real):
    """CC-084: the clip whose photo was never imported is a finding; a whole Live Photo is not; a photo in the
    delete vault without its clip (or the other way round) is."""
    from core.dates import service as dates

    def check() -> dict:
        job = dates.start_check_archive(ctx, ["live_photos"])
        assert runtime.jobs().wait(job, timeout=60) == "succeeded"
        return runtime.jobs().get_job(ctx, job)["result"]
    ctx = RequestContext.new("screen")
    assert check()["checks"][0]["outcome"] == "all_good"
    _phone(real / "phone")
    _import(ctx, real / "phone")
    result = check()
    assert (result["checks"][0]["outcome"], result["checks"][0]["summary"]) == ("found", "1 Live Photo checked")
    [f] = result["findings"]
    assert (f["kind"], f["photo_ids"], f["examples"]) == ("live_motion_alone", [_pid("IMG_0009.MOV")], ["IMG_0009.MOV"])
    assert f["title"] == "1 Live Photo video has no photo" and f["fix"] is None and f["what_to_do"]
    still, clip = _pid("IMG_0001.JPG"), _pid("IMG_0001.MOV")
    runtime.db().write(lambda c: c.execute(
        "INSERT INTO DeletedFiles (file_hash, deletion_timestamp, photo_id) "
        "SELECT file_hash, '2026-01-01', photo_id FROM UniquePhotos WHERE photo_id = ?", (clip,)))
    kinds = {f["kind"]: f["photo_ids"] for f in check()["findings"]}
    assert kinds == {"live_motion_alone": [_pid("IMG_0009.MOV")], "live_video_missing": [still]}
