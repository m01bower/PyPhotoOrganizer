"""Sidecar pairing rules, event clues, binary values, stale sidecars, the worker count and a re-run scan."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from PIL import Image

from core.db.connection import utc_now
from core.imports import _read, _scan, _workers
from core.shared import exiftool, runtime
from tests.photo_factory import make_photo, make_sidecar


def _touch(*paths: Path) -> None:
    for p in paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")


def _opts(**kw) -> _scan.WalkOptions:  # type: ignore[no-untyped-def]
    return _scan.WalkOptions(frozenset({".jpg", ".heic", ".mp4"}),
                             (".picasa.ini", ".json", ".xmp", ".aae", ".cos"), kw.get("skip_videos", False),
                             kw.get("include_subfolders", True), frozenset(kw.get("skip", ())))


def _pairs(root: Path) -> dict[str, list[tuple[str, str]]]:
    return {str(f.path.relative_to(root)): [(s.path.name, s.strength) for s in f.sidecars]
            for f in _scan.walk(root, _opts()) if f.status == "Staged"}


def test_pairing_rules(tmp_path):
    r = tmp_path
    _touch(r / "a" / "IMG_1.jpg", r / "a" / "IMG_1.xmp",                       # same base name: locked
           r / "a" / "IMG_2.jpg", r / "a" / "IMG_2.heic", r / "a" / "IMG_2.aae",  # two photos share it: weak
           r / "a" / "IMG_3.jpg", r / "a" / "IMG_3.jpg.json",                  # full name plus ending: locked
           r / "t" / "IMG_4.jpg", r / "t" / "IMG_4.jpg.supplemental-metadata.json",
           r / "t" / "IMG_5.jpg", r / "t" / "IMG_5.jpg.supplemental-me.json",  # newer suffix cut short
           r / "t" / "Screenshot_2019-06-14-10-00-00-123_com.example.app.jpg",
           r / "t" / "Screenshot_2019-06-14-10-00-00-123_com.example.a.json",  # name cut short: probable
           r / "t" / "IMG_6(1).jpg", r / "t" / "IMG_6.jpg(1).json",             # edited copy
           r / "c" / "DSC_1.jpg", r / "c" / "CaptureOne" / "Settings153" / "DSC_1.jpg.cos")
    pairs = _pairs(r)
    assert pairs["a/IMG_1.jpg"] == [("IMG_1.xmp", "locked")]
    assert pairs["a/IMG_2.jpg"] == [("IMG_2.aae", "weak")] and pairs["a/IMG_2.heic"] == [("IMG_2.aae", "weak")]
    assert pairs["a/IMG_3.jpg"] == [("IMG_3.jpg.json", "locked")]
    assert pairs["t/IMG_4.jpg"] == [("IMG_4.jpg.supplemental-metadata.json", "locked")]
    assert pairs["t/IMG_5.jpg"] == [("IMG_5.jpg.supplemental-me.json", "locked")]
    assert pairs["t/Screenshot_2019-06-14-10-00-00-123_com.example.app.jpg"] == \
        [("Screenshot_2019-06-14-10-00-00-123_com.example.a.json", "probable")]
    assert pairs["t/IMG_6(1).jpg"] == [("IMG_6.jpg(1).json", "probable")]
    assert pairs["c/DSC_1.jpg"] == [("DSC_1.jpg.cos", "locked")]


def test_walk_sorts_every_file(tmp_path):
    _touch(tmp_path / "IMG_1.jpg", tmp_path / "MVI_1.mp4", tmp_path / "notes.txt", tmp_path / "IMG_9.CR2",
           tmp_path / ".hidden.jpg", tmp_path / "Picasa.ini", tmp_path / "@eaDir" / "x.jpg",
           tmp_path / ".thumbs" / "y.jpg", tmp_path / "sub" / "IMG_2.jpg", tmp_path / "lost.xmp")
    found = {str(f.path.relative_to(tmp_path)): (f.status, f.media_kind)
             for f in _scan.walk(tmp_path, _opts(skip_videos=True, skip={"@eadir"}))}
    assert found == {"IMG_1.jpg": ("Staged", "photo"), "MVI_1.mp4": ("Skipped", "video"),
                     "notes.txt": ("Skipped", None), "IMG_9.CR2": ("Skipped", None),        # RAW: later version
                     "sub/IMG_2.jpg": ("Staged", "photo"), "lost.xmp": ("Unpaired", None),
                     # photos passed over on purpose are said to be left out (CC-089)
                     ".hidden.jpg": ("Skipped", None), "@eaDir": ("Skipped", None), ".thumbs": ("Skipped", None)}
    top = {str(f.path.relative_to(tmp_path)) for f in _scan.walk(tmp_path, _opts(include_subfolders=False))}
    assert "sub/IMG_2.jpg" not in top and "IMG_1.jpg" in top


def test_folder_words():
    assert _read.folder_clues(["My Homes", "2019", "06-June", "2019-06-14 Beach day", "DCIM", "100CANON"]) == \
        ["My Homes", "Beach day"]


def test_binary_values_keep_length_and_hash(tmp_path):
    photo = make_photo(tmp_path / "IMG_1.jpg")
    Image.new("RGB", (160, 120), (9, 9, 9)).save(tmp_path / "t.jpg")
    subprocess.run(["exiftool", "-q", "-overwrite_original", f"-ThumbnailImage<={tmp_path / 't.jpg'}", str(photo)],
                   check=True)
    [tags] = exiftool.read_tags([photo])
    hashes = _read.binary_hashes({str(photo): tags})[str(photo)]
    lines = {e.tag_name: e for e in _read.tag_evidence(tags, photo, "file", _read.SKIP_GROUPS, hashes=hashes)}
    thumb = lines["ThumbnailImage"]
    assert thumb.value is None and thumb.binary_length == (tmp_path / "t.jpg").stat().st_size
    assert thumb.binary_sha256 == hashlib.sha256((tmp_path / "t.jpg").read_bytes()).hexdigest()
    unhashed = {e.tag_name: e for e in _read.tag_evidence(tags, photo, "file", _read.SKIP_GROUPS)}["ThumbnailImage"]
    assert unhashed.value and unhashed.binary_sha256 is None           # still stored, never lost


def test_stale_sidecar(tmp_path):
    photo = make_photo(tmp_path / "IMG_1.jpg", rating=3, title="Sea", tags=["Beach"])
    fresh = make_sidecar(photo, "xmp", **{"xmp:Rating": 3})
    file_tags, side_tags = exiftool.read_tags([photo, fresh])
    file_lines = _read.tag_evidence(file_tags, photo, "file", _read.SKIP_GROUPS)

    def lines(tags):  # type: ignore[no-untyped-def]
        return _read.tag_evidence(tags, fresh, "sidecar", _read.SIDECAR_SKIP_GROUPS, 1)
    assert not _read.is_stale(file_lines, lines(side_tags))
    exiftool.write_tags(fresh, {"XMP-xmp:Rating": 1, "XMP-dc:Title": "Mountains", "XMP-dc:Subject": ["Snow"]})
    [side_tags] = exiftool.read_tags([fresh])
    assert _read.is_stale(file_lines, lines(side_tags))


def test_worker_count():
    assert _workers.cores_for_speed("background", 8) == 2
    assert _workers.cores_for_speed("normal", 8) == 4
    assert _workers.cores_for_speed("full", 8) == 7
    assert _workers.cores_for_speed("background", 2) == 1
    assert _workers.is_network_drive(Path("//nas/photos")) and _workers.is_network_drive(Path("\\\\nas\\photos"))


def test_worker_count_limits(monkeypatch, tmp_path):
    monkeypatch.setattr("os.cpu_count", lambda: 16)
    monkeypatch.setattr(_workers, "is_spinning_drive", lambda p: False)
    monkeypatch.setattr(_workers, "is_network_drive", lambda p: False)
    monkeypatch.setattr(_workers, "available_memory", lambda: None)
    assert _workers.worker_count("full", tmp_path) == 15
    monkeypatch.setattr(_workers, "available_memory", lambda: 3 * _workers.MEMORY_PER_WORKER)
    assert _workers.worker_count("full", tmp_path) == 3
    monkeypatch.setattr(_workers, "is_spinning_drive", lambda p: True)
    assert _workers.worker_count("full", tmp_path) == _workers.SLOW_DRIVE_WORKERS


def test_a_scan_run_again_adds_nothing(engine, tmp_path):
    make_photo(tmp_path / "src" / "IMG_1.jpg")
    make_sidecar(tmp_path / "src" / "IMG_1.jpg", "takeout")
    now = utc_now()
    engine.write(lambda c: c.execute("INSERT INTO ImportSession (session_id, start_timestamp) VALUES ('s', ?)", (now,)))
    opts = _opts()
    assert _scan.write_plan("s", 1, tmp_path / "src", _scan.walk(tmp_path / "src", opts)) == 1
    assert _scan.write_plan("s", 1, tmp_path / "src", _scan.walk(tmp_path / "src", opts)) == 0
    assert runtime.db().query_one("SELECT COUNT(*) FROM Sidecars")[0] == 1
