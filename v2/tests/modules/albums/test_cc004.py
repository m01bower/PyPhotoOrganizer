"""CC-004 for C9: export settings change on a protected album (item 14), and Refresh filter albums
covers every filter album (item 25)."""
from __future__ import annotations

import core.albums.service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import runtime


def _code(call) -> ErrorCode | None:  # type: ignore[no-untyped-def]
    try:
        call()
    except ServiceError as e:
        return e.code
    return None


def test_export_settings_pass_a_protected_album(impl, ctx):
    albums.set_album_protected(ctx, 1, True)
    saved = albums.update_album(ctx, 1, {"export_enabled": True, "sync_deletions": True})
    assert saved["is_protected"]
    assert _code(lambda: albums.update_album(ctx, 1, {"name": "Renamed"})) is ErrorCode.CONFLICT
    assert _code(lambda: albums.update_album(ctx, 1, {"export_enabled": False, "name": "Renamed"})) \
        is ErrorCode.CONFLICT                                       # one other setting is enough to refuse


def test_refresh_filter_albums_takes_every_filter_album(impl, ctx, db):
    filters = [r[0] for r in db.query("SELECT id FROM Albums WHERE membership = 'filter'")]
    job_id = albums.start_refresh_filter_albums(ctx)
    assert runtime.jobs().wait(job_id) == "succeeded"
    assert runtime.jobs().get_job(ctx, job_id)["result"]["failed"] == []
    assert db.query_one(f"SELECT COUNT(*) FROM Albums WHERE last_refresh IS NOT NULL AND id IN "
                        f"({','.join('?' * len(filters))})", filters)[0] == len(filters)
    db.write(lambda c: c.execute("UPDATE Albums SET membership = 'hand_picked', filter_id = NULL, scope = NULL "
                                 "WHERE membership = 'filter'"))
    job_id = albums.start_refresh_filter_albums(ctx)                 # none left: finishes at once
    assert runtime.jobs().wait(job_id) == "succeeded"
    assert runtime.jobs().get_job(ctx, job_id)["result"]["changed"] == 0
