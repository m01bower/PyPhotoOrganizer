"""How tests/fixtures/library_684774b.zip was made: a library of made-up photos as the version of commit 684774b
leaves it, with every kind of change written by it or still waiting. Not run by the tests.

To make it again: with PYTHONPATH set to the v2 folder of a checkout of 684774b, EXPECT set to that checkout's
core folder, and a HOME, XDG_CONFIG_HOME and PYPHOTO_MACHINE_ID_FILE of its own:
    python make_library_684774b.py <empty folder>
then zip real.db, ids.json and archive/ of that folder.
"""
import json, os, sys
from pathlib import Path
import core
assert os.environ["EXPECT"] in core.__file__, core.__file__
from core.archive import service as archive
from core.contracts.context import RequestContext
from core.imports import service as imports
from core.places import service as places
from core.ratings import service as ratings
from core.review import service as review
from core.settings import service as settings
from core.shared import runtime
from tests import real_import
from tests.photo_factory import make_photo, make_sidecar, make_video

lib = Path(sys.argv[1]); card, later = lib / "card", lib / "later"
ctx = RequestContext.new("screen")
db = real_import.start(lib)
n = iter(range(1, 99))
def photo(name, folder=card, **kw):
    i = next(n)
    kw.setdefault("size", (480, 360))
    return make_photo(folder / f"{name}.jpg", taken=kw.pop("taken", f"2018:{1 + i // 28:02d}:{1 + i % 28:02d} 10:{i % 60:02d}:11"), **kw)
L = "XMP-xmp:Label"
photo("COLOUR_WRITTEN", rating=4); photo("COLOUR_QUEUED", rating=4); photo("TWO_WRITTEN", rating=4, extra={L: "Red"})
photo("TWO_QUEUED", rating=4, extra={L: "Red"}); photo("ZERO", rating=4); photo("ZERO_QUEUED", rating=4)
photo("UNDONE", rating=4, extra={L: "Red"}); photo("UNDONE_QUEUED", rating=4)
photo("WORD", rating=3, extra={L: "To Print"}); photo("REJECTED", rating=-1)
photo("STARRED", rating=5); photo("LABELLED", extra={L: "Green"})
photo("TAG_ADD", extra={"XMP-dc:Subject": ["Aa", "Bb"], "IPTC:Keywords": ["Aa", "Bb"]})
photo("TAG_ADD_WRITTEN", extra={"XMP-dc:Subject": ["Aa", "Bb"], "IPTC:Keywords": ["Aa", "Bb"]})
photo("TAG_OFF", extra={"XMP-dc:Subject": ["Wrong", "Right"]}); photo("TAG_NEST", tags=["Places|Beach"])
photo("TAG_ONLY", extra={"XMP-dc:Subject": ["Cats"]})
text = {"XMP-dc:Title": "Own title", "IPTC:ObjectName": "Own name", "EXIF:XPTitle": "Own XP", "XMP-dc:Description": "Own caption", "IPTC:Caption-Abstract": "Own abstract"}
photo("CAPTION", extra=text); photo("CAPTION_WRITTEN", extra=text); photo("TITLE", extra=text); photo("TITLE_UNDONE", extra=text)
photo("FAV", extra={"XMP-pyphoto:Favourite": "True"}); photo("FAV_STAR", extra={"XMP-pyphoto:Favourite": "True"}, rating=2)
photo("DATE", offset="+02:00", extra={"EXIF:OffsetTimeDigitized": "+02:00"}); photo("DATE_DAY", offset="+02:00"); photo("GPS", gps=(41.3851, 2.1734)); photo("GPS_AREA", gps=(41.3851, 2.1734))
make_sidecar(photo("SIDE"), "xmp", **{"XMP-dc:Subject": ["Family"], "XMP-xmp:Rating": 3})
make_sidecar(photo("SIDE_COLOUR"), "xmp", **{"XMP-xmp:Rating": 3})
photo("PLAIN"); photo("PEOPLE", extra={"XMP-iptcExt:PersonInImage": ["Anna"]}); photo("ROT", extra={"EXIF:Orientation": 6})
make_video(card / "FILM.mov")
photo("WAIT_STAR", later, rating=4, extra={"XMP-dc:Subject": ["Waiting"]}); photo("WAIT_MINE", later, rating=4); photo("WAIT_PLAIN", later)
photo("REJ", later, rating=3)
def run(folder, first):
    rid = imports.add_import_source(ctx, str(folder), name=folder.name, kind="folder")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "review_first": first}], "min_file_size": 0})
    assert runtime.jobs().wait(job, timeout=300) == "succeeded", runtime.jobs().get_job(ctx, job)
    real_import.wait_for_background_jobs()
settings.set_feature(ctx, "review_before_archive", True)
run(card, False); run(later, True)
ID = {r[0].rsplit(".", 1)[0]: r[1] for r in db.query("SELECT original_filename, photo_id FROM ImportStaging WHERE photo_id IS NOT NULL")}
def do(fn, *names, **kw):
    r = fn(RequestContext.new("screen"), [ID[x] for x in names], **kw)
    assert not r["failed"], (fn, names, r)
def quiet(): real_import.wait_for_background_jobs()
do(ratings.set_rating, "ZERO", "ZERO_QUEUED", rating=5); quiet()
for who in ("UNDONE", "UNDONE_QUEUED"):
    do(ratings.set_rating, who, rating=2); quiet()
    if who == "UNDONE": ratings.undo_last_apply(RequestContext.new("screen")); quiet()
do(ratings.set_colour_label, "COLOUR_WRITTEN", label="Yellow"); do(ratings.set_rating, "TWO_WRITTEN", rating=2); do(ratings.set_rating, "ZERO", rating=0)
quiet(); do(ratings.add_tags, "TAG_ADD_WRITTEN", tag_paths=["Mine"]); do(ratings.add_tags, "TAG_OFF", tag_paths=["Wrong"]); quiet()
do(ratings.set_photo_text, "CAPTION_WRITTEN", caption="Typed"); quiet(); do(ratings.set_photo_text, "TITLE_UNDONE", title="Typed"); quiet()
from core.filewriter import service as fw
from core.contracts.errors import ServiceError
try:
    runtime.jobs().wait(fw.start_write_to_files(ctx, {"kind": "pending"}), timeout=300)     # Run now: all of these are written
except ServiceError as e: print("run now:", e)
quiet()
# what the old version left queued: its writes asked for while another ran stayed waiting until Run now
settings.set_feature(ctx, "write_into_files", False)
ratings.undo_last_apply(RequestContext.new("screen"))                       # TITLE_UNDONE
do(ratings.set_rating, "ZERO_QUEUED", rating=0); do(ratings.set_colour_label, "COLOUR_QUEUED", "SIDE_COLOUR", label="Yellow"); do(ratings.set_rating, "TWO_QUEUED", rating=2)
do(ratings.set_rating, "UNDONE_QUEUED", rating=3); ratings.undo_last_apply(RequestContext.new("screen"))
do(ratings.set_rating, "WORD", rating=5); do(ratings.set_colour_label, "REJECTED", label="Blue")
do(ratings.add_tags, "TAG_ADD", "TAG_NEST", tag_paths=["Mine"]); do(ratings.remove_tags, "TAG_OFF", tag_paths=["Wrong"])
do(ratings.set_photo_text, "CAPTION", caption="Typed"); do(ratings.set_photo_text, "TITLE", title="Typed")
ratings.toggle_favourite(ctx, [ID["PLAIN"]]); do(ratings.set_rating, "FAV_STAR", rating=3)
do(review.set_taken_date, "DATE", use_suggestion=True); do(review.set_taken_date, "DATE_DAY", date={"value": "2016-05-05", "precision": "day"})
do(places.set_photo_place, "GPS_AREA", place={"how": "area", "country": "Spain"})
do(ratings.set_rating, "WAIT_MINE", rating=2)
job = archive.reject_waiting_photos(ctx, [ID["REJ"]]); quiet()
settings.set_feature(ctx, "write_into_files", True); quiet()
json.dump(ID, open(lib / "ids.json", "w"))
print(json.dumps({"pending": db.query_one("SELECT COUNT(*) FROM PendingFileWrites")[0], "marks": [tuple(r) for r in db.query("SELECT photo_id, rating, color_label, written_to_file FROM PhotoMarks")]}))
runtime.stop_engine()
