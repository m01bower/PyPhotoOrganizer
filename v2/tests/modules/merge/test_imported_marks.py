"""Tags, stars, colour labels and favourites already in a photo's files are the photo's own after an import
(Spec 3: "stored with origin imported"), through real imports of made-up photos, with and without approval."""
from __future__ import annotations

import pytest

from core.archive import service as archive
from core.contracts.context import RequestContext
from core.dates import service as dates
from core.filters import service as filters
from core.imports import service as imports
from core.merge import _imported
from core.ratings import service as ratings
from core.settings import service as settings
from core.shared import exiftool, runtime, storage
from tests import real_import
from tests.photo_factory import make_photo, make_sidecar

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed for a real import")
WANT = {"hier.jpg": ["Places|Beach"], "iptc.jpg": ["Dog", "Garden"], "subject.jpg": ["Boat"], "side.jpg": ["Family"],
        "both.jpg": ["Family", "Places|Beach"], "none.jpg": []}


@pytest.fixture
def ctx():
    return RequestContext.new("test")


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    real_import.start(tmp_path / "lib")
    yield tmp_path / "lib"
    runtime.stop_engine()


def _import(ctx, lib, review_first: bool) -> dict[str, int]:
    card = lib / "card"
    day = iter(range(10, 28))

    def photo(name: str, **kw):
        return make_photo(card / name, taken=f"2019-06-{next(day)} 10:00:00", **kw)
    photo("hier.jpg", tags=["Places|Beach"])
    photo("iptc.jpg", extra={"IPTC:Keywords": ["Dog", "Garden"]})
    photo("subject.jpg", rating=4, extra={"XMP-dc:Subject": ["Boat"], "XMP-xmp:Label": "Red"})
    make_sidecar(photo("side.jpg"), "xmp", **{"XMP-dc:Subject": ["Family"], "XMP-xmp:Rating": 3})
    make_sidecar(photo("both.jpg", extra={"XMP-dc:Subject": ["Beach"]}), "xmp",
                 **{"XMP-lr:HierarchicalSubject": ["Places|Beach", "Family"]})
    photo("none.jpg")
    if review_first:
        settings.set_feature(ctx, "review_before_archive", True)
    rid = imports.add_import_source(ctx, str(card), name="Card", kind="card")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "review_first": review_first}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    real_import.wait_for_background_jobs()
    return {r[0]: r[1] for r in runtime.db().query("SELECT original_filename, photo_id FROM ImportStaging")}


def _tags(pid: int) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in runtime.db().query(
        "SELECT tag_path, origin FROM PhotoTags WHERE photo_id = ? AND removed_timestamp IS NULL ORDER BY tag_path", (pid,))]


def _check(ids: dict[str, int]) -> None:
    for name, want in WANT.items():
        assert _tags(ids[name]) == [(t, "imported") for t in want], name
    marks = {r[0]: (r[1], r[2], r[3]) for r in runtime.db().query(
        "SELECT photo_id, rating, color_label, origin FROM PhotoMarks")}
    assert marks == {ids["subject.jpg"]: (4, "Red", "imported"), ids["side.jpg"]: (3, None, "imported")}


@pytest.mark.parametrize("review_first", [False, True])
def test_an_import_keeps_the_tags_stars_and_label_of_file_and_sidecar(lib, ctx, review_first):
    ids = _import(ctx, lib, review_first)
    _check(ids)                                               # also while they wait for approval
    if review_first:
        job = archive.approve_waiting_photos(ctx, list(ids.values()))
        assert runtime.jobs().wait(job, timeout=120) == "succeeded"
        real_import.wait_for_background_jobs()
        _check(ids)
    assert filters.get_photo(ctx, ids["hier.jpg"])["tags"] == ["Places|Beach"]          # what the panel shows
    # a sidecar is not copied into the archive: its tags are written into the photo itself, at once
    row = runtime.db().query_one("SELECT root_id, relative_path FROM UniquePhotos WHERE photo_id = ? AND "
                                 "relative_path IS NOT NULL", (ids["side.jpg"],))
    tags = exiftool.read_tags([storage.resolve(runtime.db(), row[0], row[1])])[0]
    assert tags["XMP-dc:Subject"] == "Family" or tags["XMP-dc:Subject"] == ["Family"]
    job = dates.start_check_archive(ctx, ["in_files"])
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    found = runtime.jobs().get_job(ctx, job)["result"]["findings"]
    assert found == [], found


def test_a_favourite_in_a_sidecar_is_kept_while_the_photo_waits_and_after(lib, ctx):
    card = lib / "card"
    make_sidecar(make_photo(card / "a.jpg"), "takeout", favorited=True)
    make_photo(card / "b.jpg", taken="2018-06-14 10:00:00")
    (card / ".picasa.ini").write_text("[b.jpg]\nstar=yes\nkeywords=Dog,Garden\n", encoding="utf-8")
    settings.set_feature(ctx, "review_before_archive", True)
    rid = imports.add_import_source(ctx, str(card), name="Card", kind="card")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "review_first": True}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    real_import.wait_for_background_jobs()
    ids = {r[0]: r[1] for r in runtime.db().query("SELECT original_filename, photo_id FROM ImportStaging")}
    q = ("SELECT photo_id, origin, file_hash IS NOT NULL FROM TriageActions WHERE action_type = 'favorite' "
         "ORDER BY photo_id")
    a, b = ids["a.jpg"], ids["b.jpg"]
    assert [tuple(r) for r in runtime.db().query(q)] == [(a, "imported", 0), (b, "imported", 0)]
    assert _tags(b) == [("Dog", "imported"), ("Garden", "imported")]
    runtime.jobs().wait(archive.approve_waiting_photos(ctx, [a, b]), timeout=120)
    real_import.wait_for_background_jobs()
    assert [tuple(r) for r in runtime.db().query(q)] == [(a, "imported", 1), (b, "imported", 1)]


def test_photos_imported_before_get_theirs_once_and_nothing_a_person_did_is_changed(lib, ctx):
    ids = _import(ctx, lib, False)
    runtime.db().write(lambda c: (c.execute("DELETE FROM PhotoTags"), c.execute("DELETE FROM PhotoMarks")))  # as before
    ratings.add_tags(ctx, [ids["iptc.jpg"]], ["Dog"])
    ratings.remove_tags(ctx, [ids["iptc.jpg"]], ["Dog"])      # a person took this one off
    ratings.set_rating(ctx, [ids["side.jpg"]], 5)
    real_import.wait_for_background_jobs()
    assert _imported.catch_up()["photos"] == 5
    assert _tags(ids["iptc.jpg"]) == [("Garden", "imported")]
    assert _tags(ids["hier.jpg"]) == [("Places|Beach", "imported")] and _tags(ids["both.jpg"]) == [
        ("Family", "imported"), ("Places|Beach", "imported")]
    rating = dict(runtime.db().query("SELECT photo_id, rating FROM PhotoMarks"))
    assert rating == {ids["side.jpg"]: 5, ids["subject.jpg"]: 4}
    ratings.remove_tags(ctx, [ids["hier.jpg"]], ["Places|Beach"])
    assert _imported.catch_up()["photos"] == 0 and _tags(ids["hier.jpg"]) == []       # once: a removed tag stays off


def test_a_title_only_in_the_sidecar_is_written_into_the_library_copy_never_the_source(lib, ctx):
    """Audit decision 3 (24 Dec 2026): a title found only in a notes file goes into the library copy; the source
    photo and its sidecar are only read."""
    import hashlib
    card = lib / "card"
    side = make_sidecar(make_photo(card / "titled.jpg", taken="2019-06-10 10:00:00"), "xmp", **{"XMP-dc:Title": "Rialto"})
    src = card / "titled.jpg"
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (src, side)}
    rid = imports.add_import_source(ctx, str(card), name="Card", kind="card")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid}]})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    real_import.wait_for_background_jobs()
    pid = runtime.db().query_one("SELECT photo_id FROM ImportStaging WHERE original_filename = 'titled.jpg'")[0]
    row = runtime.db().query_one("SELECT root_id, relative_path FROM UniquePhotos WHERE photo_id = ? AND "
                                 "relative_path IS NOT NULL", (pid,))
    tags = exiftool.read_tags([storage.resolve(runtime.db(), row[0], row[1])])[0]
    assert tags.get("XMP-dc:Title") == "Rialto"
    assert {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (src, side)} == before
    assert "XMP-dc:Title" not in exiftool.read_tags([src])[0]
