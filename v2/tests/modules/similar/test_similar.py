"""L4 rules: the perceptual hash, the whole-library and time-window searches, the Find similar
photos job (hashes first, grouping, extending open groups, never re-offering decided ones),
the stacks and the settings."""
from __future__ import annotations

import json

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.copies._hashing import fingerprint
from core.settings import service as settings
from core.similar import service as similar
from core.similar._hashing import bits, phash_file

T0 = "2019-06-14T10:00:00"


def _ids(page) -> list[int]:  # type: ignore[no-untyped-def]
    return [s["photo"]["photo_id"] for s in page["items"]]


def test_the_hash_matches_the_imports_hash_and_survives_resizing(lib):
    for name, seed, size in (("A.jpg", "beach", (1200, 900)), ("B.jpg", "beach", (600, 450)), ("C.jpg", "hill", (400, 300))):
        lib.photo(name, seed=seed, size=size)
    path = lib.root / "2019"
    ha, hb, hc = (phash_file(path / n) for n in ("A.jpg", "B.jpg", "C.jpg"))
    assert bits(ha, fingerprint(path / "A.jpg", False, True).perceptual_hash) <= 2   # the import's own hash
    assert bits(ha, hb) <= 4 < 16 <= bits(ha, hc)


def test_job_makes_missing_hashes_and_groups_a_burst(lib, ctx):
    burst = [lib.photo(f"B{i}.jpg", f"2019-06-14T10:00:0{i * 3}", seed="burst", size=(400 + i * 8, 300 + i * 6))
             for i in range(3)]
    later = lib.photo("Later.jpg", "2019-06-14T11:00:00", seed="burst", size=(420, 315))         # same picture, an hour later
    other = lib.photo("Other.jpg", "2019-06-14T10:00:01", seed="something else")
    video = lib.photo("Clip.jpg", "2019-06-14T10:00:02", media_kind="video")
    result = lib.run(ctx)
    assert result["hashes_made"] == 5 and result["groups_found"] == 1
    assert lib.phash(video) is None
    [g] = lib.groups()
    assert g["members"] == set(burst) and g["status"] == "open" and g["pick"] in burst
    assert later not in g["members"] and other not in g["members"]
    assert {r[0] for r in lib.db.query("SELECT photo_id FROM PhotoIssues WHERE issue = 'similar_stack'")} == set(burst)
    again = lib.run(ctx)                                     # safe to run again: nothing new
    assert again["hashes_made"] == 0 and again["groups_found"] == 0 and len(lib.groups()) == 1


def test_searches_time_window_and_whole_library(lib, ctx):
    a = lib.photo("A.jpg", T0, seed="tower", hashed=True)
    b = lib.photo("B.jpg", "2019-06-14T10:00:05", seed="tower", size=(380, 285), hashed=True)
    scan = lib.photo("Scan.jpg", "1987", seed="tower", size=(500, 375), hashed=True)
    lib.photo("Far.jpg", "2019-06-14T10:00:06", seed="cat", hashed=True)
    queued = lib.db.write(lambda c: c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) "
                                              "VALUES ('x', 'now')").lastrowid)
    assert _ids(similar.find_similar(ctx, a)) == [b]
    found = similar.find_similar(ctx, a, "whole_library")
    assert set(_ids(found)) == {b, scan} and a not in _ids(found)
    assert [s["closeness_bits"] for s in found["items"]] == sorted(s["closeness_bits"] for s in found["items"])
    assert found["items"][0]["photo"]["file_name"] in ("B.jpg", "Scan.jpg")
    first = similar.find_similar(ctx, a, "whole_library", page_size=1)
    second = similar.find_similar(ctx, a, "whole_library", cursor=first["next_cursor"], page_size=1)
    assert first["total"] == 2 and _ids(first) + _ids(second) == _ids(found) and not second["next_cursor"]
    assert similar.find_similar(ctx, queued)["items"] == []       # no hash yet: an empty page
    lib.to_vault(scan)
    assert _ids(similar.find_similar(ctx, a, "whole_library")) == [b]
    with pytest.raises(ServiceError) as e:
        similar.find_similar(ctx, a, cursor="not a cursor")
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_time_window_setting_and_stack_members(lib, ctx):
    a = lib.photo("A.jpg", T0, seed="dog", hashed=True)
    b = lib.photo("B.jpg", "2019-06-14T10:00:30", seed="dog", size=(380, 285), hashed=True)
    similar.update_similar_settings(ctx, {"time_window_seconds": 10})      # new libraries start at 2 minutes (CC-100)
    assert _ids(similar.find_similar(ctx, a)) == []
    similar.update_similar_settings(ctx, {"time_window_seconds": 60})
    assert _ids(similar.find_similar(ctx, a)) == [b]
    lib.run(ctx)
    similar.update_similar_settings(ctx, {"time_window_seconds": 2})
    assert _ids(similar.find_similar(ctx, a)) == [b]          # stacked together: still found


def test_two_and_ten_minute_windows_and_groups_remember_their_settings(lib, ctx):   # CC-093
    a = lib.photo("A.jpg", T0, seed="cat", hashed=True)
    b = lib.photo("B.jpg", "2019-06-14T10:01:30", seed="cat", size=(380, 285), hashed=True)
    similar.update_similar_settings(ctx, {"time_window_seconds": 10})
    assert _ids(similar.find_similar(ctx, a)) == []
    assert similar.update_similar_settings(ctx, {"time_window_seconds": 120})["time_window_seconds"] == 120
    assert _ids(similar.find_similar(ctx, a)) == [b]
    assert similar.update_similar_settings(ctx, {"time_window_seconds": 600})["time_window_seconds"] == 600
    lib.run(ctx)
    [made] = [r[0] for r in lib.db.query("SELECT made_with FROM SimilarGroups")]
    assert json.loads(made)["time_window_seconds"] == 600


def test_open_groups_grow_and_decided_ones_are_not_offered_again(lib, ctx):
    a = lib.photo("A.jpg", T0, seed="boat")
    b = lib.photo("B.jpg", "2019-06-14T10:00:04", seed="boat", size=(390, 292))
    lib.run(ctx)
    [g] = lib.groups()
    c = lib.photo("C.jpg", "2019-06-14T10:00:08", seed="boat", size=(410, 307))
    assert lib.run(ctx, scope="photos", photo_ids=[c])["groups_found"] == 1
    [g] = lib.groups()
    assert g["members"] == {a, b, c}
    lib.set_status(g["id"], "kept_all")
    assert lib.run(ctx)["groups_found"] == 0 and len(lib.groups()) == 1
    assert lib.db.query("SELECT * FROM PhotoIssues WHERE issue = 'similar_stack'") == []
    d = lib.photo("D.jpg", "2019-06-14T10:00:12", seed="boat", size=(420, 315))
    lib.run(ctx)
    new = lib.groups()[-1]
    assert new["status"] == "open" and d in new["members"] and new["id"] != g["id"]


def test_scopes_reach_archive_neighbours_but_need_one_of_their_own(lib, ctx):
    a = lib.photo("A.jpg", T0, seed="kite")
    b = lib.photo("B.jpg", "2019-06-14T10:00:05", seed="kite", size=(390, 292))
    lib.photo("C.jpg", "2020-01-01T09:00:00", seed="lamp")
    lib.photo("D.jpg", "2020-01-01T09:00:03", seed="lamp", size=(390, 292))
    assert lib.run(ctx, scope="photos", photo_ids=[b])["groups_found"] == 1
    assert [g["members"] for g in lib.groups()] == [{a, b}]
    assert lib.run(ctx, scope="date_range", date_from="2019-01-01", date_to="2019-12-31")["groups_found"] == 0
    assert lib.run(ctx, scope="date_range", date_from="2020-01-01", date_to="2020-01-01")["groups_found"] == 1


def test_the_pick_is_the_sharpest_and_closeness_is_to_the_pick(lib, ctx):
    soft = lib.photo("Soft.jpg", T0, seed="flower", blur=2)
    sharp = lib.photo("Sharp.jpg", "2019-06-14T10:00:01", seed="flower")
    lib.run(ctx)
    [g] = similar.list_similar_groups(ctx)["items"]
    detail = similar.get_similar_group(ctx, g["group_id"])
    assert detail["pick_photo_id"] == sharp and detail["count"] == 2 and detail["first_taken"] == T0
    assert {m["photo"]["photo_id"]: m["closeness_bits"] for m in detail["members"]}[sharp] == 0
    assert detail["members"][1]["closeness_bits"] == bits(lib.phash(sharp), lib.phash(soft))
    assert all(m["decision"] is None for m in detail["members"])


def test_group_lists_filter_and_page(lib, ctx):
    pairs = [(lib.photo(f"{s}1.jpg", f"2019-06-1{i}T10:00:00", seed=s),
              lib.photo(f"{s}2.jpg", f"2019-06-1{i}T10:00:01", seed=s, size=(390, 292)))
             for i, s in enumerate(("x", "y", "z"))]
    lib.run(ctx)
    groups = similar.list_similar_groups(ctx)["items"]
    assert [g["first_taken"][:10] for g in groups] == ["2019-06-10", "2019-06-11", "2019-06-12"]
    lib.set_status(groups[1]["group_id"], "settled")
    assert [g["group_id"] for g in similar.list_similar_groups(ctx, status="settled")["items"]] == [groups[1]["group_id"]]
    assert [g["group_id"] for g in similar.list_similar_groups(ctx, photo_id=pairs[2][0])["items"]] == [groups[2]["group_id"]]
    first = similar.list_similar_groups(ctx, page_size=2)
    rest = similar.list_similar_groups(ctx, cursor=first["next_cursor"], page_size=2)
    assert [g["group_id"] for g in first["items"] + rest["items"]] == [g["group_id"] for g in groups]
    dup = lib.db.write(lambda c: c.execute("INSERT INTO SimilarGroups (kind, status, created_timestamp) "
                                           "VALUES ('duplicate', 'open', 'now')").lastrowid)
    with pytest.raises(ServiceError) as e:
        similar.get_similar_group(ctx, dup)
    assert e.value.code is ErrorCode.NOT_FOUND
    with pytest.raises(ServiceError) as e:
        similar.list_similar_groups(ctx, status="closed")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_settings_are_audited_and_unchanged_values_are_not(lib, ctx):
    similar.update_similar_settings(ctx, {"threshold_bits": 6, "on_import": True})
    rows = lib.db.query("SELECT field, old_value, new_value FROM ChangeLog WHERE target_type = 'setting'")
    assert [tuple(r) for r in rows] == [("threshold_bits", "10", "6")]
    assert similar.get_similar_settings(ctx) == {"on_import": True, "time_window_seconds": 120, "threshold_bits": 6}
    with pytest.raises(ServiceError):
        similar.update_similar_settings(ctx, "threshold_bits")  # type: ignore[arg-type]


def test_start_checks_photo_ids(lib, ctx):
    for bad in ([], ["7"], [True], list(range(10_001))):
        with pytest.raises(ServiceError) as e:
            similar.start_find_similar(ctx, "photos", photo_ids=bad)
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_every_function_needs_the_feature(lib, ctx):
    a = lib.photo("A.jpg", hashed=True)
    settings.set_feature(ctx, "similar_photos", False)
    for call in (lambda: similar.find_similar(ctx, a), lambda: similar.start_find_similar(ctx),
                 lambda: similar.list_similar_groups(ctx), lambda: similar.get_similar_group(ctx, 1),
                 lambda: similar.get_similar_settings(ctx),
                 lambda: similar.update_similar_settings(ctx, {"threshold_bits": 4})):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_AVAILABLE
