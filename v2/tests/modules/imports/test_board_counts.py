"""CC-008: what the Import window's boards show, from the real imports code."""
from __future__ import annotations

from core.imports import service as imports
from core.jobs import service as jobs
from core.shared import runtime
from tests.photo_factory import make_photo


def test_preview_counts_album_folders_and_bytes(engine, source, card, ctx):
    p = imports.preview_import(ctx, {"sources": [{"root_id": source}], "skip_folder_names": ["@eaDir"]})
    [one] = p["sources"]
    # Folders holding new photos, and those between them and the card: the album's sub-albums.
    assert one["album_folders"] == 6       # Beach day, Backup, Takeout, Takeout/Google Photos, Picasa, Picasa/Wedding
    media = [f for f in card.rglob("*") if f.suffix.lower() in (".jpg", ".mp4") and "@eaDir" not in f.parts]
    assert one["bytes"] == sum(f.stat().st_size for f in media) == p["bytes"]


def test_files_say_where_they_went_and_totals_count_doubtful_dates(engine, source, ctx):
    job_id = imports.start_import(ctx, {"sources": [{"root_id": source}], "skip_folder_names": ["@eaDir"]})
    assert runtime.jobs().wait(job_id) == "succeeded"
    [sid] = jobs.get_job(ctx, job_id)["result"]["session_ids"]
    files = imports.list_import_files(ctx, sid)["items"]
    for f in files:
        if f["status"] in ("Approved", "Archived") and f["is_kept"]:
            assert f["went_to"] and not f["went_to"].startswith("/")
        elif f["status"] in ("Skipped", "Unpaired", "Filtered", "NotKept"):
            assert f["went_to"] is None
    # What Needs review lists for this import, the quick looks (Level 2) too (CC-088).
    waiting = runtime.db().query_one(
        "SELECT COUNT(*) FROM UnreliableDates u JOIN ImportStaging s ON s.photo_id = u.photo_id AND s.is_kept = 1 "
        "WHERE s.session_id = ? AND u.review_status = 'Pending'", (sid,))[0]
    totals = imports.get_import_session(ctx, sid)["totals"]
    assert totals["dates_to_check"] == waiting and totals["dates_to_check_waiting"] == 0


def test_a_scan_skips_the_default_folders(engine, tmp_path, ctx):
    assert imports.get_import_settings(ctx)["skipped_folder_names"] == list(imports.DEFAULT_SKIPPED_FOLDERS)
    root = tmp_path / "Old drive"
    make_photo(root / "Holiday" / "IMG_0001.jpg")
    make_photo(root / ".git" / "IMG_0002.jpg")
    make_photo(root / "Thumbnails" / "IMG_0003.jpg")
    make_photo(root / "Backup 2019" / "IMG_0004.jpg")     # Backup* matches by pattern
    rid = imports.add_import_source(ctx, str(root), name="Old drive", kind="folder")["root_id"]
    [one] = imports.preview_import(ctx, {"sources": [{"root_id": rid}]})["sources"]
    assert one["photos"] == 1
    # Once the operator edits the list, the edit stands, even an empty one.
    assert imports.set_skipped_folder_names(ctx, []) == []
    assert imports.get_import_settings(ctx)["skipped_folder_names"] == []
    [one] = imports.preview_import(ctx, {"sources": [{"root_id": rid}]})["sources"]
    assert one["photos"] == 3                            # .git stays hidden: folders starting with a dot never count
