"""A decision made while the photo's file is being written (the import's own write job: photo ID, original
folder, tags) is never lost: it is on the photo's current revision once the write has made its new
revision, and the file gets it at the next write.

The race is made certain: the write job is held inside ExifTool's write of the one photo (after it read the
photo's tags from the database, before the new file is hashed and recorded) while the test makes the
decision; then the write goes on. Synthetic files only, the real engine on a throwaway database.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable

import pytest

from core.contracts.context import RequestContext
from core.edits import service as edits
from core.filewriter import service as fw
from core.ratings import service as ratings
from core.review import service as review
from core.review._state import CURRENT_REVISION
from core.shared import date_unknown, exiftool, photo_files, runtime, storage
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="needs ExifTool")


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    yield tmp_path / "lib"
    runtime.stop_engine()


class Held:
    """ExifTool's write of one photo waits inside the write job until go is set."""

    def __init__(self, monkeypatch: Any, pid: int):
        self.pid, self.entered, self.go = pid, threading.Event(), threading.Event()
        real = exiftool.write_tags

        def held(path: Path, tags: dict[str, Any], **kw: Any) -> None:
            if tags.get("XMP-pyphoto:PhotoID") == self.pid and not self.entered.is_set():
                self.entered.set()
                assert self.go.wait(60)
            real(path, tags, **kw)
        monkeypatch.setattr(exiftool, "write_tags", held)


def _current(pid: int) -> Any:
    return runtime.db().query_one(f"SELECT * FROM UniquePhotos WHERE file_hash = ({CURRENT_REVISION.format(pid='?')})",
                                  (pid,))


def _file_tags(pid: int) -> dict[str, Any]:
    row = _current(pid)
    return exiftool.read_tags([storage.resolve(runtime.db(), row["root_id"], row["relative_path"])])[0]


def _settle(ctx: RequestContext) -> None:
    real_import.wait_for_background_jobs()
    if fw.get_pending_writes_summary(ctx)["photos"]:           # what waited for the next run
        job = fw.start_write_to_files(ctx, {"kind": "pending"})
        assert runtime.jobs().wait(job, timeout=60) == "succeeded"
    assert fw.get_pending_writes_summary(ctx)["photos"] == 0


def _race(ctx: RequestContext, monkeypatch: Any, pid: int, decide: Callable[[], Any]) -> Any:
    """Start a write of pid, hold it inside ExifTool, make the decision, let the write go on."""
    held = Held(monkeypatch, pid)
    time.sleep(1.1)              # the private Written time differs from the import's write: a new file, a new hash
    fw.run_queue_writes(ctx, [pid], ["photo_id", "original_folder"])     # as the import's own write
    assert held.entered.wait(60)
    before = _current(pid)["file_hash"]
    out: list[Any] = []
    t = threading.Thread(target=lambda: out.append(decide()))
    t.start()
    t.join(5)              # a decision that moves the file waits for the write (its database change is made)
    held.go.set()
    t.join(60)
    assert not t.is_alive() and out
    real_import.wait_for_background_jobs()
    assert _current(pid)["file_hash"] != before                     # the write made its new revision
    _settle(ctx)
    assert photo_files.busy() == []
    return out[0]


def _photo(lib: Path, ctx: RequestContext) -> int:
    card = lib / "card"
    make_photo(card / "IMG_0001.JPG", taken="2016-08-20 14:30:00")
    return real_import.run(ctx, card)["IMG_0001.JPG"]


def _archive_files(lib: Path) -> list[Path]:
    return [p for p in (lib / "archive").rglob("*") if p.is_file()]


def test_an_accepted_date_stays_on_the_current_revision(lib, ctx, monkeypatch):
    pid = _photo(lib, ctx)
    assert _current(pid)["date_source"] != "operator"
    r = _race(ctx, monkeypatch, pid, lambda: review.set_taken_date(ctx, [pid], None, True, None))
    assert r["changed"] == 1
    now = _current(pid)
    assert (now["date_source"], now["date_level"], now["date_score"]) == ("operator", 1, 100)
    assert _file_tags(pid).get("XMP-pyphoto:DateDecided") == "2016-08-20T14:30:00"


def test_a_corrected_date_stays_and_its_file_is_refiled_after_the_write(lib, ctx, monkeypatch):
    pid = _photo(lib, ctx)
    r = _race(ctx, monkeypatch, pid, lambda: review.set_taken_date(
        ctx, [pid], {"value": "1987-05-04", "precision": "day"}, False, None))
    assert r["changed"] == 1
    now = _current(pid)
    assert (now["create_datetime"], now["date_precision"], now["date_source"]) == ("1987-05-04", "day", "operator")
    assert "1987" in now["relative_path"]                                     # refiled under its new date
    files = _archive_files(lib)
    assert [p.name for p in files] == [Path(now["relative_path"]).name]        # one file, where the record says
    tags = _file_tags(pid)
    assert tags.get("XMP-pyphoto:DateDecided") == "1987-05-04" and tags.get("XMP-pyphoto:PhotoID") == pid


def test_date_unknown_stays(lib, ctx, monkeypatch):
    pid = _photo(lib, ctx)
    _race(ctx, monkeypatch, pid, lambda: review.set_date_unknown(ctx, [pid], "before_1950"))
    assert _current(pid)["date_source"] == date_unknown.SOURCE["before_1950"]
    assert _file_tags(pid).get("XMP-pyphoto:DateUnknown") == "before_1950"


@pytest.mark.parametrize("what", ["rating", "title", "tag", "turn"])
def test_other_changes_made_during_the_write_reach_the_file(lib, ctx, monkeypatch, what):
    pid = _photo(lib, ctx)
    decide = {"rating": lambda: ratings.set_rating(ctx, [pid], 4),
              "title": lambda: ratings.set_photo_text(ctx, [pid], title="Lake Bled"),
              "tag": lambda: ratings.add_tags(ctx, [pid], ["Family|Anna"]),
              "turn": lambda: edits.update_orientation(ctx, [pid], 1)}[what]
    assert _race(ctx, monkeypatch, pid, decide)["changed"] == 1
    tags = _file_tags(pid)
    expected = {"rating": ("XMP-xmp:Rating", 4), "title": ("XMP-dc:Title", "Lake Bled"),
                "tag": ("XMP-lr:HierarchicalSubject", "Family|Anna"), "turn": ("IFD0:Orientation", 6)}[what]
    assert tags.get(expected[0]) == expected[1], {k: v for k, v in tags.items() if "XMP" in k or "Orient" in k}
    assert tags.get("XMP-pyphoto:PhotoID") == pid


def test_a_decision_made_while_a_new_revision_is_copied_goes_to_the_new_revision(lib, ctx, monkeypatch):
    """Check-in, Apply rotations and replace-a-copy put a new file in the photo's place (add_revision): the
    decision made while the files were copied is on the new revision, not left on the old one."""
    import shutil
    import core.archive.service as archive
    from core.archive import _revisions
    pid = _photo(lib, ctx)
    row = _current(pid)
    edited = lib / "archive" / "_work" / "edited.jpg"
    edited.parent.mkdir(parents=True)
    shutil.copy2(storage.resolve(runtime.db(), row["root_id"], row["relative_path"]), edited)
    with edited.open("ab") as f:
        f.write(b"\0edited")
    copy = _revisions._copy_checked
    decided: list[Any] = []

    def copy_and_decide(src: Path, dst: Path, expected: str) -> None:
        copy(src, dst, expected)
        if not decided:
            decided.append(review.set_taken_date(ctx, [pid], None, True, None))
    monkeypatch.setattr(_revisions, "_copy_checked", copy_and_decide)
    new_hash = archive.run_add_revision(ctx, pid, row["root_id"], "_work/edited.jpg", "check_in")
    assert decided and decided[0]["changed"] == 1
    now = _current(pid)
    assert now["file_hash"] == new_hash and now["revised_photo"] == row["file_hash"]
    assert (now["date_source"], now["date_level"], now["date_score"]) == ("operator", 1, 100)
    real_import.wait_for_background_jobs()
