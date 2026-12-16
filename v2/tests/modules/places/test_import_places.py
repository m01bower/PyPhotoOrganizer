"""run_record_import_places (CC-004 item 8): archive's finish step hands each import over."""
from __future__ import annotations

import pytest

import core.places.service as places
import core.settings.service as settings
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now


def _staged(lib, pid: int, session: str = "s1") -> None:  # type: ignore[no-untyped-def]
    def ins(c):  # type: ignore[no-untyped-def]
        c.execute("INSERT OR IGNORE INTO ImportSession (session_id, start_timestamp) VALUES (?, ?)", (session, utc_now()))
        c.execute("INSERT INTO ImportStaging (session_id, source_path, original_filename, photo_id, status, status_timestamp) "
                  "VALUES (?, 'src/x.jpg', 'x.jpg', ?, 'Archived', ?)", (session, pid, utc_now()))
    lib.db.write(ins)


def test_camera_gps_and_place_words_of_the_import(lib, ctx):
    gps, words, other, plain = (lib.photo(n) for n in ("gps.jpg", "words.jpg", "other.jpg", "plain.jpg"))
    for pid in (gps, words, plain):
        _staged(lib, pid)
    lib.evidence(gps, "Composite", "GPSLatitude", "36.7456")
    lib.evidence(gps, "Composite", "GPSLongitude", "-3.8763")
    lib.evidence(words, "XMP-photoshop", "City", "Nerja")
    lib.evidence(words, "XMP-photoshop", "Country", "Spain")
    lib.evidence(other, "Composite", "GPSLatitude", "36.7456")       # not of this import
    lib.evidence(other, "Composite", "GPSLongitude", "-3.8763")
    assert places.run_record_import_places(ctx, "s1") == {"changed": 2, "failed": []}
    assert lib.approved(gps)["method"] == "camera" and lib.approved(gps)["city"] == "Nerja"
    [s] = [r for r in lib.positions(words) if r["status"] == "suggested"]
    assert (s["method"], s["country"], s["city"]) == ("place_name", "Spain", "Nerja")
    assert lib.positions(other) == [] and lib.positions(plain) == []
    assert places.run_record_import_places(ctx, "s1") == {"changed": 0, "failed": []}    # already placed


def test_nothing_while_the_map_is_off_and_unknown_session(lib, ctx):
    pid = lib.photo("gps.jpg")
    _staged(lib, pid)
    lib.evidence(pid, "Composite", "GPSLatitude", "36.7456")
    lib.evidence(pid, "Composite", "GPSLongitude", "-3.8763")
    settings.set_feature(ctx, "map_places", False)
    assert places.run_record_import_places(ctx, "s1") == {"changed": 0, "failed": []}
    assert lib.positions(pid) == []
    with pytest.raises(ServiceError) as e:
        places.run_record_import_places(ctx, "no-such-import")
    assert e.value.code is ErrorCode.NOT_FOUND
