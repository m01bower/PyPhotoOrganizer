"""Contract tests for C1 Import scan and sidecars, and the import job. Both the stand-in and the real module must pass."""
from __future__ import annotations

import json

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.imports import service as imports
from core.jobs import service as jobs
from core.shared import runtime

# The sample archive has three past imports: "Canon card" (Copy, photos 1-18 and video 48, a second
# copy of photo 2, a filtered icon, an unpaired sidecar, a skipped Thumbs.db), "Phone" (Move,
# photos 19-32, a copy of archived photo 1, one failed file) and "Old laptop" (review on, photos
# 33-47; the source is not connected now). Photos 19-32 have an AAE sidecar.

STATUSES = {"Unpaired", "Skipped", "Filtered", "Staged", "NotKept", "Queued", "Approved", "Archived", "Rejected"}


def _code(fn, *args, **kw):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def _session(ctx, source_name):  # type: ignore[no-untyped-def]
    return next(s for s in imports.list_import_sessions(ctx)["items"] if s["source_name"] == source_name)


def _source(ctx, name):  # type: ignore[no-untyped-def]
    return next(s for s in imports.list_import_sources(ctx)["items"] if s["name"] == name)


def _set_features(on: list[str]) -> None:
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = ? WHERE id = 1",
                                           (json.dumps(on),)))


def _finish(ctx, job_id):  # type: ignore[no-untyped-def]
    assert runtime.jobs().wait(job_id) == "succeeded"
    return jobs.get_job(ctx, job_id)


def test_sources_are_listed_by_root(impl, ctx):
    page = imports.list_import_sources(ctx)
    assert page["next_cursor"] == "" and page["items"]
    for s in page["items"]:
        assert isinstance(s["root_id"], int) and s["kind"] in ("card", "folder", "phone")
        assert "path" not in s and "folder" not in s          # a path never comes back out (D-30)
        if not s["is_reachable"]:
            assert s["new_photo_count"] is None


def test_add_and_remove_import_source(impl, ctx, tmp_path):
    assert _code(imports.add_import_source, ctx, "relative/folder") is ErrorCode.INVALID_INPUT
    assert _code(imports.add_import_source, ctx, str(tmp_path / "missing")) is ErrorCode.INVALID_INPUT
    src = imports.add_import_source(ctx, str(tmp_path), name="Inbox")
    assert src["name"] == "Inbox" and src["is_reachable"] and src["last_imported"] is None
    assert src["root_id"] in [s["root_id"] for s in imports.list_import_sources(ctx)["items"]]
    assert _code(imports.add_import_source, ctx, str(tmp_path)) is ErrorCode.CONFLICT
    imports.remove_import_source(ctx, src["root_id"])
    assert _code(imports.remove_import_source, ctx, src["root_id"]) is ErrorCode.NOT_FOUND


def test_start_import_runs_and_makes_a_session_per_source(impl, ctx):
    card, phone = _source(ctx, "Canon card"), _source(ctx, "Phone")
    request = {"sources": [{"root_id": card["root_id"]}, {"root_id": phone["root_id"]}]}
    preview = imports.preview_import(ctx, request)
    job = _finish(ctx, imports.start_import(ctx, request))
    assert job["type"] == "import"
    sids = job["result"]["session_ids"]
    assert len(sids) == 2
    added = 0
    for sid in sids:
        s = imports.get_import_session(ctx, sid)
        assert s["state"] == "finished" and s["originals"] == "copy" and not s["review_before_archive"]
        assert s["photos_all_copied"] and s["safe_to_delete_originals"] == (s["left_out"]["count"] == 0)
        added += s["totals"]["added"]
    assert added == preview["to_import"] == preview["straight_to_archive"]
    assert _source(ctx, "Canon card")["last_imported"] is not None


def test_start_import_checks_its_request(impl, ctx):
    card = _source(ctx, "Canon card")["root_id"]
    assert _code(imports.start_import, ctx, {"sources": []}) is ErrorCode.INVALID_INPUT
    assert _code(imports.start_import, ctx, {"sources": [{"root_id": card}, {"root_id": card}]}) \
        is ErrorCode.INVALID_INPUT
    assert _code(imports.start_import, ctx, {"sources": [{"root_id": card}], "originals": "cut"}) \
        is ErrorCode.INVALID_INPUT
    assert _code(imports.start_import, ctx, {"sources": [{"root_id": 999_999}]}) is ErrorCode.NOT_FOUND
    laptop = _source(ctx, "Old laptop")["root_id"]                # not connected
    assert _code(imports.start_import, ctx, {"sources": [{"root_id": laptop}]}) is ErrorCode.PRECONDITION_FAILED


def test_review_first_needs_the_feature_and_leaves_photos_waiting(impl, ctx):
    card = _source(ctx, "Canon card")["root_id"]
    request = {"sources": [{"root_id": card, "review_first": True}], "skip_videos": True}
    assert _code(imports.start_import, ctx, request) is ErrorCode.NOT_AVAILABLE   # off by default
    _set_features(["review_before_archive", "similar_photos"])
    assert _source(ctx, "Canon card")["review_first"] is True
    sid = _finish(ctx, imports.start_import(ctx, request))["result"]["session_ids"][0]
    s = imports.get_import_session(ctx, sid)
    assert s["state"] == "waiting_for_approval" and s["totals"]["waiting"] > 0 and s["totals"]["added"] == 0
    assert not s["safe_to_delete_originals"]       # none of them is in the archive until it is approved (CC-088)
    assert s["totals"]["dates_to_check"] == 0      # Needs review lists photos of the archive
    assert 0 <= s["totals"]["dates_to_check_waiting"] <= s["totals"]["waiting"]
    queued = imports.list_import_files(ctx, sid, status="Queued")["items"]
    assert queued and all(f["photo_id"] is not None for f in queued)        # photo IDs before the archive (D-01)
    assert any(f["media_kind"] == "video" for f in imports.list_import_files(ctx, sid, status="Skipped")["items"])
    assert sid in [x["session_id"] for x in
                   imports.list_import_sessions(ctx, state="waiting_for_approval")["items"]]


def test_session_history_and_originals(impl, ctx):
    card, phone = _session(ctx, "Canon card"), _session(ctx, "Phone")
    assert card["originals"] == "copy" and card["photos_all_copied"]
    assert not card["safe_to_delete_originals"]        # files were left out, with no copy (CC-091)
    assert phone["originals"] == "move" and not phone["safe_to_delete_originals"] and phone["originals_deleted"] > 0
    t = card["totals"]
    assert t["added"] >= 19 and t["copies_in_import"] == 1 and t["filtered"] == 1 and t["unpaired"] == 1
    assert phone["totals"]["already_in_archive"] == 1 and phone["totals"]["failed"] == 1
    assert _code(imports.get_import_session, ctx, "no-such-session") is ErrorCode.NOT_FOUND


def test_what_was_left_out_is_named_and_a_problem_is_never_safe_to_delete(impl, ctx):      # CC-089
    card, phone = _session(ctx, "Canon card"), _session(ctx, "Phone")
    filtered = imports.list_import_files(ctx, card["session_id"], status="Filtered")["items"]
    assert card["left_out"]["count"] >= len(filtered) == 1
    assert filtered[0]["file_name"] in card["left_out"]["names"]
    for s in imports.list_import_sessions(ctx)["items"]:
        assert s["left_out"]["count"] >= len(s["left_out"]["names"])
        assert 0 <= s["totals"]["live_clips"] <= s["totals"]["found"]
        assert not (s["totals"]["failed"] and s["photos_all_copied"])
        if s["safe_to_delete_originals"]:
            assert s["photos_all_copied"] and s["left_out"]["count"] == 0
        out = imports.list_left_out_files(ctx, s["session_id"])                                  # CC-091
        assert out["total"] == s["left_out"]["count"] == len(out["items"])
        assert [f["file_name"] for f in out["items"][:5]] == s["left_out"]["names"]
        if out["total"] > 1:
            first = imports.list_left_out_files(ctx, s["session_id"], page_size=1)
            rest = imports.list_left_out_files(ctx, s["session_id"], cursor=first["next_cursor"])
            assert first["items"] + rest["items"] == out["items"]
    assert _code(imports.list_left_out_files, ctx, "no-such-session") is ErrorCode.NOT_FOUND
    failed = imports.list_import_files(ctx, phone["session_id"], failed_only=True)["items"]
    assert [f["can_try_again"] for f in failed] == [True]
    added = imports.list_import_files(ctx, card["session_id"], status="Archived")["items"]
    assert not any(f["can_try_again"] for f in added)


def test_every_file_found_is_listed_with_its_status(impl, ctx):
    sid = _session(ctx, "Canon card")["session_id"]
    files = imports.list_import_files(ctx, sid)["items"]
    assert {f["status"] for f in files} <= STATUSES
    assert {"Archived", "NotKept", "Filtered", "Unpaired", "Skipped"} <= {f["status"] for f in files}
    filtered = imports.list_import_files(ctx, sid, status="Filtered")["items"]
    assert filtered[0]["filter_reason"] and filtered[0]["photo_id"] is None
    assert [f["file_name"] for f in imports.list_import_files(ctx, sid, text="thumbs")["items"]] == ["Thumbs.db"]
    assert _code(imports.list_import_files, ctx, sid, status="Lost") is ErrorCode.INVALID_INPUT
    assert _code(imports.list_import_files, ctx, "no-such-session") is ErrorCode.NOT_FOUND


def test_file_list_pages(impl, ctx):
    sid = _session(ctx, "Canon card")["session_id"]
    first = imports.list_import_files(ctx, sid, page_size=5)
    assert len(first["items"]) == 5 and first["next_cursor"]
    second = imports.list_import_files(ctx, sid, cursor=first["next_cursor"], page_size=5)
    assert not {f["file_id"] for f in first["items"]} & {f["file_id"] for f in second["items"]}
    assert _code(imports.list_import_files, ctx, sid, page_size=1001) is ErrorCode.INVALID_INPUT


def test_try_again_on_failed_files(impl, ctx):
    sid = _session(ctx, "Phone")["session_id"]
    failed = imports.list_import_files(ctx, sid, failed_only=True)["items"]
    assert len(failed) == 1 and failed[0]["problem"]
    ok = imports.list_import_files(ctx, sid, status="Archived", page_size=1)["items"][0]
    assert _code(imports.start_retry_import_files, ctx, sid, []) is ErrorCode.INVALID_INPUT
    job = _finish(ctx, imports.start_retry_import_files(ctx, sid, [failed[0]["file_id"], ok["file_id"], 999_999]))
    result = job["result"]
    assert result["changed"] == 1
    assert sorted(f["code"] for f in result["failed"]) == ["CONFLICT", "NOT_FOUND"]
    assert imports.list_import_files(ctx, sid, failed_only=True)["items"] == []


def test_import_settings(impl, ctx):
    s = imports.get_import_settings(ctx)
    assert ".jpg" in s["file_endings"] and ".xmp" in s["sidecar_extensions"] and s["import_speed"] == "normal"
    assert imports.set_file_endings(ctx, ["JPG", ".heic", ".jpg"]) == [".jpg", ".heic"]
    for bad in ([], [".cr2"], [".xmp"]):
        assert _code(imports.set_file_endings, ctx, bad) is ErrorCode.INVALID_INPUT
    assert _code(imports.set_sidecar_extensions, ctx, [".jpg"]) is ErrorCode.INVALID_INPUT
    assert imports.set_import_speed(ctx, "full") == "full"
    assert _code(imports.set_import_speed, ctx, "overnight") is ErrorCode.INVALID_INPUT
    assert imports.set_skipped_folder_names(ctx, ["@eaDir", " ", "@eaDir"]) == ["@eaDir"]
    assert _code(imports.set_skipped_folder_names, ctx, ["a/b"]) is ErrorCode.INVALID_INPUT
    assert imports.get_import_settings(ctx)["skipped_folder_names"] == ["@eaDir"]


def test_metadata_evidence_and_sidecars(impl, ctx):
    lines = imports.list_metadata_evidence(ctx, 1)["items"]
    assert {"file", "filename", "folder", "os"} <= {e["origin"] for e in lines}
    assert all(e["value"] is not None or e["binary_sha256"] for e in lines)
    assert all(e["origin"] == "file" for e in imports.list_metadata_evidence(ctx, 1, origin="file")["items"])
    sidecars = imports.list_sidecars(ctx, 20)
    assert sidecars and sidecars[0]["link_strength"] in ("locked", "probable", "weak", "none")
    from_sidecar = imports.list_metadata_evidence(ctx, 20, sidecar_id=sidecars[0]["sidecar_id"])["items"]
    assert from_sidecar and all(e["origin"] == "sidecar" for e in from_sidecar)
    assert _code(imports.list_metadata_evidence, ctx, 999_999) is ErrorCode.NOT_FOUND
    assert _code(imports.list_sidecars, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_event_clues(impl, ctx):
    clues = imports.list_event_clues(ctx, photo_id=1)["items"]
    assert any(c["clue_type"] == "folder_word" for c in clues)
    sid = _session(ctx, "Canon card")["session_id"]
    keywords = imports.list_event_clues(ctx, session_id=sid, clue_type="keyword")["items"]
    assert keywords and all(c["clue_type"] == "keyword" for c in keywords)
    assert _code(imports.list_event_clues, ctx) is ErrorCode.INVALID_INPUT
    assert _code(imports.list_event_clues, ctx, photo_id=1, session_id=sid) is ErrorCode.INVALID_INPUT


# --- CC-004: owners and watched folders ---------------------------------------------------------

def test_each_source_shows_its_owner(impl, ctx):
    assert _source(ctx, "Phone")["owner_id"] == 2              # Anna's phone
    assert _source(ctx, "Canon card")["owner_id"] == 1


def test_set_source_owner(impl, ctx):
    card = _source(ctx, "Canon card")
    assert imports.set_source_owner(ctx, card["root_id"], 2)["owner_id"] == 2
    assert _source(ctx, "Canon card")["owner_id"] == 2
    assert imports.set_source_owner(ctx, card["root_id"], 2)["owner_id"] == 2     # the same again: no change
    assert _code(imports.set_source_owner, ctx, card["root_id"], 999) is ErrorCode.NOT_FOUND
    assert _code(imports.set_source_owner, ctx, 999, 1) is ErrorCode.NOT_FOUND


def test_nothing_is_watched_until_chosen(impl, ctx):                  # CC-077: Import is one-time
    assert imports.list_watched_folders(ctx)["folders"] == []
    job = _finish(ctx, imports.start_watched_folders(ctx))
    assert job["type"] == "auto_import" and job["result"]["session_ids"] == []


def test_a_watched_folder_runs_with_its_own_settings(impl, ctx, tmp_path):      # CC-077
    from tests.photo_factory import make_photo
    folder = tmp_path / "Scanner"
    make_photo(folder / "Xmas" / "a.jpg", taken="2021-12-24 10:00:00")
    wait = imports.list_watched_folders(ctx)["review_available"]
    w = imports.add_watched_folder(ctx, str(folder), {"run_when": "manual", "review_first": wait})
    assert (w["name"], w["album_mode"], w["originals"], w["enabled"], w["run_when"]) == \
        ("Scanner", "none", "copy", True, "manual")
    assert w["review_first"] is wait and w["folder"] and w["is_reachable"]
    assert _code(imports.add_watched_folder, ctx, str(folder)) is ErrorCode.CONFLICT
    assert w["root_id"] in [s["root_id"] for s in imports.list_import_sources(ctx)["items"]]

    scheduled = _finish(ctx, imports.start_watched_folders(ctx, scheduled=True))   # only when run: not scheduled
    assert scheduled["result"]["session_ids"] == []
    job = _finish(ctx, imports.start_watched_folders(ctx))
    [sid] = job["result"]["session_ids"]
    session = imports.get_import_session(ctx, sid)
    assert session["source_root_id"] == w["root_id"]
    if wait:                                                       # wait for approval is honoured
        assert session["totals"]["waiting"] >= 1 and session["totals"]["added"] == 0
    assert len(job["result"]["words"]) == 1 and "Scanner" in job["result"]["words"][0]
    listed = imports.list_watched_folders(ctx)
    assert listed["folders"][0]["last_run_words"] == job["result"]["words"][0]

    off = imports.update_watched_folder(ctx, w["watch_id"], {"enabled": False, "originals": "move"})
    assert off["enabled"] is False and off["originals"] == "move"
    assert _code(imports.update_watched_folder, ctx, w["watch_id"], {"album_mode": "album"}) is ErrorCode.INVALID_INPUT
    assert _code(imports.update_watched_folder, ctx, w["watch_id"], {"when": "now"}) is ErrorCode.INVALID_INPUT
    assert _code(imports.update_watched_folder, ctx, 999, {"enabled": True}) is ErrorCode.NOT_FOUND
    imports.remove_watched_folder(ctx, w["watch_id"])
    assert imports.list_watched_folders(ctx)["folders"] == []
    assert w["root_id"] in [s["root_id"] for s in imports.list_import_sources(ctx)["items"]]   # the source stays
    assert _code(imports.remove_watched_folder, ctx, w["watch_id"]) is ErrorCode.NOT_FOUND


def test_preview_says_how_much_it_copies_and_how_many_album_folders(impl, ctx):    # CC-008
    card = _source(ctx, "Canon card")
    preview = imports.preview_import(ctx, {"sources": [{"root_id": card["root_id"]}]})
    for s in preview["sources"]:
        assert isinstance(s["bytes"], int) and s["bytes"] >= 0
        assert isinstance(s["album_folders"], int) and s["album_folders"] >= 0
        assert s["bytes"] > 0 or s["photos"] + s["videos"] == 0
        assert s["album_folders"] == 0 or s["new_album"] or not s["make_album"]
    assert preview["bytes"] == sum(s["bytes"] for s in preview["sources"])


def test_make_album_is_off_until_chosen_and_then_remembered(impl, ctx, tmp_path):    # CC-064
    (tmp_path / "Trips" / "Tuscany").mkdir(parents=True)
    src = imports.add_import_source(ctx, str(tmp_path / "Trips"), name="Trips")
    assert src["make_album"] is False                         # trees matter only when the operator says so
    assert all(isinstance(s["make_album"], bool) for s in imports.list_import_sources(ctx)["items"])
    card = _source(ctx, "Canon card")
    off = imports.preview_import(ctx, {"sources": [{"root_id": card["root_id"]}]})["sources"][0]
    assert off["make_album"] is False and off["new_album"] is None and off["album_name"] == "Canon card"
    on = imports.preview_import(ctx, {"sources": [{"root_id": card["root_id"], "make_album": True}]})["sources"][0]
    assert on["make_album"] is True and on["album_name"] == "Canon card"
    assert on["new_album"] in (None, "Canon card") and (on["new_album"] or on["album_folders"] == 0)
    assert _code(imports.preview_import, ctx, {"sources": [{"root_id": card["root_id"], "make_album": "yes"}]}) \
        is ErrorCode.INVALID_INPUT
    _finish(ctx, imports.start_import(ctx, {"sources": [{"root_id": card["root_id"], "make_album": True}]}))
    assert _source(ctx, "Canon card")["make_album"] is True    # remembered for the next import
    again = imports.preview_import(ctx, {"sources": [{"root_id": card["root_id"]}]})["sources"][0]
    assert again["make_album"] is True
    _finish(ctx, imports.start_import(ctx, {"sources": [{"root_id": card["root_id"], "make_album": False}]}))
    assert _source(ctx, "Canon card")["make_album"] is False


def test_an_album_name_already_taken_is_asked_about_before_importing(impl, ctx, tmp_path):    # CC-064, D-23
    (tmp_path / "Tuscany 2019" / "Siena").mkdir(parents=True)
    src = imports.add_import_source(ctx, str(tmp_path / "Tuscany 2019"))
    off = imports.preview_import(ctx, {"sources": [{"root_id": src["root_id"]}]})["sources"][0]
    on = imports.preview_import(ctx, {"sources": [{"root_id": src["root_id"], "make_album": True}]})["sources"][0]
    clash = on["album_clash"]
    assert clash is not None and clash["name"] == "Tuscany 2019" and clash["kind"] in ("hand_picked", "filter")
    assert off["album_clash"] is None or off["album_clash"]["album_id"] == clash["album_id"]
    choice = {"root_id": src["root_id"], "make_album": True}
    assert _code(imports.start_import, ctx, {"sources": [choice]}) is ErrorCode.CONFLICT   # nothing read yet
    assert imports.list_import_sessions(ctx, source_root_id=src["root_id"])["items"] == []
    _finish(ctx, imports.start_import(ctx, {"sources": [{**choice, "add_to_album": clash["album_id"]}]}))
    assert _code(imports.preview_import, ctx, {"sources": [{**choice, "add_to_album": "x"}]}) is ErrorCode.INVALID_INPUT


def test_totals_count_dates_to_check_and_files_say_where_they_went(impl, ctx):    # CC-008
    for s in imports.list_import_sessions(ctx)["items"]:
        assert isinstance(s["totals"]["dates_to_check"], int)
        assert 0 <= s["totals"]["dates_to_check"] <= s["totals"]["found"]
    assert _session(ctx, "Old laptop")["totals"]["dates_to_check"] > 0     # its scans have doubtful dates
    sid = _session(ctx, "Canon card")["session_id"]
    for f in imports.list_import_files(ctx, sid)["items"]:
        if f["status"] == "Archived":
            assert f["went_to"] and not f["went_to"].startswith("/") and f["went_to"][:4].isdigit()
        elif f["status"] in ("NotKept", "Filtered", "Unpaired", "Skipped"):
            assert f["went_to"] is None


def test_read_step_for_a_listed_session(impl, ctx):                    # CC-014
    sid = _session(ctx, "Canon card")["session_id"]
    assert imports.run_read_step(ctx, sid) == {"done": 0, "remaining": 0, "failed": []}   # read at import already
    assert _code(imports.run_read_step, ctx, "no-such-session") is ErrorCode.NOT_FOUND


def test_read_siblings_of_photos_with_no_display_copy(impl, ctx):          # CC-057
    # No sample photo has a "<name>_display.jpeg" beside it: nothing is read, nothing is found.
    assert imports.run_read_siblings(ctx, [1, 2, 19, 999]) == []
    assert imports.run_read_siblings(ctx, []) == []
    for bad in ("1", [True], [1.5], list(range(10_001))):
        assert _code(imports.run_read_siblings, ctx, bad) is ErrorCode.INVALID_INPUT
