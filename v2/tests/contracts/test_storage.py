"""Contract tests for L7 Storage roots. Both the stand-in and the real module must pass.

Real-module runs build the same sample roots (two archive disks, the first
located here; a video disk; prior revisions; the delete vault) and a few
files in a month-name layout.
"""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.shared import runtime
from core.storage import service as storage


def _code(fn, *args, **kw):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def _archive_disks(ctx):  # type: ignore[no-untyped-def]
    return storage.list_storage_roots(ctx, kind="archive")["items"]


def test_roots_listed_in_fill_order_with_space_when_located(impl, ctx):
    disks = _archive_disks(ctx)
    assert [d["position"] for d in disks] == sorted(d["position"] for d in disks)
    for d in storage.list_storage_roots(ctx)["items"]:
        if d["located_here"]:
            assert d["used_bytes"] is not None and d["free_bytes"] is not None
        else:
            assert d["used_bytes"] is None and d["free_bytes"] is None
    assert _code(storage.list_storage_roots, ctx, kind="attic") is ErrorCode.INVALID_INPUT


def test_create_archive_disk_goes_last_with_default_limit(impl, ctx):
    last = max(d["position"] for d in _archive_disks(ctx))
    r = storage.create_storage_root(ctx, {"kind": "archive", "name": "Archive disk C"})
    assert r["position"] == last + 1 and r["fill_limit_pct"] == 90 and r["status"] == "active"
    assert not r["located_here"]
    assert storage.get_storage_root(ctx, r["root_id"])["name"] == "Archive disk C"
    assert r["root_id"] in [m["root_id"] for m in storage.list_missing_root_locations(ctx)["items"]]


def test_create_rules(impl, ctx):
    assert _code(storage.create_storage_root, ctx, {"kind": "source", "name": "Card"}) is ErrorCode.INVALID_INPUT
    assert _code(storage.create_storage_root, ctx, {"kind": "archive", "name": " "}) is ErrorCode.INVALID_INPUT
    assert _code(storage.create_storage_root, ctx,
                 {"kind": "archive", "name": "X", "fill_limit_pct": 120}) is ErrorCode.INVALID_INPUT
    assert _code(storage.create_storage_root, ctx,
                 {"kind": "backup", "name": "X", "position": 1}) is ErrorCode.INVALID_INPUT
    taken = _archive_disks(ctx)[0]["position"]
    assert _code(storage.create_storage_root, ctx,
                 {"kind": "archive", "name": "X", "position": taken}) is ErrorCode.CONFLICT


def test_update_root(impl, ctx):
    first, second = _archive_disks(ctx)[:2]
    r = storage.update_storage_root(ctx, first["root_id"], {"fill_limit_pct": 80, "name": "Disk A"})
    assert r["fill_limit_pct"] == 80 and r["name"] == "Disk A"
    assert storage.update_storage_root(ctx, first["root_id"], {"status": "full"})["status"] == "full"
    assert _code(storage.update_storage_root, ctx, second["root_id"],
                 {"position": first["position"]}) is ErrorCode.CONFLICT
    assert _code(storage.update_storage_root, ctx, first["root_id"], {"status": "lost"}) is ErrorCode.INVALID_INPUT
    assert _code(storage.update_storage_root, ctx, 999_999, {"name": "X"}) is ErrorCode.NOT_FOUND
    assert _code(storage.get_storage_root, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_last_active_archive_disk_cannot_be_retired(impl, ctx):
    first, second = _archive_disks(ctx)[:2]
    storage.update_storage_root(ctx, second["root_id"], {"status": "retired"})
    assert _code(storage.update_storage_root, ctx, first["root_id"], {"status": "retired"}) is ErrorCode.CONFLICT


def test_set_location_for_this_machine(impl, ctx, tmp_path):
    missing = storage.list_missing_root_locations(ctx)["items"]
    assert missing and all(not m["located_here"] for m in missing)
    rid = missing[0]["root_id"]
    assert _code(storage.set_root_location, ctx, rid, "relative/folder") is ErrorCode.INVALID_INPUT
    assert _code(storage.set_root_location, ctx, rid, str(tmp_path / "nope")) is ErrorCode.EXTERNAL_FAILED
    assert _code(storage.set_root_location, ctx, 999_999, str(tmp_path)) is ErrorCode.NOT_FOUND
    r = storage.set_root_location(ctx, rid, str(tmp_path))
    assert r["located_here"] and "path" not in r and "location" not in r
    assert rid not in [m["root_id"] for m in storage.list_missing_root_locations(ctx)["items"]]


def test_videos_on_own_disks(impl, ctx):
    assert storage.get_videos_on_own_disks(ctx) is False
    assert storage.set_videos_on_own_disks(ctx, True) is True
    assert storage.get_videos_on_own_disks(ctx) is True
    for v in storage.list_storage_roots(ctx, kind="video")["items"]:
        storage.update_storage_root(ctx, v["root_id"], {"status": "retired"})
    storage.set_videos_on_own_disks(ctx, False)
    assert _code(storage.set_videos_on_own_disks, ctx, True) is ErrorCode.PRECONDITION_FAILED


def test_move_into_standard_layout_and_undo(impl, ctx):
    p = storage.preview_move_into_standard_layout(ctx)
    assert p["files_to_move"] > 0 and p["sample"] and p["roots"]
    s = p["sample"][0]
    assert s["old_folder"] != s["new_folder"] and isinstance(s["photo_id"], int)
    job_id = storage.start_move_into_standard_layout(ctx)
    assert runtime.jobs().wait(job_id) == "succeeded"
    assert jobs.get_job(ctx, job_id)["result"]["changed"] == p["files_to_move"]
    assert storage.preview_move_into_standard_layout(ctx)["files_to_move"] == 0
    undo = storage.undo_move_into_standard_layout(ctx, job_id)
    assert runtime.jobs().wait(undo) == "succeeded"
    assert storage.preview_move_into_standard_layout(ctx)["files_to_move"] == p["files_to_move"]
    assert _code(storage.undo_move_into_standard_layout, ctx, job_id) is ErrorCode.CONFLICT
    assert _code(storage.undo_move_into_standard_layout, ctx, 999_999) is ErrorCode.NOT_FOUND


# -- CC-026: the delete vault and prior revisions are always there ---------------------------------


def test_root_in_use_and_the_default_beside_the_archive(impl, ctx):
    r = storage.get_root_in_use(ctx, "delete_vault")
    assert not r["created"] and r["root"]["kind"] == "delete_vault" and r["root"]["located_here"]
    assert r["folder_name"] is None and r["untidy"] is True              # the sample vault's folder is "vault"
    assert _code(storage.get_root_in_use, ctx, "archive") is ErrorCode.INVALID_INPUT
    for v in storage.list_storage_roots(ctx, kind="delete_vault")["items"]:
        storage.update_storage_root(ctx, v["root_id"], {"status": "retired"})
    made = storage.get_root_in_use(ctx, "delete_vault")
    assert made["created"] and made["folder_name"] == "archive-a - Delete vault" and not made["untidy"]
    assert made["root"]["name"] == "Delete vault" and made["root"]["status"] == "active"
    again = storage.get_root_in_use(ctx, "delete_vault")
    assert not again["created"] and again["root"]["root_id"] == made["root"]["root_id"]


def test_a_chosen_place_gets_its_own_folder(impl, ctx, tmp_path):
    old = storage.get_root_in_use(ctx, "prior_revision")["root"]["root_id"]
    assert storage.preview_root_place(ctx, "prior_revision", str(tmp_path)) == str(tmp_path / "Prior revisions")
    named = tmp_path / "prior REVISIONS"
    named.mkdir()
    assert storage.preview_root_place(ctx, "prior_revision", str(named)) == str(named)    # empty, with the name
    r = storage.set_root_place(ctx, "prior_revision", str(tmp_path))
    assert r["created"] and r["root"]["kind"] == "prior_revision" and r["root"]["located_here"]
    assert storage.get_storage_root(ctx, old)["status"] == "retired"
    assert storage.get_root_in_use(ctx, "prior_revision")["root"]["root_id"] == r["root"]["root_id"]
    assert not storage.set_root_place(ctx, "prior_revision", str(tmp_path))["created"]
    assert _code(storage.set_root_place, ctx, "prior_revision", "relative") is ErrorCode.INVALID_INPUT
    assert _code(storage.set_root_place, ctx, "prior_revision", str(tmp_path / "no")) is ErrorCode.EXTERNAL_FAILED
    assert _code(storage.preview_root_place, ctx, "backup", str(tmp_path)) is ErrorCode.INVALID_INPUT


def test_a_vault_is_tidied_into_its_own_folder_once(impl, ctx):
    vault_id = storage.get_root_in_use(ctx, "delete_vault")["root"]["root_id"]
    p = storage.preview_vault_own_folder(ctx, vault_id)
    assert p["needed"] and p["root_id"] == vault_id and p["files"] >= 1
    assert p["folder"].startswith(p["place"]) and p["folder"].endswith("Delete vault")
    assert storage.set_vault_own_folder(ctx, vault_id)["files"] == p["files"]
    assert not storage.preview_vault_own_folder(ctx, vault_id)["needed"]
    assert storage.get_root_in_use(ctx, "delete_vault")["untidy"] is False
    assert _code(storage.set_vault_own_folder, ctx, vault_id) is ErrorCode.CONFLICT
    prior = storage.get_root_in_use(ctx, "prior_revision")["root"]["root_id"]
    assert _code(storage.preview_vault_own_folder, ctx, prior) is ErrorCode.INVALID_INPUT
    assert _code(storage.preview_vault_own_folder, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_setup_on_a_library_already_set_up(impl, ctx, tmp_path):
    """CC-059: the sample library is set up, so Setup shows the four in use and changes nothing."""
    s = storage.get_setup(ctx)
    assert s["needed"] is False and s["archived_files"] > 0
    assert [f["kind"] for f in s["folders"]] == ["archive", "video", "prior_revision", "delete_vault"]
    assert all(f["in_use"] for f in s["folders"])
    assert _code(storage.get_setup, ctx, "relative/place") is ErrorCode.INVALID_INPUT
    folders = [{"kind": k, "name": n, "path": str(tmp_path / n)} for k, n in
               [("archive", "PhotoVault"), ("video", "VideoVault"), ("prior_revision", "PhotoRevisions"),
                ("delete_vault", "DeletedVault")]]
    checks = storage.preview_setup(ctx, folders)
    assert [c["problem"] for c in checks] == [None] * 4 and not any(c["exists"] for c in checks)
    folders[1]["path"] = folders[0]["path"]
    assert "same folder" in storage.preview_setup(ctx, folders)[1]["problem"]
    assert _code(storage.preview_setup, ctx, folders[:2]) is ErrorCode.INVALID_INPUT
    folders[1]["path"] = str(tmp_path / "VideoVault")
    assert _code(storage.set_up_folders, ctx, folders, []) is ErrorCode.CONFLICT
    assert not (tmp_path / "PhotoVault").exists()


def test_the_database_place(impl, ctx, tmp_path, monkeypatch):
    """CC-059: where the database is; never inside a photo folder; a database opened by name stays put."""
    monkeypatch.delenv("PYPHOTO_DB_SOURCE", raising=False)
    s = storage.get_setup(ctx)
    assert s["database"]["path"].endswith(".db") and s["database"]["can_move"] is False and s["database"]["why_not"]
    archive = next(f for f in s["folders"] if f["kind"] == "archive")["path"]
    inside = storage.preview_database_place(ctx, archive + "/Database")
    assert "inside a photo folder" in inside["problem"]
    chosen = storage.preview_database_place(ctx, str(tmp_path / "Database"), [str(tmp_path / "PhotoVault")])
    assert chosen["problem"] is None and chosen["path"].endswith("PyPhotoOrganizer.pyphoto.db")
    assert "photo folder" in storage.preview_database_place(ctx, str(tmp_path / "PhotoVault" / "db"),
                                                           [str(tmp_path / "PhotoVault")])["problem"]
    assert "network share" in storage.preview_database_place(ctx, "//server/share/db")["problem"]
    assert _code(storage.preview_database_place, ctx, "relative") is ErrorCode.INVALID_INPUT
    assert _code(storage.set_database_place, ctx, str(tmp_path / "Database")) is ErrorCode.PRECONDITION_FAILED


def test_missing_folders_are_found_again_below_one_folder(impl, ctx, tmp_path):
    """CC-083: the folders this computer cannot find are listed; pointing to one folder finds each below it
    (here by its name: the sample's archive disk B and video disk hold no recorded file); nothing is made."""
    lost = {m["name"]: m for m in storage.list_missing_folders(ctx)}
    assert {"Archive disk B", "Video disk"} <= set(lost) and lost["Video disk"]["kind"] == "video"
    base = tmp_path / "Renamed base"
    (base / "Video disk").mkdir(parents=True)
    (base / "more" / "Archive disk B").mkdir(parents=True)
    (base / "other" / "Video disk").mkdir(parents=True)
    seen = {f["name"]: f for f in storage.preview_find_folders(ctx, str(base))["folders"]}
    assert seen["Video disk"]["found_path"] is None and "more than one" in seen["Video disk"]["problem"]
    assert seen["Archive disk B"]["found_path"] == str(base / "more" / "Archive disk B")
    assert seen["Archive disk B"]["found_by"] == "name"
    assert {m["name"] for m in storage.list_missing_folders(ctx)} >= {"Archive disk B", "Video disk"}  # looked only
    (base / "other" / "Video disk").rmdir()
    done = storage.set_found_folders(ctx, str(base))
    assert done["found"] >= 2 and done["still_missing"] == len(done["folders"]) - done["found"]
    assert not {m["name"] for m in storage.list_missing_folders(ctx)} & {"Archive disk B", "Video disk"}
    assert sorted(p.name for p in base.rglob("*")) == ["Archive disk B", "Video disk", "more", "other"]
    assert _code(storage.preview_find_folders, ctx, "relative/place") is ErrorCode.INVALID_INPUT
    assert _code(storage.set_found_folders, ctx, str(tmp_path / "nope")) is ErrorCode.EXTERNAL_FAILED


def test_the_safety_copy_for_a_new_version_says_when_it_failed(impl, ctx):      # CC-091
    said = storage.get_version_copy(ctx)
    assert said["problem"] is None and said["folder"]


def test_about_says_version_build_date_and_where_things_are(impl, ctx, monkeypatch):   # CC-102
    monkeypatch.setenv("PYPHOTO_APP_VERSION", "3.0.0-rc.9")
    monkeypatch.setenv("PYPHOTO_BUILD_DATE", "2026-12-26T01:02:03Z")
    monkeypatch.setenv("PYPHOTO_LOG_FOLDER", "/logs/here")
    a = storage.get_about(ctx)
    assert a["version"] == "3.0.0-rc.9" and a["build_date"] == "2026-12-26" and a["log_folder"] == "/logs/here"
    assert a["database"] and a["system"] and a["settings_folder"]
    kinds = [d["kind"] for d in a["disks"]]
    assert "archive" in kinds and set(kinds) <= {"archive", "video", "prior_revision", "delete_vault", "backup"}
    assert kinds == sorted(kinds, key=["archive", "video", "prior_revision", "delete_vault", "backup"].index)
    for d in a["disks"]:
        assert d["there"] is False or d["location"]
    monkeypatch.delenv("PYPHOTO_APP_VERSION")
    monkeypatch.delenv("PYPHOTO_BUILD_DATE")
    monkeypatch.delenv("PYPHOTO_LOG_FOLDER")
    plain = storage.get_about(ctx)
    assert plain["version"] and plain["build_date"] is None and plain["log_folder"] is None
