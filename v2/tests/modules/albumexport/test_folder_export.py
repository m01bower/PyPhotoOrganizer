"""Folder and Meural targets for real: copies in temp folders, only the album's own files touched,
the archive never written. Album 2 (Tuscany 2019, photos 1-6) starts exported to root 15
("Frame SD card") with copies of photos 1-4; album 1 (Trips) holds albums 2 and 3."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from core.albumexport import service as albumexport
from core.albums import service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.shared import runtime, storage


def _run(ctx, job_id):
    runtime.jobs().wait(job_id)
    return jobs.get_job(ctx, job_id)


def _files(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def _frame(db) -> Path:
    return storage.root_location(db, 15)


def _archive(db) -> Path:
    return storage.root_location(db, 1)


def _name(db, photo_id: int) -> str:
    row = db.query_one("SELECT relative_path FROM UniquePhotos WHERE photo_id = ? ORDER BY rowid DESC", (photo_id,))
    return row[0].rsplit("/", 1)[-1]


def test_refresh_copies_new_members_and_never_writes_the_archive(engine, ctx):
    db = engine
    archive_before = _files(_archive(db))
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["state"] == "succeeded", job
    assert job["result"]["added"] == 2 and job["result"]["failed"] == []
    frame = _files(_frame(db))
    assert {_name(db, p) for p in range(1, 7)} <= set(frame)
    assert frame[_name(db, 6)] == hashlib.sha256((_archive(db) / db.query_one(
        "SELECT relative_path FROM UniquePhotos WHERE photo_id = 6")[0]).read_bytes()).hexdigest()
    assert _files(_archive(db)) == archive_before
    e = albumexport.get_album_export(ctx, 2)
    assert (e["new"], e["changed"], e["gone"], e["exported_count"]) == (0, 0, 0, 6)
    audit = db.query("SELECT new_value FROM ChangeLog WHERE target_type = 'album' AND field = 'export_copy'")
    assert len(audit) == 2 and all(json.loads(r[0])["copy"] for r in audit)


def test_files_the_album_did_not_make_are_left_alone(engine, ctx):
    db = engine
    frame = _frame(db)
    (frame / "notes.txt").write_text("mine")
    clash = _name(db, 5)
    (frame / clash).write_bytes(b"someone else's photo")
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert (frame / clash).read_bytes() == b"someone else's photo"
    stem, ext = clash.rsplit(".", 1)
    assert (frame / f"{stem}_1.{ext}").exists()
    _run(ctx, albumexport.start_rebuild_export(ctx, 2))
    assert (frame / "notes.txt").read_text() == "mine"
    assert (frame / clash).read_bytes() == b"someone else's photo"
    assert albumexport.get_album_export(ctx, 2)["exported_count"] == 6


def test_copies_already_there_are_recorded_not_copied_again(engine, ctx):
    # Version 1 made these copies; after a migration the album has no record of them (CC-005 item 5).
    db, frame = engine, _frame(engine)
    for pid in (5, 6):
        src = _archive(db) / db.query_one("SELECT relative_path FROM UniquePhotos WHERE photo_id = ?", (pid,))[0]
        (frame / _name(db, pid)).write_bytes(src.read_bytes())
    before = {p.name: p.stat().st_mtime_ns for p in frame.iterdir()}
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["state"] == "succeeded", job
    assert (job["result"]["added"], job["result"]["recognised"], job["result"]["changed"]) == (0, 2, 2)
    assert {p.name: p.stat().st_mtime_ns for p in frame.iterdir()} == before          # nothing written
    rows = db.query("SELECT relative_path FROM FileLocations WHERE location_type LIKE 'album_export:2:%'")
    assert {_name(db, 5), _name(db, 6)} <= {r[0] for r in rows}
    assert albumexport.get_album_export(ctx, 2)["exported_count"] == 6
    albums.remove_from_album(ctx, 2, [6])                       # now the album's own: sync deletions removes it
    albumexport.update_album_export(ctx, 2, {"sync_deletions": True})
    assert _run(ctx, albumexport.start_refresh_export(ctx, 2))["result"]["removed"] == 1
    assert not (frame / _name(db, 6)).exists()


def test_a_same_name_file_of_another_size_is_not_taken_for_a_copy(engine, ctx):
    db, frame = engine, _frame(engine)
    (frame / _name(db, 5)).write_bytes(b"x")
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert (job["result"]["added"], job["result"]["recognised"]) == (2, 0)
    assert (frame / _name(db, 5)).read_bytes() == b"x"


def test_member_that_left_is_removed_only_with_sync_deletions(engine, ctx):
    db = engine
    gone = _frame(db) / _name(db, 1)
    albums.remove_from_album(ctx, 2, [1])
    e = albumexport.get_album_export(ctx, 2)
    assert e["gone"] == 1
    albumexport.update_album_export(ctx, 2, {"sync_deletions": False})
    assert albumexport.preview_refresh_export(ctx, 2)["remove"] == 0
    _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert gone.exists()
    albumexport.update_album_export(ctx, 2, {"sync_deletions": True})
    plan = albumexport.preview_refresh_export(ctx, 2)
    assert (plan["add"], plan["replace"], plan["remove"], plan["missing"], plan["extra_files"]) == (0, 0, 1, 0, [])
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["result"]["removed"] == 1 and not gone.exists()


def test_revised_photo_is_replaced_in_place(engine, ctx):
    db = engine
    old = db.query_one("SELECT * FROM UniquePhotos WHERE photo_id = 2")
    new_rel = old["relative_path"].rsplit(".", 1)[0] + "_r.jpg"
    data = (_archive(db) / old["relative_path"]).read_bytes() + b"revised"
    (_archive(db) / new_rel).write_bytes(data)
    new_hash = hashlib.sha256(data).hexdigest()
    cols = [k for k in old.keys() if k not in ("file_hash", "relative_path", "revised_photo", "revision_reason")]
    db.write(lambda c: c.execute(
        f"INSERT INTO UniquePhotos (file_hash, relative_path, revised_photo, revision_reason, {', '.join(cols)}) "
        f"VALUES (?, ?, ?, 'rotation', {', '.join('?' * len(cols))})",
        (new_hash, new_rel, old["file_hash"], *[old[k] for k in cols])))
    assert albumexport.get_album_export(ctx, 2)["changed"] == 1
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["result"]["replaced"] == 1
    assert (_frame(db) / old["relative_path"].rsplit("/", 1)[-1]).read_bytes() == data   # same name, new bytes
    assert albumexport.get_album_export(ctx, 2)["changed"] == 0


def test_template_names_take_effect_at_rebuild(engine, ctx):
    db = engine
    albumexport.update_album_export(ctx, 2, {"copy_name_mode": "template", "copy_name_template": "Tuscany {order:04d}"})
    preview = albumexport.preview_copy_names(ctx, 2, "template", "Tuscany {order:04d}")
    assert [c["copy_name"].rsplit(".", 1)[0] for c in preview["sample"]][:2] == ["Tuscany 0001", "Tuscany 0002"]
    assert albumexport.preview_copy_names(ctx, 2, "template", "Tuscany {year}")["clashes"] == 5
    _run(ctx, albumexport.start_refresh_export(ctx, 2))        # the old copies keep their archive names
    assert (_frame(db) / _name(db, 1)).exists()
    _run(ctx, albumexport.start_rebuild_export(ctx, 2))
    names = sorted(_files(_frame(db)))
    assert names[0].startswith("Tuscany 0001") and len(names) == 6 and not (_frame(db) / _name(db, 1)).exists()
    with pytest.raises(ServiceError) as e:
        albumexport.update_album_export(ctx, 2, {"copy_name_template": "{year:04d}"})
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_keep_the_tree_and_meural_layouts(engine, ctx, tmp_path):
    out = tmp_path / "Trips out"
    albumexport.update_album_export(ctx, 1, {"enabled": True, "target_type": "folder", "folder": str(out),
                                             "shape": "tree"})
    job = _run(ctx, albumexport.start_refresh_export(ctx, 1))
    assert job["state"] == "succeeded" and job["result"]["failed"] == []
    folders = {p.split("/")[0] for p in _files(out)}
    assert "Tuscany 2019" in folders
    card = tmp_path / "Meural card"
    albumexport.update_album_export(ctx, 1, {"target_type": "meural", "folder": str(card)})
    assert albumexport.get_album_export(ctx, 1)["gone"] == albumexport.get_album_export(ctx, 1)["exported_count"]
    _run(ctx, albumexport.start_rebuild_export(ctx, 1))
    assert _files(out) == {}                                  # Rebuild removes the copies at the old target too
    assert {p.split("/")[0] for p in _files(card)} <= {"meural1", "meural2", "meural3", "meural4"}
    assert "meural2" in {p.split("/")[0] for p in _files(card)}
    albumexport.update_album_export(ctx, 1, {"shape": "one_folder"})
    _run(ctx, albumexport.start_rebuild_export(ctx, 1))
    assert {p.split("/")[0] for p in _files(card)} == {"meural1"}


def test_folder_checks_and_roots(engine, ctx, tmp_path):
    db = engine
    with pytest.raises(ServiceError) as e:
        albumexport.update_album_export(ctx, 4, {"enabled": True, "target_type": "folder",
                                                 "folder": str(_archive(db) / "2019")})
    assert e.value.code is ErrorCode.INVALID_INPUT                 # never into the archive
    with pytest.raises(ServiceError) as e:
        albumexport.update_album_export(ctx, 4, {"enabled": True, "target_type": "folder",
                                                 "folder": str(tmp_path / "no" / "such" / "place")})
    assert e.value.code is ErrorCode.EXTERNAL_FAILED
    with pytest.raises(ServiceError) as e:
        albumexport.update_album_export(ctx, 4, {"enabled": True, "target_type": "folder"})
    assert e.value.code is ErrorCode.INVALID_INPUT
    a = albumexport.update_album_export(ctx, 4, {"enabled": True, "target_type": "folder", "folder": str(_frame(db))})
    assert a["target_name"] == "Frame SD card" and str(tmp_path) not in json.dumps(a)
    assert db.query_one("SELECT COUNT(*) FROM StorageRoots WHERE kind = 'album'")[0] == 1   # root 15 reused
    with pytest.raises(ServiceError) as e:
        albumexport.update_album_export(ctx, 4, {"enabled": "yes"})  # type: ignore[typeddict-item]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_root_not_located_here_and_running_album_are_refused(engine, ctx):
    db = engine
    db.write(lambda c: c.execute(
        "INSERT INTO Jobs (type, state, params, priority, user_id, source, request_id, created_timestamp) "
        "VALUES ('export_album', 'running', ?, 'low', 1, 'test', 'r', '2026-12-16T00:00:00Z')",
        (json.dumps({"album_ids": [2], "rebuild": False}),)))
    with pytest.raises(ServiceError) as e:
        albumexport.start_rebuild_export(ctx, 2)
    assert e.value.code is ErrorCode.CONFLICT
    db.write(lambda c: c.execute("DELETE FROM RootLocations WHERE root_id = 15"))
    with pytest.raises(ServiceError) as e:
        albumexport.start_refresh_export(ctx, 2)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED


def test_refresh_all_and_list_in_tree_order(engine, ctx, tmp_path):
    albumexport.update_album_export(ctx, 1, {"enabled": True, "target_type": "folder", "folder": str(tmp_path / "t")})
    page = albumexport.list_exported_albums(ctx, page_size=1)
    assert [a["album_id"] for a in page["items"]] == [1] and page["next_cursor"]
    assert [a["album_id"] for a in albumexport.list_exported_albums(ctx, page["next_cursor"])["items"]] == [2]
    job = _run(ctx, albumexport.start_refresh_all_exports(ctx))
    assert job["state"] == "succeeded" and sorted(job["result"]["albums_done"]) == [1, 2]
    assert albumexport.get_album_export(ctx, 1)["new"] == 0
