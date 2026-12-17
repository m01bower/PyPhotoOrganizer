"""CC-008: what the Import window's boards show, from the real imports code."""
from __future__ import annotations

from core.imports import service as imports
from core.jobs import service as jobs
from core.shared import runtime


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
    doubtful = runtime.db().query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND is_kept = 1 "
                                      "AND date_level >= 3", (sid,))[0]
    assert imports.get_import_session(ctx, sid)["totals"]["dates_to_check"] == doubtful
