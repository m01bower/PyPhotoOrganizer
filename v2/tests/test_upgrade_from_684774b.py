"""A library as the version of commit 684774b leaves it, opened by this version, twice (CC-089).

tests/fixtures/library_684774b.zip holds made-up photos that came with stars, labels, tags, titles, dates and
places of their own, changed by that version in every way: written, waiting, undone, taken off
(tests/fixtures/make_library_684774b.py made it). Compared here: every photo's record, and every tag of every
file, before and after. Nothing a file says may be lost unless a person took it off; what that version still had
to write is written once; a second start changes nothing."""
from __future__ import annotations

import hashlib
import json
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest

from core.contracts.context import RequestContext
from core.db import open_database
from core.filewriter import _job
from core.merge import _imported
from core.merge import service as merge
from core.ratings import service as ratings
from core.shared import exiftool, runtime, storage
from tests import real_import

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed to write files")
FIXTURE = Path(__file__).parent / "fixtures" / "library_684774b.zip"
L, R = "XMP-xmp:Label", "XMP-xmp:Rating"
WORDS, NESTED, IPTC = "XMP-dc:Subject", "XMP-lr:HierarchicalSubject", "IPTC:Keywords"
TITLE = {"XMP-dc:Title", "IPTC:ObjectName", "IFD0:XPTitle"}
CAPTION = {"XMP-dc:Description", "IPTC:Caption-Abstract"}

# Photo -> the tags its file may change at the first start, with their new value. Every other file stays as it is,
# byte for byte, and every other tag of these files stays as it was.
WRITTEN: dict[str, dict[str, Any]] = {
    "COLOUR_QUEUED": {L: "Yellow"}, "TWO_QUEUED": {R: 2}, "ZERO_QUEUED": {R: None}, "WORD": {R: 5},
    "REJECTED": {L: "Blue"}, "FAV_STAR": {R: 3}, "PLAIN": {"XMP-pyphoto:Favourite": True},
    "SIDE": {R: 3, WORDS: "Family", IPTC: "Family", NESTED: "Family"}, "SIDE_COLOUR": {R: 3, L: "Yellow"},
    "TAG_ADD": {WORDS: ["Aa", "Bb", "Mine"], IPTC: ["Aa", "Bb", "Mine"], NESTED: ["Aa", "Bb", "Mine"]},
    "TAG_OFF": {WORDS: "Right", IPTC: "Right", NESTED: "Right"},
    "TAG_NEST": {WORDS: ["Mine", "Places", "Beach"], IPTC: ["Mine", "Places", "Beach"], NESTED: ["Mine", "Places|Beach"]},
    "TITLE": dict.fromkeys(TITLE, "Typed"), "CAPTION": dict.fromkeys(CAPTION, "Typed"),
    "TITLE_UNDONE": {"XMP-dc:Title": "Own title", "IPTC:ObjectName": "Own name", "IFD0:XPTitle": "Own XP"},
    "DATE": {}, "DATE_DAY": {}, "GPS_AREA": {},                    # checked on their own below
}
# Photo -> stars and label in the library after the first start, where the file or a notes file had some
MARKS = {"COLOUR_QUEUED": (4, "Yellow"), "TWO_QUEUED": (2, "Red"), "ZERO": (0, None), "ZERO_QUEUED": (0, None),
         "UNDONE_QUEUED": (2, None), "WORD": (5, None), "REJECTED": (0, "Blue"), "STARRED": (5, None),
         "LABELLED": (0, "Green"), "SIDE": (3, None), "SIDE_COLOUR": (3, "Yellow"), "FAV_STAR": (3, None),
         "WAIT_STAR": (4, None), "WAIT_MINE": (2, None),
         # what that version's own writes took out of the file is named, not put back
         "COLOUR_WRITTEN": (0, "Yellow"), "TWO_WRITTEN": (2, None), "UNDONE": (0, None)}
HOUSE = ("System:", "File:", "ExifTool:", "Composite:", "XMP-x:", "XMP-pyphoto:LibraryID", "XMP-pyphoto:Written",
         "XMP-pyphoto:Date")


def _open(folder: Path) -> dict[str, int]:
    """Point the copied library's archive and sources at this folder, then start the engine as the app does."""
    if not (folder / "real.db").exists():
        with zipfile.ZipFile(FIXTURE) as z:
            z.extractall(folder)
        db = open_database(folder / "real.db")
        db.write(lambda c: c.execute(
            "UPDATE RootLocations SET machine_id = ?, path = ? || '/' || (SELECT kind FROM StorageRoots s WHERE "
            "s.id = root_id) || CASE root_id WHEN 1 THEN '' ELSE root_id END", (storage.machine_id(), str(folder))))
        db.close()
    _start(folder)
    return json.loads((folder / "ids.json").read_text())


def _start(folder: Path) -> None:
    runtime.start_engine(open_database(folder / "real.db"), standins=set())
    for path, in runtime.db().query("SELECT path FROM RootLocations"):
        assert Path(path).is_relative_to(folder), path
    runtime.start_catch_ups()


def _settle() -> None:
    end = time.monotonic() + 120
    while time.monotonic() < end:
        real_import.wait_for_background_jobs()
        if not _job._held.is_set():
            real_import.wait_for_background_jobs()
            return
        time.sleep(0.02)
    raise AssertionError("the library never became ready")


def _files(ids: dict[str, int]) -> dict[str, dict[str, Any]]:
    """Photo -> every tag of its archive file, and its hash."""
    db, out = runtime.db(), {}
    for name, pid in ids.items():
        row = _job._current_file(db, pid)
        if row is None or name == "REJ":                  # waiting for approval, or rejected (in Trash)
            continue
        path = storage.resolve(db, row["root_id"], row["relative_path"])
        tags = {k: v for k, v in exiftool.read_tags([path])[0].items() if k != "System:FileAccessDate"}
        out[name] = {**tags, "hash": hashlib.sha256(path.read_bytes()).hexdigest()}
        assert out[name]["hash"] == row["file_hash"], name              # the record names the file as it is
    return out


def _rows() -> dict[str, list[tuple[Any, ...]]]:
    return {t: [tuple(r) for r in runtime.db().query(f"SELECT * FROM {t} ORDER BY 1, 2")] for t in
            ("PhotoMarks", "PhotoTags", "TriageActions", "PhotoFields", "PhotoGPS", "UniquePhotos", "PendingFileWrites",
             "ImportStaging", "ChangeLog", "Jobs")}


def _marks(ids: dict[str, int]) -> dict[str, tuple[int, str | None]]:
    names = {v: k for k, v in ids.items()}
    return {names[r[0]]: (r[1], r[2]) for r in runtime.db().query("SELECT photo_id, rating, color_label FROM PhotoMarks")}


def _items(v: Any) -> list[str]:
    return sorted(map(str, v)) if isinstance(v, list) else [str(v)]


def _differs(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    return {k: after.get(k) for k in before.keys() | after.keys()
            if before.get(k) != after.get(k) and k not in ("hash", "SourceFile") and not k.startswith(HOUSE)}


@pytest.fixture
def stopped():
    yield
    runtime.stop_engine()


def _before(folder: Path) -> tuple[dict[str, int], dict[str, dict[str, Any]]]:
    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(folder / "old")
        paths = [folder / "old" / n for n in z.namelist() if n.startswith("archive/") and not n.endswith("/")]
    ids = json.loads((folder / "old" / "ids.json").read_text())
    names = {v: k for k, v in ids.items()}
    return ids, {names[t["XMP-pyphoto:PhotoID"]]: {**t, "hash": hashlib.sha256(Path(t["SourceFile"]).read_bytes()).hexdigest()}
                 for t in exiftool.read_tags(paths) if "XMP-pyphoto:PhotoID" in t}


def _check(ids: dict[str, int], before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> None:
    assert after.keys() == before.keys()
    assert {n for n in after if after[n]["hash"] != before[n]["hash"]} == set(WRITTEN)
    for name, want in WRITTEN.items():
        got = _differs(before[name], after[name])
        if name == "DATE":                       # the date confirmed is the file's own: its time zone stays with it
            assert got == {}, got
        elif name == "DATE_DAY":                 # a date without a time takes the EXIF date out (the user is deciding)
            assert got["XMP-photoshop:DateCreated"] == "2016:05:05" and after[name].get(R) == before[name].get(R)
        elif name == "GPS_AREA":                 # an area was given in place of the position
            assert got["XMP-photoshop:Country"] == "Spain" and all(k.startswith(("GPS:", "XMP-p", "IPTC:C")) for k in got)
        else:
            assert {k: _items(v) for k, v in got.items()} == {k: _items(v) for k, v in want.items()
                                                              if before[name].get(k) != v}, name
    marks = _marks(ids)
    assert marks == {**{n: marks[n] for n in marks if n not in MARKS}, **MARKS}
    assert set(marks) == set(MARKS)


def test_the_first_start_loses_nothing_and_the_second_changes_nothing(tmp_path, stopped):
    ids, before = _before(tmp_path)
    assert _open(tmp_path / "lib") == ids
    _settle()
    after = _files(ids)
    _check(ids, before, after)
    tags = {(r[0], r[1]) for r in runtime.db().query(
        "SELECT photo_id, tag_path FROM PhotoTags WHERE removed_timestamp IS NULL")}
    assert {(ids["TAG_ONLY"], "Cats"), (ids["TAG_OFF"], "Right"), (ids["TAG_NEST"], "Places|Beach"),
            (ids["TAG_ADD_WRITTEN"], "Aa"), (ids["SIDE"], "Family")} <= tags and (ids["TAG_OFF"], "Wrong") not in tags
    [done] = runtime.db().query("SELECT state, result FROM Jobs WHERE type = 'prepare_library'")
    result = json.loads(done["result"])
    assert done["state"] == "succeeded" and result["stars"] == 5 and result["lost_marks"] == 3, result
    lost = {next(n for n, p in ids.items() if p == m["photo_id"]): (m["rating"], m["colour_label"])
            for m in merge.list_lost_marks(RequestContext.new("test"))}
    assert lost == {"COLOUR_WRITTEN": ("4", None), "TWO_WRITTEN": (None, "Red"), "UNDONE": ("4", "Red")}
    rows = _rows()
    runtime.stop_engine()
    _start(tmp_path / "lib")
    _settle()
    again = _rows()
    assert {t: [r for r in again[t] if r not in rows[t]] for t in rows} == {t: [] for t in rows}
    assert again == rows and _files(ids) == after


@pytest.mark.parametrize("stop_at", ["half the stars", "half the files"])
def test_a_start_stopped_half_way_goes_on_and_writes_each_file_once(tmp_path, stopped, monkeypatch, stop_at):
    ids, before = _before(tmp_path)
    writes: list[str] = []
    real = exiftool.write_tags
    killed = []

    def write(path, tags, **kw):
        if stop_at == "half the files" and len(writes) == 7 and not killed:
            killed.append(1)
            real(path, tags, **kw)                       # the file was replaced, its record was not: a kill
            writes.append(path.name)
            raise RuntimeError("killed")
        writes.append(path.name)
        real(path, tags, **kw)
    monkeypatch.setattr(exiftool, "write_tags", write)
    if stop_at == "half the stars":
        monkeypatch.setattr(_imported, "CATCH_UP_BATCH", 5)
        record = _imported.record
        seen = []

        def once(*a, **k):
            seen.append(1)
            if len(seen) == 12:
                raise RuntimeError("killed")
            return record(*a, **k)
        monkeypatch.setattr(_imported, "record", once)
        ready = runtime.library_ready
        monkeypatch.setattr(runtime, "library_ready", lambda job_id=None: None)         # nothing after the kill
    _open(tmp_path / "lib")
    end = time.monotonic() + 60
    while time.monotonic() < end and not runtime.db().query(
            "SELECT 1 FROM Jobs WHERE state = 'failed' AND type = ?",
            ("prepare_library" if stop_at == "half the stars" else "write_to_files",)):
        time.sleep(0.02)
    if stop_at == "half the stars":
        assert not writes and len(_marks(ids)) < len(MARKS)      # no file was written before the stars were there
    runtime.stop_engine()
    import sqlite3                                              # as a kill leaves it: the job still running
    with sqlite3.connect(tmp_path / "lib" / "real.db") as c:
        c.execute("UPDATE Jobs SET state = 'running', runner_id = NULL, finished_timestamp = NULL WHERE state = 'failed'")
    c.close()
    if stop_at == "half the stars":
        monkeypatch.setattr(_imported, "record", record)
        monkeypatch.setattr(runtime, "library_ready", ready)
    _start(tmp_path / "lib")
    _settle()
    _check(ids, before, _files(ids))
    assert len(writes) == len(set(writes)) == len(WRITTEN)


def test_undoing_the_old_versions_star_gives_back_the_files_own(tmp_path, stopped):
    """684774b recorded "no stars" before the 2 stars a person gave; the file had 4."""
    ids = _open(tmp_path / "lib")
    _settle()
    ctx = RequestContext.new("test")
    ratings.undo_last_apply(ctx)                                 # WAIT_MINE, the last change made there
    assert _marks(ids)["WAIT_MINE"] == (4, None)
