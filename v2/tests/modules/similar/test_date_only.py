"""CC-100: photos with a date but no time of day stack with near copies of the same day; the 2-minute
standard; the facts and the "why not stacked" words of Look-alikes; Stack these."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.similar import service as similar

DAY = "2017-05-05"


def _ids(page) -> list[int]:  # type: ignore[no-untyped-def]
    return [s["photo"]["photo_id"] for s in page["items"]]


def test_seven_near_identical_date_only_photos_stack(lib, ctx):
    seven = [lib.photo(f"P{i}.jpg", DAY, seed="garden", size=(400 + i * 4, 300 + i * 3)) for i in range(7)]
    timed = lib.photo("T.jpg", f"{DAY}T15:20:00", seed="garden", size=(440, 330))   # same day, with a time
    result = lib.run(ctx)
    assert result["groups_found"] == 1
    [g] = lib.groups()
    assert g["members"] == {*seven, timed}


def test_different_date_only_photos_on_one_day_do_not_stack(lib, ctx):
    for seed in ("garden", "kitchen", "car"):
        lib.photo(f"{seed}.jpg", DAY, seed=seed)
    assert lib.run(ctx)["groups_found"] == 0 and lib.groups() == []


def test_a_date_only_photo_never_stacks_with_another_day(lib, ctx):
    lib.photo("A.jpg", DAY, seed="garden")
    lib.photo("B.jpg", "2017-05-06", seed="garden", size=(404, 303))
    lib.photo("C.jpg", "2017-05-04T09:00:00", seed="garden", size=(408, 306))
    assert lib.run(ctx)["groups_found"] == 0


def test_date_only_needs_a_near_copy_not_just_the_setting(lib, ctx):
    """With How alike loose (20), a date-only photo still stacks only within 6 bits."""
    from core.similar._find import clusters
    from core.similar._common import Shot
    from datetime import timedelta
    a = Shot(1, 0, None, None, None, DAY)
    b = Shot(2, 0xFF00, None, None, None, DAY)            # 8 bits away from both
    c = Shot(3, 0b11, None, None, None, DAY)              # 2 bits away
    found = clusters([a, b, c], {1, 2, 3}, timedelta(seconds=120), 20, set())
    assert [sorted(s.photo_id for s in g) for g in found] == [[1, 3]]
    assert clusters([a, b], {1, 2}, timedelta(seconds=120), 4, set()) == []


def test_new_libraries_start_at_two_minutes(lib, ctx):
    assert similar.get_similar_settings(ctx)["time_window_seconds"] == 120


def test_look_alikes_give_facts_and_why_not_stacked(lib, ctx):
    a = lib.photo("A.jpg", "2019-06-14T10:00:00", seed="tower", hashed=True)
    far = lib.photo("Far.jpg", "2019-06-14T10:03:00", seed="tower", size=(404, 303), hashed=True)
    loose = lib.photo("Loose.jpg", "2019-06-14", seed="tower", size=(408, 306), hashed=True)
    lib.db.write(lambda c: c.execute("UPDATE PhotoFields SET camera_make = 'Canon', camera_model = 'Canon EOS 5D' "
                                     "WHERE photo_id = ?", (a,)))
    similar.update_similar_settings(ctx, {"time_window_seconds": 10})
    found = {s["photo"]["photo_id"]: s for s in similar.find_similar(ctx, a, "whole_library")["items"]}
    assert found[far]["why_not_stacked"] == "Taken 3 minutes apart, over your 10-second setting."
    assert found[loose]["why_not_stacked"].startswith("No time of day")
    assert found[loose]["facts"] == {"has_time": False, "camera": None, "place": None}
    assert loose in _ids(similar.find_similar(ctx, a))                 # same day, a near copy: in the time window
    [me] = [m for m in similar.find_similar(ctx, far, "whole_library")["items"] if m["photo"]["photo_id"] == a]
    assert me["facts"] == {"has_time": True, "camera": "Canon EOS 5D", "place": None}


def test_stack_these_makes_a_stack_and_records_the_correction(lib, ctx):
    a = lib.photo("A.jpg", "2019-06-14T10:00:00", seed="tower", hashed=True)
    b = lib.photo("B.jpg", "2019-06-14T11:00:00", seed="tower", size=(404, 303), hashed=True)
    c = lib.photo("C.jpg", "2019-06-14T12:00:00", seed="other", hashed=True)
    g = similar.create_similar_stack(ctx, [a, b])
    assert g["status"] == "open" and g["count"] == 2
    [s] = [x for x in similar.find_similar(ctx, a, "whole_library")["items"] if x["photo"]["photo_id"] == b]
    assert s["why_not_stacked"] is None
    assert similar.create_similar_stack(ctx, [a, c])["group_id"] == g["group_id"]        # joins the stack
    rows = lib.db.query("SELECT action, photo_id FROM SimilarCorrections ORDER BY id")
    assert [r[0] for r in rows] == ["add"] * 3 and {r[1] for r in rows} == {a, b, c}
    d = lib.photo("D.jpg", "2019-06-14T13:00:00", seed="d", hashed=True)
    e = lib.photo("E.jpg", "2019-06-14T13:00:01", seed="d", size=(404, 303), hashed=True)
    similar.create_similar_stack(ctx, [d, e])
    with pytest.raises(ServiceError) as err:
        similar.create_similar_stack(ctx, [a, d])
    assert err.value.code is ErrorCode.CONFLICT
    with pytest.raises(ServiceError) as err:
        similar.create_similar_stack(ctx, [a])
    assert err.value.code is ErrorCode.INVALID_INPUT
    found = {x["photo"]["photo_id"]: x for x in similar.find_similar(ctx, d, "whole_library")["items"]}
    assert all(x["why_not_stacked"] in (None, "It is already in another stack.") for x in found.values())
