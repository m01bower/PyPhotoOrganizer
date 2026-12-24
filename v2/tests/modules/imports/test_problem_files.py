"""CC-089 (F1): a file that cannot be read, opened or decoded to the end is a Problem with its name and a plain
reason, and "Safe to delete the originals" is never said for that import. Real imports of made-up files."""
from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest
from PIL import Image

from core.contracts.context import RequestContext
from core.imports import service as imports
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo, make_sidecar, make_video

pytestmark = [pytest.mark.skipif(not exiftool.available(), reason="needs ExifTool"),
              pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root may read every file")]


@pytest.fixture
def ctx():
    return RequestContext.new("test")


@pytest.fixture
def card(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    folder = tmp_path / "card"
    make_photo(folder / "good.jpg", taken="2018-03-04 10:00:00")
    yield folder
    runtime.stop_engine()
    for p in folder.rglob("*"):
        if p.is_dir():
            p.chmod(0o755)


def _cut(path: Path, share: float) -> Path:
    data = path.read_bytes()
    path.write_bytes(data[:int(len(data) * share)])
    return path


def _import(ctx, card) -> tuple[dict, dict]:
    real_import.run(ctx, card)
    s = imports.list_import_sessions(ctx)["items"][0]
    files = imports.list_import_files(ctx, s["session_id"], page_size=100)["items"]
    return s, {f["file_name"]: f for f in files}


def _noise(path: Path) -> Path:
    Image.effect_noise((900, 700), 60).convert("RGB").save(path)
    return path


def _locked(p: Path) -> None:
    p.chmod(0)


BAD = {
    "noread.jpg": (lambda p: _locked(make_photo(p)), "no permission to read", False),
    "noread.mov": (lambda p: _locked(make_video(p)), "no permission to read", False),
    "empty.jpg": (lambda p: p.write_bytes(b""), "0 bytes", False),
    "garbage.jpg": (lambda p: p.write_bytes(os.urandom(90_000)), "could not be opened as a picture", False),
    "head.jpg": (lambda p: p.write_bytes(make_photo(p).read_bytes()[:300]), "could not be opened as a picture", False),
    "dangling.jpg": (lambda p: os.symlink("/nonexistent/x.jpg", p), "link to a file that is not there", False),
    "cut.jpg": (lambda p: _cut(make_photo(p), 0.6), "damaged or cut off", True),
    "cut.png": (lambda p: _cut(_noise(p), 0.5), "damaged or cut off", True),
    "cut.tif": (lambda p: _cut(_noise(p), 0.5), "damaged or cut off", True),
    "cut.mov": (lambda p: _cut(make_video(p), 0.34), "damaged or cut off", True),
}


@pytest.mark.parametrize("name", BAD)
def test_a_file_that_cannot_be_used_is_a_problem_and_its_original_is_not_safe_to_delete(card, ctx, name):
    make, words, kept = BAD[name]
    make(card / name)
    s, files = _import(ctx, card)
    assert words in files[name]["problem"]
    assert (files[name]["status"] == "Archived") is kept       # a damaged photo is kept as it is, with the warning
    assert s["totals"]["failed"] == 1 and s["totals"]["filtered"] == 0
    assert s["safe_to_delete_originals"] is False and name not in s["left_out"]["names"]
    assert files["good.jpg"]["status"] == "Archived" and files["good.jpg"]["problem"] is None
    listed = imports.list_import_files(ctx, s["session_id"], failed_only=True)["items"]
    assert [f["file_name"] for f in listed] == [name]


def test_a_folder_without_permission_is_a_problem_and_try_again_imports_it(card, ctx):
    make_photo(card / "locked" / "in.jpg", taken="2018-03-10 10:00:00")
    _locked(card / "locked")
    s, files = _import(ctx, card)
    assert "no permission to open this folder" in files["locked/"]["problem"] and files["locked/"]["can_try_again"]
    assert s["totals"]["failed"] == 1 and not s["safe_to_delete_originals"]
    (card / "locked").chmod(0o755)
    job = imports.start_retry_import_files(ctx, s["session_id"], [files["locked/"]["file_id"]], "failed")
    assert runtime.jobs().wait(job, timeout=60) == "succeeded", runtime.jobs().get_job(ctx, job)["errors"]
    s = imports.get_import_session(ctx, s["session_id"])
    assert s["totals"]["added"] == 2 and s["totals"]["failed"] == 0 and s["safe_to_delete_originals"]


def test_a_notes_file_that_cannot_be_read_is_told_with_its_photo(card, ctx):
    _locked(make_sidecar(make_photo(card / "side.jpg", taken="2018-03-09 10:00:00"), "xmp", **{"XMP-xmp:Rating": 3}))
    s, files = _import(ctx, card)
    assert "side.xmp" in files["side.jpg"]["problem"] and files["side.jpg"]["status"] == "Archived"
    assert not s["safe_to_delete_originals"]


@pytest.mark.parametrize("what", ["vanishes", "changes"])
def test_a_file_that_vanishes_or_changes_during_the_import(card, ctx, monkeypatch, what):
    photo = make_photo(card / "moving.jpg", taken="2018-03-11 10:00:00")
    from core.archive import _filing
    real = _filing._copy
    done = []

    def copy(f):  # type: ignore[no-untyped-def]
        if not done:
            done.append(1)
            photo.unlink() if what == "vanishes" else photo.write_bytes(photo.read_bytes() + b"more")
        return real(f)
    monkeypatch.setattr(_filing, "_copy", copy)
    s, files = _import(ctx, card)
    assert files["moving.jpg"]["problem"], files["moving.jpg"]
    assert files["moving.jpg"]["status"] != "Archived" and not s["safe_to_delete_originals"]


def test_files_left_out_on_purpose_are_named(card, ctx):
    Image.new("RGB", (40, 40), "red").save(card / "tiny.jpg")
    (card / "notes.txt").write_text("hello")
    s, _ = _import(ctx, card)
    assert s["totals"]["failed"] == 0 and s["photos_all_copied"]
    assert not s["safe_to_delete_originals"]            # two files have no copy (CC-091)
    assert s["left_out"] == {"count": 2, "names": ["notes.txt", "tiny.jpg"]}
    assert [(f["file_name"], f["original_folder"], f["why"]) for f in
            imports.list_left_out_files(ctx, s["session_id"])["items"]] == [
        ("notes.txt", str(card), "not_photo"), ("tiny.jpg", str(card), "filtered")]


@pytest.mark.parametrize("make, name, why", [
    (lambda d: (d / "letter.pdf").write_bytes(b"%PDF-1.4"), "letter.pdf", "not_photo"),
    (lambda d: ((d / "@eaDir").mkdir(), (d / "@eaDir" / "will.doc").write_bytes(b"x")), "@eaDir/", "folder"),
    (lambda d: (d / "lost.xmp").write_text("<x/>"), "lost.xmp", "notes"),
])
def test_originals_are_never_safe_while_a_file_has_no_copy(card, ctx, make, name, why):      # CC-091
    """The green "Safe to delete the originals" beside a file with no copy: whoever read only that lost the file."""
    s, _ = _import(ctx, card)
    assert s["safe_to_delete_originals"] and s["left_out"] == {"count": 0, "names": []}
    make(card)
    rid = next(x["root_id"] for x in imports.list_import_sources(ctx)["items"])
    job = imports.start_import(ctx, {"sources": [{"root_id": rid}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    again = imports.list_import_sessions(ctx)["items"][0]
    assert again["photos_all_copied"] and not again["safe_to_delete_originals"]
    assert again["left_out"] == {"count": 1, "names": [name]}
    page = imports.list_left_out_files(ctx, again["session_id"])
    assert page["total"] == 1 and [(f["file_name"], f["why"]) for f in page["items"]] == [(name, why)]


def test_an_edited_copy_is_kept_as_a_version_so_nothing_is_left_out(card, ctx):      # CC-093
    """Before, IMG_E1234 was read for its edits and listed as left out: lost once the card was cleared."""
    make_photo(card / "IMG_1234.jpg", taken="2018-03-12 10:00:00")
    make_photo(card / "IMG_E1234.jpg", taken="2018-03-12 10:00:00", colour=(9, 99, 9))
    s, _ = _import(ctx, card)
    assert s["left_out"] == {"count": 0, "names": []} and s["safe_to_delete_originals"]
    reasons = [r[0] for r in runtime.db().query("SELECT revision_reason FROM UniquePhotos ORDER BY rowid")]
    assert "edited_version" in reasons
    assert runtime.db().query_one("SELECT COUNT(DISTINCT photo_id) FROM UniquePhotos")[0] == 2   # good.jpg and IMG_1234


@pytest.mark.parametrize("when", ["before", "just after"])
def test_a_move_counts_what_was_removed_also_when_cut_off(card, ctx, monkeypatch, when):      # CC-091
    """After an interrupted Move the app said nothing is deleted from the originals, and 137 of 150 were gone."""
    from core.archive import _filing
    make_photo(card / "two.jpg", taken="2018-03-05 10:00:00", colour=(9, 9, 99))
    _cut(make_photo(card / "bad.jpg", taken="2018-03-06 10:00:00", colour=(9, 99, 9)), 0.6)
    (card / "notes.txt").write_text("hello")
    real, gone, stopped = os.unlink, [], threading.Event()

    def cut_off(path, **kw):  # type: ignore[no-untyped-def]
        if Path(path).parent == card:
            if len(gone) == 1:
                if when == "just after":                  # the file is gone, the note of it was never made
                    real(path, **kw)
                stopped.set()
                raise SystemExit("the power went")
            gone.append(path)
        real(path, **kw)
    monkeypatch.setattr(_filing.os, "unlink", cut_off)
    rid = imports.add_import_source(ctx, str(card), name="Card", kind="card")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid}], "originals": "move"})
    assert job and stopped.wait(60)
    runtime.db().write(lambda c: c.execute("UPDATE Jobs SET state = 'interrupted' WHERE id = ?", (job,)))   # as the next start does
    s = imports.list_import_sessions(ctx)["items"][0]
    left = 3 if when == "before" else 2
    assert (s["originals_deleted"], s["originals_left"]) == (4 - left, left) and len(list(card.iterdir())) == left
    monkeypatch.setattr(_filing.os, "unlink", real)
    _filing._delete_originals(s["session_id"])
    s = imports.get_import_session(ctx, s["session_id"])
    assert (s["originals_deleted"], s["originals_deleted_damaged"], s["originals_left"]) == (3, 1, 1)
    assert [p.name for p in card.iterdir()] == ["notes.txt"]


def test_a_live_photo_counts_once_in_the_preview(card, ctx):
    """N2: "Import 27 photos", then 25: the clips of Live Photos were counted as photos of their own."""
    make_photo(card / "IMG_7.jpg", taken="2018-03-12 10:00:00")
    make_video(card / "IMG_7.mov")
    make_video(card / "alone.mov")
    rid = imports.add_import_source(ctx, str(card), name="Card", kind="card")["root_id"]
    assert imports.preview_import(ctx, {"sources": [{"root_id": rid}]})["to_import"] == 3
