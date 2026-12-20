"""Contract tests for C12 Edits. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.edits import service as edits
from core.jobs import service as jobs
from core.shared import runtime

# Photos 1-18 are the Tuscany trip (JPEG), 33-42 old scans, 48 is a video.
BRIGHT = {"kind": "brightness", "params": {"amount": 20}}


def test_add_edit_lists_it_and_counts_photos(impl, ctx):
    r = edits.add_edit(ctx, [1, 2], {"kind": "quick_fix", "params": {}})
    assert r == {"changed": 2, "failed": []}
    lst = edits.get_edits(ctx, 1)
    assert lst["photo_id"] == 1 and lst["quarter_turns"] == 0
    assert [e["kind"] for e in lst["edits"]] == ["quick_fix"]
    assert lst["edits"][0]["position"] == 1 and lst["edits"][0]["name"]
    assert lst["can_undo"] and not lst["can_redo"]


def test_quick_fix_and_auto_enhance_are_on_a_photo_once(impl, ctx):
    edits.add_edit(ctx, [3], {"kind": "quick_fix", "params": {}})
    # pressed again on a selection: only the photo without it changes, and nothing is stacked
    assert edits.add_edit(ctx, [3, 4], {"kind": "quick_fix", "params": {}}) == {"changed": 1, "failed": []}
    assert edits.add_edit(ctx, [3, 4], {"kind": "quick_fix", "params": {}}) == {"changed": 0, "failed": []}
    edits.add_edit(ctx, [3], {"kind": "auto_enhance", "params": {}})
    edits.add_edit(ctx, [3], {"kind": "auto_enhance", "params": {}})
    assert [e["kind"] for e in edits.get_edits(ctx, 3)["edits"]] == ["quick_fix", "auto_enhance"]
    assert [e["kind"] for e in edits.get_edits(ctx, 4)["edits"]] == ["quick_fix"]
    # a slider kind is not limited by this: each add is its own instruction
    edits.add_edit(ctx, [3], BRIGHT)  # type: ignore[arg-type]
    edits.add_edit(ctx, [3], BRIGHT)  # type: ignore[arg-type]
    assert [e["kind"] for e in edits.get_edits(ctx, 3)["edits"]].count("brightness") == 2


def test_batch_reports_unknown_photos_and_videos(impl, ctx):
    r = edits.add_edit(ctx, [1, 48, 999_999], BRIGHT)  # type: ignore[arg-type]
    assert r["changed"] == 1
    assert sorted((f["id"], f["code"]) for f in r["failed"]) == [(48, "INVALID_INPUT"), (999_999, "NOT_FOUND")]


@pytest.mark.parametrize("edit", [
    {"kind": "sharpen", "params": {}},
    {"kind": "underwater", "params": {}},
    {"kind": "brightness", "params": {"amount": 150}},
    {"kind": "straighten", "params": {"angle": 60}},
    {"kind": "crop", "params": {"shape": "5:4", "left": 0, "top": 0, "right": 1, "bottom": 1}},
    {"kind": "crop", "params": {"shape": "square", "left": 0.6, "top": 0, "right": 0.4, "bottom": 1}},
    {"kind": "red_eye", "params": {"eyes": [{"x": 2, "y": 0.5, "radius": 0.01}]}},
    {"kind": "crop", "params": {"shape": "free", "corners": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9]]}},
    {"kind": "crop", "params": {"shape": "free", "corners": [[0.1, 0.1], [0.1, 0.9], [0.9, 0.9], [0.9, 0.1]]}},
    {"kind": "crop", "params": {"shape": "free", "corners": [[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.9]]}},
    {"kind": "crop", "params": {"shape": "free", "corners": [[-0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]}},
])
def test_bad_instructions_are_refused(impl, ctx, edit):
    with pytest.raises(ServiceError) as e:
        edits.add_edit(ctx, [1], edit)
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_empty_selection_is_invalid(impl, ctx):
    with pytest.raises(ServiceError) as e:
        edits.add_edit(ctx, [], BRIGHT)  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_update_and_remove_one_instruction(impl, ctx):
    edits.add_edit(ctx, [1], BRIGHT)  # type: ignore[arg-type]
    edits.add_edit(ctx, [1], {"kind": "contrast", "params": {"amount": 10}})
    first = edits.get_edits(ctx, 1)["edits"][0]
    out = edits.update_edit(ctx, 1, first["edit_id"], {"amount": -30})
    assert out["edits"][0]["params"] == {"amount": -30}
    out = edits.remove_edit(ctx, 1, first["edit_id"])
    assert [e["kind"] for e in out["edits"]] == ["contrast"] and out["edits"][0]["position"] == 1
    with pytest.raises(ServiceError) as e:
        edits.remove_edit(ctx, 1, first["edit_id"])
    assert e.value.code is ErrorCode.NOT_FOUND
    with pytest.raises(ServiceError) as e:
        edits.update_edit(ctx, 1, out["edits"][0]["edit_id"], {"amount": 999})
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_one_undo_per_multi_photo_change_and_redo(impl, ctx):
    edits.add_edit(ctx, [1, 2, 3], BRIGHT)  # type: ignore[arg-type]
    assert edits.undo_edit(ctx, 2)["changed"] == 3
    assert all(edits.get_edits(ctx, i)["edits"] == [] for i in (1, 2, 3))
    assert edits.get_edits(ctx, 1)["can_redo"]
    assert edits.restore_edit(ctx, 1)["changed"] == 3
    assert all(len(edits.get_edits(ctx, i)["edits"]) == 1 for i in (1, 2, 3))


def test_undo_steps_count_what_undo_can_take_back(impl, ctx):
    """CC-090: a screen that remembers the count knows whether the newest change is still its own."""
    start = edits.get_edits(ctx, 1)["undo_steps"]
    edits.add_edit(ctx, [1], BRIGHT)  # type: ignore[arg-type]
    edits.update_orientation(ctx, [1, 2], 1)
    assert edits.get_edits(ctx, 1)["undo_steps"] == start + 2
    edits.undo_edit(ctx, 1)
    assert edits.get_edits(ctx, 1)["undo_steps"] == start + 1
    edits.restore_edit(ctx, 1)
    assert edits.get_edits(ctx, 1)["undo_steps"] == start + 2


def test_new_change_drops_redo_and_nothing_to_undo_is_conflict(impl, ctx):
    with pytest.raises(ServiceError) as e:
        edits.undo_edit(ctx, 5)
    assert e.value.code is ErrorCode.CONFLICT
    edits.add_edit(ctx, [5], BRIGHT)  # type: ignore[arg-type]
    edits.undo_edit(ctx, 5)
    edits.add_edit(ctx, [5], {"kind": "quick_fix", "params": {}})
    with pytest.raises(ServiceError) as e:
        edits.restore_edit(ctx, 5)
    assert e.value.code is ErrorCode.CONFLICT


def test_back_to_the_original_is_one_undo_step(impl, ctx):
    edits.add_edit(ctx, [1], BRIGHT)  # type: ignore[arg-type]
    edits.update_orientation(ctx, [1], 1)
    r = edits.delete_edits(ctx, [1, 4])
    assert r == {"changed": 1, "failed": []}          # photo 4 had nothing to remove
    lst = edits.get_edits(ctx, 1)
    assert lst["edits"] == [] and lst["quarter_turns"] == 0
    edits.undo_edit(ctx, 1)
    lst = edits.get_edits(ctx, 1)
    assert len(lst["edits"]) == 1 and lst["quarter_turns"] == 1


def test_turns_are_a_flag_and_relative(impl, ctx):
    edits.update_orientation(ctx, [1], 1)
    edits.update_orientation(ctx, [1], 2)
    lst = edits.get_edits(ctx, 1)
    assert lst["quarter_turns"] == 3 and lst["edits"] == []
    for bad in (0, 4, -1, True):
        with pytest.raises(ServiceError) as e:
            edits.update_orientation(ctx, [1], bad)
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_preview_returns_browser_image_and_saves_nothing(impl, ctx):
    img = edits.preview_edit(ctx, 1, [BRIGHT])  # type: ignore[list-item]
    assert img["media_type"] in ("image/webp", "image/jpeg")
    assert isinstance(img["data"], bytes) and len(img["data"]) > 100
    assert img["width"] > 0 and img["height"] > 0
    assert edits.get_edits(ctx, 1)["edits"] == []
    with pytest.raises(ServiceError) as e:
        edits.preview_edit(ctx, 999_999, [])
    assert e.value.code is ErrorCode.NOT_FOUND


def test_red_eyes_and_straighten_suggestions(impl, ctx):
    eyes = edits.find_red_eyes(ctx, 33)
    assert "next_cursor" in eyes
    for eye in eyes["items"]:
        assert 0 <= eye["x"] <= 1 and 0 <= eye["y"] <= 1
    angle = edits.get_straighten_angle(ctx, 33)
    assert -45 <= angle["angle"] <= 45 and isinstance(angle["confident"], bool)
    with pytest.raises(ServiceError) as e:
        edits.find_red_eyes(ctx, 999_999)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_apply_rotations_preview_and_job(impl, ctx):
    edits.update_orientation(ctx, [1, 2], 1)
    edits.add_edit(ctx, [3], {"kind": "straighten", "params": {"angle": 2.5}})
    p = edits.preview_apply_rotations(ctx, ["quarter_turns", "straighten"], [1, 2, 3, 4])
    assert p["files"] == 3 and p["quarter_turns"] == 2 and p["straightens"] == 1
    assert {s["photo_id"] for s in p["sample"]} == {1, 2, 3}
    job_id = edits.start_apply_rotations(ctx, ["quarter_turns"], [1, 2])
    assert runtime.jobs().wait(job_id) == "succeeded"
    assert jobs.get_job(ctx, job_id)["type"] == "apply_rotations"
    with pytest.raises(ServiceError) as e:
        edits.start_apply_rotations(ctx, [])
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_run_set_underwater_adds_changes_and_removes(impl, ctx):
    fix = {"water": "blue_ocean", "strength": 0.6}
    r = edits.run_set_underwater(ctx, [5, 6, 48, 999_999], fix)
    assert r["changed"] == 2 and {f["id"]: f["code"] for f in r["failed"]} == {48: "INVALID_INPUT",
                                                                               999_999: "NOT_FOUND"}
    under = [e for e in edits.get_edits(ctx, 5)["edits"] if e["kind"] == "underwater"]
    assert len(under) == 1 and under[0]["params"] == fix
    assert edits.run_set_underwater(ctx, [5], fix)["changed"] == 0                     # already so
    assert edits.run_set_underwater(ctx, [5], {**fix, "strength": 0.8})["changed"] == 1
    assert edits.run_set_underwater(ctx, [5, 7], None)["changed"] == 1                # 7 had none
    assert not [e for e in edits.get_edits(ctx, 5)["edits"] if e["kind"] == "underwater"]


def test_run_set_underwater_params_by_photo_is_one_undo_step(impl, ctx):
    fix = {"water": "blue_ocean", "strength": 0.6}
    edits.run_set_underwater(ctx, [7], fix)
    own = {5: {**fix, "strength": 0.3}, 7: None}
    r = edits.run_set_underwater(ctx, [5, 6, 7], fix, params_by_photo=own)
    assert r == {"changed": 3, "failed": []}

    def under(pid):
        return [e["params"] for e in edits.get_edits(ctx, pid)["edits"] if e["kind"] == "underwater"]
    assert (under(5), under(6), under(7)) == ([own[5]], [fix], [])
    assert edits.undo_edit(ctx, 6)["changed"] == 3                          # one step for the three
    assert (under(5), under(6), under(7)) == ([], [], [fix])
    for bad in ({8: fix}, {5: ["not", "an", "object"]}, ["not", "a", "dict"]):
        with pytest.raises(ServiceError) as e:
            edits.run_set_underwater(ctx, [5], None, params_by_photo=bad)   # type: ignore[arg-type]
        assert e.value.code is ErrorCode.INVALID_INPUT


def _check_suggestion(ctx, photo_id, s):  # type: ignore[no-untyped-def]
    """A suggestion's crop is a crop instruction add_edit takes as it is."""
    assert s["kind"] in ("corners", "border", "framing") and isinstance(s["reason"], str) and s["reason"]
    c = s["crop"]
    assert 0 <= c["left"] < c["right"] <= 1 and 0 <= c["top"] < c["bottom"] <= 1
    assert c["orientation"] in ("wide", "tall")
    assert s["angle"] is None or -45 <= s["angle"] <= 45
    assert s["angle"] is None or s["kind"] == "border"
    if s["kind"] == "border":      # CC-044: the print's four corners, as fractions of the upright photo
        assert len(s["print_corners"]) == 4 and all(len(p) == 2 and 0 <= p[0] <= 1 and 0 <= p[1] <= 1
                                                    for p in s["print_corners"])
    else:
        assert "print_corners" not in s
    if "corners" in c:             # CC-049: a perspective crop squares the print, its corners the print's
        assert s["kind"] == "border" and c["corners"] == s["print_corners"] and s["angle"] == 0.0
        assert c["shape"] == "free" and (c["left"], c["top"]) == (min(p[0] for p in c["corners"]),
                                                                   min(p[1] for p in c["corners"]))


QUAD = [[0.1, 0.12], [0.85, 0.08], [0.9, 0.9], [0.06, 0.86]]
SQUARED = {"kind": "crop", "params": {"shape": "free", "corners": QUAD}}


def test_a_perspective_crop_goes_first_in_place_of_the_straighten_and_crop(impl, ctx):
    """CC-049: squaring a print is one crop with four corners, first in the list, and one Undo step."""
    edits.add_edit(ctx, [5], {"kind": "straighten", "params": {"angle": 4}})
    edits.add_edit(ctx, [5], BRIGHT)  # type: ignore[arg-type]
    edits.add_edit(ctx, [5], {"kind": "crop", "params": {"shape": "free", "left": 0.1, "top": 0.1, "right": 0.9,
                                                         "bottom": 0.9}})
    before = [e["kind"] for e in edits.get_edits(ctx, 5)["edits"]]
    assert edits.add_edit(ctx, [5], SQUARED) == {"changed": 1, "failed": []}  # type: ignore[arg-type]
    lst = edits.get_edits(ctx, 5)
    assert [e["kind"] for e in lst["edits"]] == ["crop", "brightness"]
    p = lst["edits"][0]
    assert p["position"] == 1 and p["name"] == "Crop squared"
    assert p["params"] == {"shape": "free", "orientation": "wide", "left": 0.06, "top": 0.08, "right": 0.9,
                           "bottom": 0.9, "corners": QUAD}
    # a straighten added after it is drawn on the squared picture, so it stays after it
    edits.add_edit(ctx, [5], {"kind": "straighten", "params": {"angle": 2}})
    assert [e["kind"] for e in edits.get_edits(ctx, 5)["edits"]] == ["crop", "brightness", "straighten"]
    edits.undo_edit(ctx, 5)
    edits.undo_edit(ctx, 5)                                  # one step brings the straighten and crop back
    assert [e["kind"] for e in edits.get_edits(ctx, 5)["edits"]] == before
    edits.restore_edit(ctx, 5)
    edits.add_edit(ctx, [5], {"kind": "straighten", "params": {"angle": 2}})
    moved = [[0.12, 0.1], [0.88, 0.1], [0.9, 0.92], [0.1, 0.88]]
    lst = edits.update_edit(ctx, 5, p["edit_id"], {"shape": "free", "corners": moved})   # a corner dragged
    assert [e["kind"] for e in lst["edits"]] == ["crop", "brightness"]   # level again: the straighten goes
    assert lst["edits"][0]["params"]["corners"] == moved and lst["edits"][0]["params"]["left"] == 0.1
    edits.delete_edits(ctx, [5])                             # Back to the original
    assert edits.get_edits(ctx, 5)["edits"] == []


def test_a_perspective_crop_turns_with_the_photo(impl, ctx):
    edits.add_edit(ctx, [6], SQUARED)  # type: ignore[arg-type]
    edits.update_orientation(ctx, [6], 1)
    (p,) = edits.get_edits(ctx, 6)["edits"]
    # one turn right: (x, y) -> (1 - y, x), and the corner now at the top left (the old bottom left) first
    assert p["params"]["corners"] == [[0.14, 0.06], [0.88, 0.1], [0.92, 0.85], [0.1, 0.9]]
    assert (p["params"]["left"], p["params"]["top"], p["params"]["right"], p["params"]["bottom"]) == (0.1, 0.06, 0.92, 0.9)
    edits.update_orientation(ctx, [6], 3)
    assert edits.get_edits(ctx, 6)["edits"][0]["params"]["corners"] == QUAD


def test_crop_suggestions(impl, ctx):
    """CC-028: Crop for me. Corners whenever the photo is straightened; nothing is saved."""
    plain = edits.find_crop_suggestions(ctx, 1)
    assert plain["photo_id"] == 1 and isinstance(plain["notes"], list)
    assert "corners" not in [s["kind"] for s in plain["suggestions"]]
    for s in plain["suggestions"]:
        _check_suggestion(ctx, 1, s)
    edits.add_edit(ctx, [1], {"kind": "straighten", "params": {"angle": 7}})
    before = edits.get_edits(ctx, 1)
    out = edits.find_crop_suggestions(ctx, 1, ["corners"])
    assert out["angle"] == 7 and [s["kind"] for s in out["suggestions"]] == ["corners"]
    corners = out["suggestions"][0]
    _check_suggestion(ctx, 1, corners)
    assert corners["reason"] == "Trims the empty corners left by straightening"
    assert edits.get_edits(ctx, 1) == before                  # nothing saved
    square = edits.find_crop_suggestions(ctx, 1, ["corners"], shape="square")["suggestions"][0]
    assert square["crop"]["shape"] == "square"
    assert edits.add_edit(ctx, [1], {"kind": "crop", "params": square["crop"]})["changed"] == 1
    # the slider's angle, not yet saved
    assert edits.find_crop_suggestions(ctx, 2, ["corners"], angle=-3.5)["suggestions"][0]["kind"] == "corners"
    assert edits.find_crop_suggestions(ctx, 2, ["corners"])["suggestions"] == []


def test_crop_suggestions_for_a_print(impl, ctx):
    """CC-044: a scan of a print gets the print, with its corners, or the note that none was found."""
    from core.shared import fakes
    scan = next(p.photo_id for p in fakes.library().photos.values() if p.file_name.startswith("scan_"))
    out = edits.find_crop_suggestions(ctx, scan, ["border"])
    for s in out["suggestions"]:
        _check_suggestion(ctx, scan, s)
    assert out["suggestions"] or "No print with clear edges was found." in out["notes"]
    squared = [s for s in out["suggestions"] if "corners" in s["crop"]]
    if squared:                    # CC-049: add_edit takes the suggestion's perspective crop as it is
        assert edits.add_edit(ctx, [scan], {"kind": "crop", "params": squared[0]["crop"]})["changed"] == 1
        assert edits.get_edits(ctx, scan)["edits"][0]["params"] == squared[0]["crop"]


def test_crop_suggestions_refuse_bad_input(impl, ctx):
    for kwargs in ({"kinds": []}, {"kinds": ["zoom"]}, {"angle": 50}, {"shape": "5:4"}, {"orientation": "up"}):
        with pytest.raises(ServiceError) as e:
            edits.find_crop_suggestions(ctx, 1, **kwargs)
        assert e.value.code is ErrorCode.INVALID_INPUT, kwargs
    with pytest.raises(ServiceError) as e:
        edits.find_crop_suggestions(ctx, 48)
    assert e.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(ServiceError) as e:
        edits.find_crop_suggestions(ctx, 999_999)
    assert e.value.code is ErrorCode.NOT_FOUND
