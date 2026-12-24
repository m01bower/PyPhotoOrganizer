"""CC-093: a place word naming several places ("Salem") is settled by the photo's surroundings, never by
the biggest town of that name; a wrong open suggestion is withdrawn on the next run. Made-up places."""
from __future__ import annotations

from core.places import _files
from core.places import service as places
from core.shared import runtime

# made-up towns: a big "Salem" far away (Italy) and two small US ones
FAKE = [("900001", "Salem", 45.10, 11.90, "IT", "20", 800_000),
        ("900002", "Salem", 42.52, -70.90, "US", "MA", 44_000),
        ("900003", "Salem", 44.94, -123.03, "US", "OR", 170_000),
        ("900004", "Boston", 42.36, -71.06, "US", "MA", 650_000)]


def _add_towns(rows=FAKE):
    path = _files.geonames_folder() / "cities1000.txt"
    with path.open("a", encoding="utf-8") as f:
        for gid, name, lat, lon, cc, a1, pop in rows:
            f.write("\t".join([gid, name, name, "", str(lat), str(lon), "P", "PPL", cc, "", a1, "", "", "",
                               str(pop), "", "", "UTC", "2026-01-01"]) + "\n")


def _suggest(ctx):
    runtime.jobs().wait(places.start_location_suggestions(ctx, None))


def _open(lib, pid):
    return [r for r in lib.positions(pid) if r["status"] == "suggested"]


def test_same_day_gps_picks_the_nearby_salem_not_the_biggest(lib, ctx):
    _add_towns()
    gps = lib.photo("A.jpg", "2019-06-14T09:00:00")
    lib.camera_gps(gps, 42.36, -71.06)                      # Boston, the same morning
    pid = lib.photo("K.jpg", "2019-06-14T15:00:00")
    lib.clue(pid, "keyword", "Salem")
    _suggest(ctx)
    s = _open(lib, pid)
    assert len(s) == 1 and (s[0]["city"], s[0]["region"], s[0]["country"]) == ("Salem", "Massachusetts", "United States")
    assert "nearest the photos taken the same days" in s[0]["reason"]


def test_no_gps_those_days_uses_the_library_and_else_gives_nothing(lib, ctx):
    _add_towns()
    home = lib.photo("H.jpg", "2015-01-01T10:00:00")
    lib.camera_gps(home, 42.40, -71.10)                     # the library lives near Boston
    pid = lib.photo("K.jpg", "2019-06-14T15:00:00")          # no GPS within days of it
    lib.clue(pid, "keyword", "Salem")
    _suggest(ctx)
    s = _open(lib, pid)
    assert len(s) == 1 and s[0]["region"] == "Massachusetts"
    assert "near your other photos" in s[0]["reason"]


def test_still_ambiguous_gives_no_far_off_guess(lib, ctx):
    _add_towns()
    home = lib.photo("H.jpg", "2015-01-01T10:00:00")
    lib.camera_gps(home, 39.10, -94.58)                     # middle of the US: near neither Salem
    pid = lib.photo("K.jpg", "2019-06-14T15:00:00")
    lib.clue(pid, "keyword", "Salem")
    _suggest(ctx)
    assert _open(lib, pid) == []                            # two US Salems: no guess, and never the Italian one


def test_same_day_gps_far_from_every_salem_gives_nothing(lib, ctx):
    _add_towns()
    gps = lib.photo("A.jpg", "2019-06-14T09:00:00")
    lib.camera_gps(gps, 36.75, -3.87)                       # Spain that day
    pid = lib.photo("K.jpg", "2019-06-14T15:00:00")
    lib.clue(pid, "keyword", "Salem")
    _suggest(ctx)
    assert _open(lib, pid) == []


def test_wrong_open_suggestion_is_withdrawn_and_approved_untouched(lib, ctx):
    _add_towns()
    gps = lib.photo("A.jpg", "2019-06-14T09:00:00")
    lib.camera_gps(gps, 42.36, -71.06)
    wrong = lib.photo("K.jpg", "2019-06-14T15:00:00")
    lib.clue(wrong, "keyword", "Salem")
    kept = lib.photo("Q.jpg", "2019-06-14T16:00:00")
    lib.clue(kept, "keyword", "Salem")

    def old(c):   # what the old rule left behind: the biggest Salem, open; and one the owner approved
        for pid, status in ((wrong, "suggested"), (kept, "approved")):
            c.execute("INSERT INTO PhotoGPS (photo_id, precision, method, reliability, reason, country, region, city, "
                      "status, created_timestamp) VALUES (?, 'area', 'place_name', 'area_only', 'Keyword ''Salem''', "
                      "'Italy', 'Veneto', 'Salem', ?, 'then')", (pid, status))
    lib.db.write(old)
    _suggest(ctx)
    s = _open(lib, wrong)
    assert len(s) == 1 and s[0]["country"] == "United States"
    assert not [r for r in lib.positions(wrong) if r["country"] == "Italy"]
    a = lib.approved(kept)
    assert (a["country"], a["city"]) == ("Italy", "Salem")   # the owner's approval is never touched
    assert any(c["new_value"] is None and "Italy" in c["old_value"] for c in lib.changes("place_suggestion"))
