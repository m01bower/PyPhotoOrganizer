"""C1's import job end to end on real files: steps 1 and 2 for real, steps 3 to 10 from stand-ins."""
from __future__ import annotations

import json
from typing import Any

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.imports import service as imports
from core.jobs import service as jobs
from core.shared import runtime


def _run(ctx, request: dict[str, Any]) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    job_id = imports.start_import(ctx, request)
    assert runtime.jobs().wait(job_id) == "succeeded", jobs.get_job(ctx, job_id)
    return jobs.get_job(ctx, job_id)


def _files(ctx, sid: str, **kw: Any) -> dict[str, dict[str, Any]]:  # type: ignore[no-untyped-def]
    return {f["file_name"] + "@" + f["original_folder"].rsplit("/", 1)[-1]: f
            for f in imports.list_import_files(ctx, sid, **kw)["items"]}


def _staging(db, sid: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return {r["source_path"]: r for r in db.query("SELECT * FROM ImportStaging WHERE session_id = ?", (sid,))}


def test_scan_and_read_a_camera_card(engine, source, card, ctx):
    imports.set_skipped_folder_names(ctx, ["@eaDir"])
    job = _run(ctx, {"sources": [{"root_id": source}]})
    assert job["type"] == "import" and job["errors"] == []
    [sid] = job["result"]["session_ids"]

    files = _files(ctx, sid)
    status = {k: f["status"] for k, f in files.items()}
    assert status == {
        "IMG_0001.jpg@2019-06-14 Beach day": "Staged", "IMG_0002.jpg@2019-06-14 Beach day": "Staged",
        "MVI_0003.mp4@2019-06-14 Beach day": "Staged", "IMG_0999.xmp@2019-06-14 Beach day": "Unpaired",
        "Thumbs.db@2019-06-14 Beach day": "Skipped", "IMG_0001.jpg@Backup": "Staged",
        "DSC_0100.jpg@Wedding": "Staged", "DSC_0101.jpg@Wedding": "Staged",
        "PXL_20190614_120000000.jpg@Google Photos": "Staged",            # no .DS_Store
        "@eaDir/@Canon card": "Skipped"}                           # a folder with photos passed over is named (CC-089)
    assert files["MVI_0003.mp4@2019-06-14 Beach day"]["media_kind"] == "video"
    assert files["Thumbs.db@2019-06-14 Beach day"]["media_kind"] is None
    assert files["IMG_0999.xmp@2019-06-14 Beach day"]["media_kind"] is None

    rows = _staging(engine, sid)
    media = [r for r in rows.values() if r["status"] == "Staged"]
    assert all(r["step"] == "read" and r["os_modified"] and r["file_size"] for r in media)
    assert all(r["step"] == "found" for r in rows.values() if r["status"] != "Staged")

    side = {(r["source_path"].rsplit("/", 1)[-1], r["file"]): r for r in engine.query(
        "SELECT x.*, s.original_filename AS file FROM Sidecars x JOIN ImportStaging s ON s.id = x.staging_id "
        "WHERE x.session_id = ?", (sid,))}
    assert side[("IMG_0001.xmp", "IMG_0001.jpg")]["link_strength"] == "locked"
    assert side[("PXL_20190614_120000000.jpg.json", "PXL_20190614_120000000.jpg")]["kind"] == "takeout_json"
    assert side[(".picasa.ini", "DSC_0100.jpg")]["link_strength"] == "locked"
    assert side[(".picasa.ini", "DSC_0101.jpg")]["link_strength"] == "probable"
    assert side[("IMG_0999.xmp", "IMG_0999.xmp")]["link_strength"] == "none"
    ini = (card / "Picasa" / "Wedding" / ".picasa.ini").read_bytes()
    assert side[(".picasa.ini", "DSC_0100.jpg")]["content"] == ini            # byte for byte

    def evidence(name: str, folder: str) -> list[Any]:
        sid_row = rows[str(card / folder / name)]
        return engine.query("SELECT * FROM MetadataEvidence WHERE staging_id = ?", (sid_row["id"],))
    one = evidence("IMG_0001.jpg", "2019-06-14 Beach day")
    tags = {(e["origin"], e["tag_group"], e["tag_name"]): e["value"] for e in one}
    assert tags[("file", "ExifIFD", "DateTimeOriginal")] == "2019:06:14 10:00:00"
    assert tags[("file", "IFD0", "Make")] == "Canon"
    assert tags[("sidecar", "XMP-xmp", "Rating")] == "4"
    assert tags[("filename", None, "FileName")] == "IMG_0001.jpg"
    assert tags[("folder", None, "Directory")] == str(card / "2019-06-14 Beach day")
    assert ("os", None, "FileModifyDate") in tags
    assert not any(g in ("System", "ExifTool") for _, g, _ in tags)
    takeout = {(e["tag_group"], e["tag_name"]): e["value"]
               for e in evidence("PXL_20190614_120000000.jpg", "Takeout/Google Photos") if e["origin"] == "sidecar"}
    assert takeout[("JSON", "PhotoTakenTimeTimestamp")] == "1560506400" and takeout[("JSON", "Favorited")] == "true"
    picasa = {(e["tag_group"], e["tag_name"]): e["value"]
              for e in evidence("DSC_0100.jpg", "Picasa/Wedding") if e["origin"] == "sidecar"}
    assert picasa[("Picasa", "star")] == "yes" and picasa[("Picasa-Folder", "name")] == "Anna and Tom"

    clues = {(c["clue_type"], c["value"]) for c in imports.list_event_clues(ctx, session_id=sid)["items"]}
    assert {("folder_word", "Beach day"), ("folder_word", "Canon card"), ("keyword", "Beach"),
            ("keyword", "Family"), ("picasa_event", "Anna and Tom"), ("picasa_event", "Events.Wedding")} <= clues
    assert not any(t == "folder_word" and v.isdigit() for t, v in clues)

    s = imports.get_import_session(ctx, sid)
    assert s["state"] == "finished" and s["source_root_id"] == source and s["source_name"] == "Canon card"
    assert s["speed"] == "normal" and s["originals"] == "copy" and s["finished"]
    t = s["totals"]
    assert (t["found"], t["skipped"], t["unpaired"], t["failed"]) == (9, 1, 1, 0)
    assert t["favourites_found"] == 2                       # Picasa star, Takeout favorited
    assert not s["safe_to_delete_originals"]               # the stand-in steps leave the photos Staged
    assert job["result"]["totals"][sid]["found"] == 9
    assert imports.list_import_sources(ctx)["items"][0]["last_imported"] == s["started"]


def test_skip_videos_and_subfolders(engine, source, ctx):
    job = _run(ctx, {"sources": [{"root_id": source}], "skip_videos": True, "include_subfolders": False,
                     "originals": "move", "speed": "background"})
    [sid] = job["result"]["session_ids"]
    assert {(f["status"], f["file_name"][-1]) for f in imports.list_import_files(ctx, sid)["items"]} == {("Skipped", "/")}
    # nothing at the top of the card; the folders with photos that were passed over are named
    s = imports.get_import_session(ctx, sid)
    assert s["originals"] == "move" and s["speed"] == "background"
    job = _run(ctx, {"sources": [{"root_id": source}], "skip_videos": True, "skip_folder_names": ["@eaDir"]})
    [sid] = job["result"]["session_ids"]
    video = imports.list_import_files(ctx, sid, text="mvi_0003")["items"]
    assert [(f["status"], f["media_kind"]) for f in video] == [("Skipped", "video")]


def test_preview_counts_without_reading(engine, source, ctx):
    request = {"sources": [{"root_id": source}], "skip_folder_names": ["@eaDir"]}
    p = imports.preview_import(ctx, request)
    [one] = p["sources"]
    assert (one["photos"], one["videos"], one["unpaired_sidecars"], one["skipped"]) == (6, 1, 1, 1)
    assert one["sidecars"] == 4 and one["new_album"] is None and not one["make_album"]   # off until chosen (CC-064)
    assert one["album_name"] == "Canon card" and one["album_folders"] > 0
    ticked = imports.preview_import(ctx, {**request, "sources": [{"root_id": source, "make_album": True}]})
    assert ticked["sources"][0]["new_album"] == "Canon card" and ticked["sources"][0]["make_album"]
    assert p["to_import"] == p["straight_to_archive"] == 7 and p["already_imported"] == 0
    assert engine.query_one("SELECT COUNT(*) FROM ImportStaging")[0] == 0
    assert imports.list_import_sources(ctx)["items"][0]["new_photo_count"] == 6   # @eaDir is skipped by default


def _code(fn, *args, **kw):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def test_start_import_refuses(engine, source, card, ctx, tmp_path, monkeypatch):
    ok = {"sources": [{"root_id": source}]}
    assert _code(imports.start_import, ctx, {**ok, "extra": 1}) is ErrorCode.INVALID_INPUT
    assert _code(imports.start_import, ctx, {**ok, "min_file_size": -1}) is ErrorCode.INVALID_INPUT
    assert _code(imports.start_import, ctx, {**ok, "speed": "overnight"}) is ErrorCode.INVALID_INPUT
    assert _code(imports.start_import, ctx, {"sources": [{"root_id": source, "review_first": True}]}) \
        is ErrorCode.NOT_AVAILABLE
    assert _code(imports.add_import_source, ctx, str(tmp_path / "archive")) is ErrorCode.CONFLICT
    assert _code(imports.add_import_source, ctx, str(card / "Backup")) is ErrorCode.CONFLICT  # inside the card
    (tmp_path / "usb").mkdir()
    usb = imports.add_import_source(ctx, str(tmp_path / "usb"), kind="phone")
    assert usb["kind"] == "phone" and usb["name"] == "usb"
    (tmp_path / "usb").rmdir()
    assert not imports.list_import_sources(ctx)["items"][1]["is_reachable"]
    assert _code(imports.start_import, ctx, {"sources": [{"root_id": usb["root_id"]}]}) \
        is ErrorCode.PRECONDITION_FAILED
    with monkeypatch.context() as m:
        m.setattr("core.shared.exiftool.available", lambda: False)
        assert _code(imports.preview_import, ctx, ok) is ErrorCode.PRECONDITION_FAILED
    engine.write(lambda c: c.execute("UPDATE StorageRoots SET status = 'retired' WHERE kind = 'archive'"))
    assert _code(imports.start_import, ctx, ok) is ErrorCode.PRECONDITION_FAILED            # no archive disk
    engine.write(lambda c: c.execute("UPDATE StorageRoots SET status = 'active' WHERE kind = 'archive'"))
    engine.write(lambda c: c.execute("INSERT INTO Jobs (type, state, user_id, source, request_id, "
                                     "created_timestamp) VALUES ('import', 'paused', 1, 'test', 'r', 'now')"))
    assert _code(imports.start_import, ctx, ok) is ErrorCode.CONFLICT


def test_sources_settings_are_audited(engine, source, ctx):
    changes = engine.query("SELECT target_type, field FROM ChangeLog")
    assert ("storage_root", "import_source") in [tuple(c) for c in changes]
    imports.set_import_speed(ctx, "full")
    imports.set_import_speed(ctx, "full")                                     # not a change
    assert engine.query_one("SELECT COUNT(*) FROM ChangeLog WHERE target_id = 'import_speed'")[0] == 1
    assert imports.get_import_settings(ctx)["import_speed"] == "full"
    imports.remove_import_source(ctx, source)
    assert imports.list_import_sources(ctx)["items"] == []
    assert engine.query_one("SELECT status FROM StorageRoots WHERE id = ?", (source,))[0] == "retired"


def test_files_get_their_place_in_the_source_root(engine, source, card, ctx):
    """The architect's ruling: ImportStaging gains source_root_id and source_relative_path."""
    if "source_relative_path" not in {r[1] for r in engine.query("PRAGMA table_info(ImportStaging)")}:
        engine.write(lambda c: c.execute("ALTER TABLE ImportStaging ADD COLUMN source_root_id INTEGER "
                                         "REFERENCES StorageRoots(id)"))
        engine.write(lambda c: c.execute("ALTER TABLE ImportStaging ADD COLUMN source_relative_path TEXT"))
    job = _run(ctx, {"sources": [{"root_id": source}], "skip_folder_names": ["@eaDir"]})
    [sid] = job["result"]["session_ids"]
    rows = engine.query("SELECT source_root_id, source_relative_path, step, status FROM ImportStaging "
                        "WHERE session_id = ?", (sid,))
    assert {r["source_root_id"] for r in rows} == {source}
    assert "2019-06-14 Beach day/IMG_0001.jpg" in {r["source_relative_path"] for r in rows}
    assert all(r["step"] == "read" for r in rows if r["status"] == "Staged")


def test_make_album_choice_goes_into_the_session_and_is_remembered(engine, source, ctx):    # CC-064
    job = _run(ctx, {"sources": [{"root_id": source}]})
    [sid] = job["result"]["session_ids"]
    notes = json.loads(engine.query_one("SELECT notes FROM ImportSession WHERE session_id = ?", (sid,))[0])
    assert notes["make_album"] is False
    assert imports.list_import_sources(ctx)["items"][0]["make_album"] is False
    job = _run(ctx, {"sources": [{"root_id": source, "make_album": True}]})
    [sid] = job["result"]["session_ids"]
    notes = json.loads(engine.query_one("SELECT notes FROM ImportSession WHERE session_id = ?", (sid,))[0])
    assert notes["make_album"] is True
    assert imports.list_import_sources(ctx)["items"][0]["make_album"] is True
    assert engine.query_one("SELECT enable_sub_albums FROM SourceDirectories")[0] == 1
    assert imports.preview_import(ctx, {"sources": [{"root_id": source}]})["sources"][0]["make_album"] is True
