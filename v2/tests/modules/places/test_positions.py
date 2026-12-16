"""L3 rules for positions: camera GPS, placing by hand, suggestions and their review."""
from __future__ import annotations

import json

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.places import service as places
from core.shared import runtime

NERJA = (36.7465, -3.8791)


def _suggest(ctx, ids=None):
    job = places.start_location_suggestions(ctx, ids)
    runtime.jobs().wait(job)
    return runtime.jobs().get_job(ctx, job)


def _open(lib, pid):
    return [r for r in lib.positions(pid) if r["status"] == "suggested"]


def test_camera_gps_is_recorded_with_its_place_name(lib, ctx):
    pid = lib.photo("IMG_1.jpg")
    lib.evidence(pid, "Composite", "GPSLatitude", str(NERJA[0]))
    lib.evidence(pid, "Composite", "GPSLongitude", str(NERJA[1]))
    lib.evidence(pid, "Composite", "GPSDateTime", "2019:06:14 08:00:00Z")
    job = _suggest(ctx)
    assert job["state"] == "succeeded" and job["result"]["camera_positions"] == 1
    a = lib.approved(pid)
    assert (a["method"], a["precision"], a["gps_datetime"]) == ("camera", "exact", "2019-06-14T08:00:00Z")
    assert (a["country"], a["region"], a["city"]) == ("Spain", "Andalusia", "Nerja")


def test_file_gps_wins_and_a_far_sidecar_flags_places_disagree(lib, ctx):
    pid = lib.photo("IMG_2.jpg")
    lib.evidence(pid, "Composite", "GPSLatitude", "36.75")
    lib.evidence(pid, "Composite", "GPSLongitude", "-3.87")
    lib.db.write(lambda c: c.execute(
        "INSERT INTO MetadataEvidence (session_id, photo_id, source_path, origin, tag_group, tag_name, value, "
        "read_timestamp) VALUES ('s1', ?, 'x.xmp', 'sidecar', 'XMP-exif', ?, ?, 'now')", (pid, "GPSLatitude", "59.33")))
    lib.db.write(lambda c: c.execute(
        "INSERT INTO MetadataEvidence (session_id, photo_id, source_path, origin, tag_group, tag_name, value, "
        "read_timestamp) VALUES ('s1', ?, 'x.xmp', 'sidecar', 'XMP-exif', ?, ?, 'now')", (pid, "GPSLongitude", "18.06")))
    _suggest(ctx)
    assert lib.approved(pid)["latitude"] == 36.75
    assert lib.db.query_one("SELECT issue FROM PhotoIssues WHERE photo_id = ?", (pid,))[0] == "places_disagree"


def test_time_neighbours_within_the_window_and_distance(lib, ctx):
    before, after = lib.photo("A.jpg", "2019-06-14T10:00:00"), lib.photo("B.jpg", "2019-06-14T11:30:00")
    lib.camera_gps(before, 36.7465, -3.8791)
    lib.camera_gps(after, 36.7468, -3.8793)                  # about 40 m apart
    between = lib.photo("C.jpg", "2019-06-14T10:14:00")
    too_late = lib.photo("D.jpg", "2019-06-14T14:00:00")       # after both: one side only
    undated = lib.photo("E.jpg", None)
    _suggest(ctx)
    s = _open(lib, between)
    assert len(s) == 1 and (s[0]["method"], s[0]["precision"], s[0]["reliability"]) == ("neighbour", "estimated", "high")
    assert s[0]["based_on_photo_id"] == before and s[0]["reason"].startswith("14 minutes after A.jpg")
    assert s[0]["city"] == "Nerja"
    assert not _open(lib, too_late) and not _open(lib, undated)
    # the suggestion waits for the operator: no approved position yet
    assert lib.approved(between) is None


def test_moving_photographer_or_hand_set_anchors_give_nothing(lib, ctx):
    a, b = lib.photo("A.jpg", "2019-06-14T10:00:00"), lib.photo("B.jpg", "2019-06-14T11:00:00")
    lib.camera_gps(a, 36.74, -3.87)
    lib.camera_gps(b, 36.80, -3.95)                          # kilometres apart: travelling
    mid = lib.photo("C.jpg", "2019-06-14T10:30:00")
    hand1, hand2 = lib.photo("H1.jpg", "2019-07-01T10:00:00"), lib.photo("H2.jpg", "2019-07-01T11:00:00")
    places.set_photo_place(ctx, [hand1, hand2], {"how": "drag", "latitude": NERJA[0], "longitude": NERJA[1]})
    between_hand = lib.photo("C2.jpg", "2019-07-01T10:30:00")
    _suggest(ctx)
    assert not _open(lib, mid) and not _open(lib, between_hand)


def test_track_gives_the_position_at_the_moment(lib, ctx):
    gpx = """<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>
    <trkpt lat="36.7400" lon="-3.8700"><time>2019-08-01T10:00:00Z</time></trkpt>
    <trkpt lat="36.7600" lon="-3.8900"><time>2019-08-01T10:20:00Z</time></trkpt></trkseg></trk></gpx>"""
    places.create_track(ctx, "Walk", gpx)
    pid = lib.photo("T.jpg", "2019-08-01T12:05:00", offset="+02:00")   # 10:05 UTC
    _suggest(ctx)
    s = _open(lib, pid)[0]
    assert s["method"] == "track" and s["latitude"] == pytest.approx(36.745) and s["longitude"] == pytest.approx(-3.875)
    assert "Walk" in s["reason"]


def test_place_words_and_metadata_fields_give_area_only(lib, ctx):
    kw = lib.photo("K.jpg")
    lib.clue(kw, "keyword", "Nerja")
    folder = lib.photo("F.jpg")
    lib.clue(folder, "folder_word", "Holiday Spain 2019")
    small = lib.photo("S.jpg")
    lib.clue(small, "keyword", "Pienza")                     # a small town nobody's photos are in: not a place word
    fields = lib.photo("M.jpg")
    lib.evidence(fields, "XMP-photoshop", "City", "Conway")
    lib.evidence(fields, "XMP-photoshop", "State", "New Hampshire")
    lib.evidence(fields, "XMP-photoshop", "Country", "United States")
    _suggest(ctx)
    k = _open(lib, kw)[0]
    assert (k["precision"], k["reliability"], k["latitude"], k["city"]) == ("area", "area_only", None, "Nerja")
    assert (_open(lib, folder)[0]["country"], _open(lib, folder)[0]["city"]) == ("Spain", None)
    assert not _open(lib, small)
    m = _open(lib, fields)[0]
    assert (m["city"], m["region"], m["country"]) == ("Conway", "New Hampshire", "United States")


def test_rejected_is_never_offered_again_and_accept_moves(lib, ctx):
    a, b = lib.photo("A.jpg", "2019-06-14T10:00:00"), lib.photo("B.jpg", "2019-06-14T11:00:00")
    lib.camera_gps(a, *NERJA)
    lib.camera_gps(b, *NERJA)
    one, two = lib.photo("C.jpg", "2019-06-14T10:20:00"), lib.photo("D.jpg", "2019-06-14T10:40:00")
    _suggest(ctx)
    s1, s2 = _open(lib, one)[0]["id"], _open(lib, two)[0]["id"]
    assert places.reject_location_suggestions(ctx, [s1])["changed"] == 1
    r = places.approve_location_suggestions(ctx, [{"suggestion_id": s2, "latitude": 36.75, "longitude": -3.88}])
    assert r == {"changed": 1, "failed": []}
    moved = lib.approved(two)
    assert (moved["precision"], moved["method"], moved["latitude"]) == ("operator", "neighbour", 36.75)
    assert lib.queued[-1] == ([two], ["place"])
    _suggest(ctx)
    assert not _open(lib, one)                              # rejected: not offered again
    groups = places.list_location_groups(ctx)["items"]
    assert groups == []
    assert [json.loads(c["new_value"])["status"] for c in lib.changes("place_suggestion") if c["new_value"]][-1] == "rejected"


def test_setting_by_hand_replaces_keeps_history_and_drops_suggestions(lib, ctx):
    pid = lib.photo("A.jpg")
    lib.camera_gps(pid, 43.3, 11.3)
    lib.db.write(lambda c: c.execute(
        "INSERT INTO PhotoGPS (photo_id, precision, status, method, reliability, country, created_timestamp) "
        "VALUES (?, 'area', 'suggested', 'place_name', 'area_only', 'Italy', 'now')", (pid,)))
    r = places.set_photo_place(ctx, [pid], {"how": "drag", "latitude": NERJA[0], "longitude": NERJA[1]})
    assert r == {"changed": 1, "failed": []}
    rows = [(x["status"], x["method"], x["reason"]) for x in lib.positions(pid)]
    assert rows == [("rejected", "camera", "replaced"), ("approved", "operator", None)]
    a = lib.approved(pid)
    assert a["gps_datetime"] is None and a["city"] == "Nerja"
    change = lib.changes("place")[-1]
    assert json.loads(change["old_value"])["method"] == "camera" and json.loads(change["new_value"])["method"] == "operator"
    assert lib.queued == [([pid], ["place"])]
    area = places.set_photo_place(ctx, [pid], {"how": "area", "country": "Spain", "city": "Nerja"})
    assert area["changed"] == 1 and lib.approved(pid)["latitude"] is None


def test_hand_set_errors(lib, ctx):
    pid = lib.photo("A.jpg")
    with pytest.raises(ServiceError) as e:
        places.set_photo_place(ctx, [pid], {"how": "saved_place", "saved_place_id": 99})
    assert e.value.code is ErrorCode.NOT_FOUND
    with pytest.raises(ServiceError) as e:
        places.set_photo_place(ctx, list(range(10_001)), {"how": "area", "country": "Spain"})
    assert e.value.code is ErrorCode.INVALID_INPUT
    lib.db.write(lambda c: c.execute("DELETE FROM PhotoFields WHERE photo_id = ?", (pid,)))   # no longer in the library
    r = places.set_photo_place(ctx, [pid], {"how": "area", "country": "Spain"})
    assert [f["code"] for f in r["failed"]] == ["NOT_FOUND"]


def test_saved_place_delete_keeps_positions(lib, ctx):
    pid = lib.photo("A.jpg")
    sp = places.create_saved_place(ctx, {"name": "Nerja house", "latitude": NERJA[0], "longitude": NERJA[1]})
    assert sp["radius_m"] == 100.0
    places.set_photo_place(ctx, [pid], {"how": "saved_place", "saved_place_id": sp["place_id"]})
    assert places.list_saved_places(ctx)["items"][0]["photo_count"] == 1
    places.update_saved_place(ctx, sp["place_id"], {"latitude": 1.0})
    places.delete_saved_place(ctx, sp["place_id"])
    a = lib.approved(pid)
    assert (a["method"], a["latitude"], a["saved_place_id"]) == ("saved_place", NERJA[0], None)


def test_phone_location_history(lib, ctx):
    history = json.dumps({"locations": [
        {"latitudeE7": 367465000, "longitudeE7": -38791000, "timestampMs": "1564653600000", "accuracy": 12},
        {"latitude": 36.75, "longitude": -3.88, "timestamp": "2019-08-01T10:05:00+02:00"}]})
    t = places.create_track(ctx, "Phone", history, kind="app")
    assert (t["kind"], t["points"], t["first"]) == ("app", 2, "2019-08-01T08:05:00Z")
    pts = places.list_track_points(ctx, "2019-08-01", "2019-08-02")["items"]
    assert pts[1]["accuracy_m"] == 12.0 and pts[0]["track_name"] == "Phone"
    with pytest.raises(ServiceError):
        places.create_track(ctx, "Bad", "{\"locations\": [{\"latitude\": 1}]}", kind="app")
