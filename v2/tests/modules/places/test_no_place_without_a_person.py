"""CC-096: a place becomes real only when a person approves it, or when it is the photo's own camera GPS.

Everything the app works out is a suggestion; a person may put suggestions away ("I don't need places for these",
undone the same way); an upgrade turns places the app approved by itself back into suggestions, values kept, with
no file written; a weakly paired sidecar's GPS is never approved by itself."""
from __future__ import annotations

from core.db.connection import utc_now
from core.places import _positions
from core.places import service as places
from core.shared import runtime

NERJA = (36.7465, -3.8791)


def _suggest(ctx, ids=None):
    job = places.start_location_suggestions(ctx, ids)
    runtime.jobs().wait(job)
    return runtime.jobs().get_job(ctx, job)


def _derived_approved(lib, pid, method="neighbour", lat=36.75, lon=-3.88, reason="35 minutes after A.jpg"):
    """A position the app worked out and approved by itself (as an older version could have)."""
    return lib.db.write(lambda c: c.execute(
        "INSERT INTO PhotoGPS (photo_id, latitude, longitude, precision, status, method, reliability, reason, "
        "created_timestamp) VALUES (?, ?, ?, 'estimated', 'approved', ?, 'high', ?, ?)",
        (pid, lat, lon, method, reason, utc_now())).lastrowid)


def test_the_job_never_approves_a_worked_out_place(lib, ctx):
    before, after = lib.photo("A.jpg", "2019-06-14T10:00:00"), lib.photo("B.jpg", "2019-06-14T11:30:00")
    lib.camera_gps(before, *NERJA)
    lib.camera_gps(after, 36.7468, -3.8793)
    between = lib.photo("C.jpg", "2019-06-14T10:14:00")
    lib.clue(between, "keyword", "Nerja")
    _suggest(ctx)
    assert lib.approved(between) is None
    assert {r["status"] for r in lib.positions(between)} == {"suggested"}
    assert all(between not in ids for ids, _ in lib.queued)          # nothing queued for its file


def test_a_weakly_paired_sidecars_gps_is_not_approved(lib, ctx):
    pid = lib.photo("IMG_9.jpg")

    def add(c):
        c.execute("INSERT OR IGNORE INTO ImportSession (session_id, start_timestamp) VALUES ('s1', ?)", (utc_now(),))
        sid = c.execute("INSERT INTO Sidecars (session_id, photo_id, source_path, kind, link_strength, content, "
                        "sha256, size, read_timestamp) VALUES ('s1', ?, 'other.xmp', 'xmp', 'weak', x'00', 'h', 1, ?)",
                        (pid, utc_now())).lastrowid
        for tag, v in (("GPSLatitude", "36.75"), ("GPSLongitude", "-3.87")):
            c.execute("INSERT INTO MetadataEvidence (session_id, photo_id, source_path, origin, sidecar_id, tag_group, "
                      "tag_name, value, read_timestamp) VALUES ('s1', ?, 'other.xmp', 'sidecar', ?, 'XMP-exif', ?, ?, ?)",
                      (pid, sid, tag, v, utc_now()))
        c.execute("UPDATE Sidecars SET link_strength = 'weak' WHERE id = ?", (sid,))
        return sid
    sid = lib.db.write(add)
    _suggest(ctx)
    assert lib.approved(pid) is None
    lib.db.write(lambda c: c.execute("UPDATE Sidecars SET link_strength = 'locked' WHERE id = ?", (sid,)))
    _suggest(ctx)
    assert lib.approved(pid)["method"] == "camera"                    # firmly its own: the photo's own GPS


def test_i_dont_need_places_puts_suggestions_away_and_undo_brings_them_back(lib, ctx):
    before, after = lib.photo("A.jpg", "2019-06-14T10:00:00"), lib.photo("B.jpg", "2019-06-14T11:30:00")
    lib.camera_gps(before, *NERJA)
    lib.camera_gps(after, 36.7468, -3.8793)
    pid = lib.photo("C.jpg", "2019-06-14T10:14:00")
    _suggest(ctx)
    first = [r for r in lib.positions(pid) if r["status"] == "suggested"]
    assert first
    assert places.set_places_not_needed(ctx, [pid])["changed"] == 1
    assert not [r for r in lib.positions(pid) if r["status"] == "suggested"]
    assert lib.approved(pid) is None
    assert not places.list_location_groups(ctx)["items"]
    _suggest(ctx)                                                       # the job offers it nothing new
    assert not [r for r in lib.positions(pid) if r["status"] == "suggested"]
    assert places.set_places_not_needed(ctx, [pid], not_needed=False)["changed"] == 1
    back = [r for r in lib.positions(pid) if r["status"] == "suggested"]
    assert [(r["id"], r["latitude"], r["reason"]) for r in back] == [(r["id"], r["latitude"], r["reason"]) for r in first]
    assert lib.approved(pid) is None and not lib.queued


def test_upgrade_turns_places_nobody_approved_back_into_suggestions(lib, ctx):
    auto = lib.photo("AUTO.jpg")
    _derived_approved(lib, auto, "neighbour")
    word = lib.photo("WORD.jpg")
    lib.db.write(lambda c: c.execute(
        "INSERT INTO PhotoGPS (photo_id, precision, status, method, reliability, reason, country, region, city, "
        "created_timestamp) VALUES (?, 'area', 'approved', 'place_name', 'area_only', 'Keyword ''Salem''', "
        "'United States', 'Oregon', 'Salem', ?)", (word, utc_now())))
    lib.db.write(lambda c: c.execute("INSERT INTO PendingFileWrites (photo_id, field, queued_timestamp) "
                                     "VALUES (?, 'gps', ?)", (auto, utc_now())))
    camera = lib.photo("CAM.jpg")
    lib.camera_gps(camera, *NERJA)
    accepted = lib.photo("OK.jpg")                     # a suggestion a person accepted
    sid = lib.db.write(lambda c: c.execute(
        "INSERT INTO PhotoGPS (photo_id, latitude, longitude, precision, status, method, reliability, reason, "
        "created_timestamp) VALUES (?, 36.7, -3.8, 'estimated', 'suggested', 'track', 'high', 'track', ?)",
        (accepted, utc_now())).lastrowid)
    places.approve_location_suggestions(ctx, [{"suggestion_id": sid}])
    by_hand = lib.photo("HAND.jpg")
    places.set_photo_place(ctx, [by_hand], {"how": "drag", "latitude": 1.0, "longitude": 2.0})

    back = _positions.turn_back_unapproved()
    assert sorted(back) == sorted([auto, word])
    for pid in (auto, word):
        assert lib.approved(pid) is None
        (s,) = [r for r in lib.positions(pid) if r["status"] == "suggested"]
        assert s["reason"].startswith(_positions.TURNED_BACK)
    s = [r for r in lib.positions(auto) if r["status"] == "suggested"][0]
    assert (s["latitude"], s["longitude"], s["method"]) == (36.75, -3.88, "neighbour")     # values kept
    w = [r for r in lib.positions(word) if r["status"] == "suggested"][0]
    assert (w["city"], w["region"]) == ("Salem", "Oregon")
    assert lib.db.query_one("SELECT COUNT(*) FROM PendingFileWrites WHERE photo_id = ?", (auto,))[0] == 0
    logged = {(int(r["target_id"]), r["source"]) for r in lib.changes("place_suggestion")}
    assert {(auto, "job"), (word, "job")} <= logged
    for pid, method in ((camera, "camera"), (accepted, "track"), (by_hand, "operator")):
        assert lib.approved(pid)["method"] == method                   # never touched
    assert _positions.turn_back_unapproved() == []                    # once
