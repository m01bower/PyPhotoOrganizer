"""A photo's title at import (CC-071, CC-073): read from XMP-dc:Title (the master), IPTC Object Name, Windows'
XPTitle, the Headline and Windows' XPSubject, in that order; a title the operator typed is never replaced by a later import; every
grid cell carries the title and caption; the search box finds them. Synthetic files only."""
from __future__ import annotations

import pytest

from core.contracts.context import RequestContext
from core.filters import service as filters
from core.ratings import service as ratings
from core.shared import exiftool, runtime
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
    yield tmp_path
    runtime.stop_engine()


def _title(pid: int) -> str | None:
    return runtime.db().query_one("SELECT title FROM PhotoFields WHERE photo_id = ?", (pid,))[0]


def test_every_title_field_is_read_best_first(lib, ctx):
    card = lib / "card"
    make_photo(card / "A.JPG", title="From XMP", extra={"IPTC:ObjectName": "From IPTC", "XMP-photoshop:Headline": "Headline"})
    make_photo(card / "B.JPG", extra={"IPTC:ObjectName": "Object name only"})
    make_photo(card / "C.JPG", extra={"XMP-photoshop:Headline": "A headline"})
    make_photo(card / "D.JPG", extra={"EXIF:XPTitle": "Windows title"})
    make_photo(card / "E.JPG", extra={"EXIF:XPSubject": "Windows subject"})
    make_photo(card / "F.JPG", extra={"EXIF:XPTitle": "Title wins", "EXIF:XPSubject": "Subject loses"})
    make_photo(card / "G.JPG")
    make_photo(card / "M.JPG", extra={"EXIF:XPTitle": "Windows beats headline", "XMP-photoshop:Headline": "Headline"})
    make_photo(card / "N.JPG", extra={"IPTC:ObjectName": "IPTC beats Windows", "EXIF:XPTitle": "Windows"})
    ids = real_import.run(ctx, card)
    assert {n: _title(pid) for n, pid in ids.items()} == {
        "A.JPG": "From XMP", "B.JPG": "Object name only", "C.JPG": "A headline", "D.JPG": "Windows title",
        "E.JPG": "Windows subject", "F.JPG": "Title wins", "G.JPG": None,
        "M.JPG": "Windows beats headline", "N.JPG": "IPTC beats Windows"}


def test_a_typed_title_stays_after_another_import(lib, ctx):
    card = lib / "card"
    make_photo(card / "H.JPG", extra={"XMP-photoshop:Headline": "From the file"})
    pid = real_import.run(ctx, card)["H.JPG"]
    assert _title(pid) == "From the file"
    ratings.set_photo_text(ctx, [pid], title="Grandma's 80th")
    second = lib / "card2"
    make_photo(second / "H.JPG", extra={"XMP-photoshop:Headline": "From the file"})     # the same picture again
    real_import.run(ctx, second)
    assert _title(pid) == "Grandma's 80th"


def test_grid_cells_carry_the_title_and_the_search_finds_it(lib, ctx):
    card = lib / "card"
    make_photo(card / "K.JPG", title="Lighthouse at dusk", extra={"XMP-dc:Description": "Taken from the ferry"})
    make_photo(card / "L.JPG")
    ids = real_import.run(ctx, card)
    page = filters.list_photos(ctx, None, page_size=10)
    cells = {p["photo_id"]: p for p in page["items"]}
    assert cells[ids["K.JPG"]]["title"] == "Lighthouse at dusk"
    assert cells[ids["K.JPG"]]["caption"] == "Taken from the ferry"
    assert cells[ids["L.JPG"]]["title"] is None
    found = filters.find_photos(ctx, "lighthouse")
    assert any(c["label"].startswith("Anywhere") for c in found["chips"])
    assert [p["photo_id"] for p in found["photos"]["items"]] == [ids["K.JPG"]]
    assert [p["photo_id"] for p in filters.find_photos(ctx, "l.jpg")["photos"]["items"]] == [ids["L.JPG"]]  # the name it came with
    assert [p["photo_id"] for p in filters.find_photos(ctx, "ferry")["photos"]["items"]] == [ids["K.JPG"]]
