"""The export preview counted over every photo (CC-048): how many go out each way, each photo note once
with its count, and the Lightroom catalog note only when a photo's Lightroom XMP goes out."""
from __future__ import annotations

from core.checkout import service as checkout
from core.checkout._export import LIGHTROOM_WARNING

WAITING = "The date is waiting for review, so it goes out as it was imported"
LR_XMP = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description '
          b'xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" xmp:CreatorTool="Adobe Photoshop Lightroom Classic" '
          b'crs:Exposure2012="+0.50"/></rdf:RDF></x:xmpmeta>')


def _waiting(lib, pid):
    lib.sql("INSERT INTO UnreliableDates (file_hash, source_path, photo_id, review_status) "
            "SELECT file_hash, 'x', photo_id, 'Pending' FROM UniquePhotos WHERE photo_id = ?", (pid,))


def test_each_note_is_counted_once_over_every_photo(lib, ctx):
    ids = [lib.photo(f"2019-06-14_10-00-0{i}.jpg", taken="2020-01-01T00:00:00") for i in range(4)]
    for pid in ids[:3]:
        _waiting(lib, pid)
    p = checkout.preview_export(ctx, ids, picture="original")
    assert p["photos"] == 4 and p["images"] == {"copy_with_metadata": 4}
    assert p["notes"] == [{"text": WAITING, "photos": 3}]
    assert LIGHTROOM_WARNING not in p["warnings"]                 # nothing came from Lightroom


def test_the_lightroom_note_only_when_its_xmp_goes_out(lib, ctx):
    plain = lib.photo("2019-06-14_10-00-00.jpg")
    lib.sidecar(plain, "2019-06-14_10-00-00.xmp", content=b"<x:xmpmeta>digiKam</x:xmpmeta>")
    assert LIGHTROOM_WARNING not in checkout.preview_export(ctx, [plain])["warnings"]
    lr = lib.photo("2019-06-14_10-00-01.jpg")
    lib.sidecar(lr, "2019-06-14_10-00-01.xmp", content=LR_XMP)
    assert checkout.preview_export(ctx, [plain, lr])["warnings"].count(LIGHTROOM_WARNING) == 1
    # its XMP not chosen: nothing of Lightroom's goes out, so the note does not apply
    assert LIGHTROOM_WARNING not in checkout.preview_export(ctx, [lr], sidecar_formats=["aae"])["warnings"]
