"""Contract tests for L1 Album export. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.albumexport import service as albumexport
from core.albums import service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.settings import service as settings
from core.shared import runtime
from tests.modules.albumexport.fakes import keyring_and_google


@pytest.fixture(autouse=True)
def _no_outside_services(keyring_and_google):
    """Real runs keep secrets in an in-memory keyring and talk to a fake Google Photos, never the real ones."""
    return keyring_and_google


# Album 2 (Tuscany 2019, hand-picked, photos 1-6) starts exported to a folder with copies of photos 1-4.
# Album 4 (Best of) starts with export off.


def _run(ctx, job_id):
    assert isinstance(job_id, int)
    runtime.jobs().wait(job_id)
    return jobs.get_job(ctx, job_id)


def test_export_shape_and_counts(impl, ctx):
    e = albumexport.get_album_export(ctx, 2)
    assert e["enabled"] and e["target_type"] == "folder" and e["shape"] == "one_folder"
    assert e["new"] == 2 and e["changed"] == 0 and e["gone"] == 0 and e["exported_count"] == 4
    assert "/" not in (e["target_name"] or "") and "\\" not in (e["target_name"] or "")


def test_unknown_album_is_not_found(impl, ctx):
    with pytest.raises(ServiceError) as e:
        albumexport.get_album_export(ctx, 999)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_refresh_preview_then_job_brings_copies_up_to_date(impl, ctx):
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert plan == {"add": 2, "replace": 0, "remove": 0, "missing": 0, "extra_files": [], "left_alone": [],
                    "mirror": True, "no_rules": None}
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["state"] == "succeeded" and job["result"]["added"] == 2 and job["result"]["recognised"] == 0
    after = albumexport.get_album_export(ctx, 2)
    assert after["new"] == 0 and after["exported_count"] == 6 and after["last_refresh"]


def test_rebuild_removes_every_copy_and_exports_again(impl, ctx):
    assert albumexport.preview_rebuild_export(ctx, 2) == {"add": 6, "replace": 0, "remove": 4, "missing": 0,
                                                          "extra_files": [], "left_alone": [], "mirror": False, "no_rules": None}
    job = _run(ctx, albumexport.start_rebuild_export(ctx, 2))
    assert job["state"] == "succeeded"
    assert albumexport.get_album_export(ctx, 2)["last_rebuild"]


def test_export_off_is_a_conflict(impl, ctx):
    for fn in (albumexport.preview_refresh_export, albumexport.start_refresh_export,
               albumexport.preview_rebuild_export):
        with pytest.raises(ServiceError) as e:
            fn(ctx, 4)
        assert e.value.code is ErrorCode.CONFLICT


def test_folder_target_takes_a_picked_folder_and_never_returns_it(impl, ctx, tmp_path):
    e = albumexport.update_album_export(ctx, 4, {"enabled": True, "target_type": "meural",
                                                  "folder": str(tmp_path / "Meural card")})
    assert e["enabled"] and e["target_type"] == "meural" and str(tmp_path) not in (e["target_name"] or "")
    with pytest.raises(ServiceError) as err:
        albumexport.update_album_export(ctx, 1, {"enabled": True, "target_type": "folder", "folder": "relative/x"})
    assert err.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(ServiceError) as err:
        albumexport.update_album_export(ctx, 1, {"colour": "red"})  # type: ignore[typeddict-unknown-key]
    assert err.value.code is ErrorCode.INVALID_INPUT


def test_copy_names_with_order_template(impl, ctx):
    p = albumexport.preview_copy_names(ctx, 2, "template", "Tuscany - {order:03d}")
    names = [c["copy_name"] for c in p["sample"]]
    assert names[0].startswith("Tuscany - 001") and len(set(names)) == len(names)
    with pytest.raises(ServiceError) as e:
        albumexport.preview_copy_names(ctx, 2, "template", "{nonsense}")
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_google_needs_the_feature_and_a_sign_in(impl, ctx):
    with pytest.raises(ServiceError) as e:
        albumexport.get_google_account(ctx)
    assert e.value.code is ErrorCode.NOT_AVAILABLE
    settings.set_feature(ctx, "google_photos_export", True)
    assert albumexport.get_google_account(ctx)["signed_in"] is False
    albumexport.update_album_export(ctx, 2, {"target_type": "google_photos", "google_album_title": "Frame"})
    with pytest.raises(ServiceError) as e:
        albumexport.start_refresh_export(ctx, 2)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED
    link = albumexport.create_google_sign_in(ctx)
    assert link["auth_url"].startswith("https://")
    with pytest.raises(ServiceError) as e:
        albumexport.set_google_sign_in_code(ctx, "not-a-state", "abc")
    assert e.value.code is ErrorCode.INVALID_INPUT
    assert albumexport.set_google_sign_in_code(ctx, link["state"], "abc")["signed_in"] is True
    assert _run(ctx, albumexport.start_refresh_export(ctx, 2))["state"] == "succeeded"
    assert albumexport.delete_google_sign_in(ctx)["signed_in"] is False


def test_refresh_all_and_list_exported(impl, ctx):
    page = albumexport.list_exported_albums(ctx)
    assert [a["album_id"] for a in page["items"]] == [2] and page["next_cursor"] == ""
    job = _run(ctx, albumexport.start_refresh_all_exports(ctx))
    assert job["state"] == "succeeded" and job["result"]["failed"] == []


def test_refresh_has_two_modes_set_by_sync_deletions(impl, ctx):
    # CC-025: sync deletions on keeps the folder exactly like the album; off, Refresh only sends copies.
    assert albumexport.preview_refresh_export(ctx, 2)["mirror"] is True
    albumexport.update_album_export(ctx, 2, {"sync_deletions": False})
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert plan["mirror"] is False and plan["missing"] == 0 and plan["extra_files"] == [] and plan["left_alone"] == []
    assert plan["remove"] == 0
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2, remove_files=[]))
    r = job["result"]
    assert job["state"] == "succeeded" and r["extra_removed"] == 0 and r["put_back"] == 0
    for key in ("put_back", "extra_removed", "extra_kept"):
        assert isinstance(r[key], int)


def test_remove_files_must_be_a_list_of_paths(impl, ctx):
    with pytest.raises(ServiceError) as e:
        albumexport.start_refresh_export(ctx, 2, remove_files="notes.txt")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_a_smart_album_with_no_rules_warns_it_holds_every_photo(impl, ctx, tmp_path):
    # CC-042 (D-47): a smart album with no rules holds every photo; its export says so, and still goes ahead.
    assert albumexport.get_album_export(ctx, 2)["no_rules"] is None              # hand-picked: no warning
    empty = {"version": 1, "include_in_review": False, "root": {"type": "group", "negate": False, "items": []}}
    a = albums.create_album(ctx, {"name": "Everything", "parent_id": None, "membership": "filter", "rules": empty})
    e = albumexport.update_album_export(ctx, a["album_id"], {"enabled": True, "target_type": "folder",
                                                              "folder": str(tmp_path / "frame")})
    held = albums.get_album(ctx, a["album_id"])["photo_count"]
    assert held > 0 and e["no_rules"]["photos"] == held and e["no_rules"]["bytes"] > 0
    assert albumexport.preview_refresh_export(ctx, a["album_id"])["no_rules"] == e["no_rules"]
    assert albumexport.preview_rebuild_export(ctx, a["album_id"])["no_rules"] == e["no_rules"]
    four_up = {"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]}
    albums.update_album(ctx, a["album_id"], {"rules": {**empty, "root": {**empty["root"], "items": [
        {"join": "and", "node": four_up}]}}})
    assert albumexport.get_album_export(ctx, a["album_id"])["no_rules"] is None
    assert albumexport.preview_refresh_export(ctx, a["album_id"])["no_rules"] is None
