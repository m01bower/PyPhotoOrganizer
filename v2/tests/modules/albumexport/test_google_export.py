"""Google Photos target and sign-in against a fake Google and an in-memory keyring.
Secrets never reach a file or the database; no keyring means nothing is saved."""
from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import pytest

from core.albumexport import _google, _secrets
from core.albumexport import service as albumexport
from core.albums import service as albums
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.settings import service as settings
from core.shared import runtime


def _run(ctx, job_id):
    runtime.jobs().wait(job_id)
    return jobs.get_job(ctx, job_id)


def _sign_in(ctx):
    link = albumexport.create_google_sign_in(ctx)
    return albumexport.set_google_sign_in_code(ctx, link["state"], "good-code")


@pytest.fixture
def google(engine, ctx, keyring_and_google):
    settings.set_feature(ctx, "google_photos_export", True)
    return keyring_and_google


def test_feature_off_is_not_available(engine, ctx, keyring_and_google):
    for call in (lambda: albumexport.get_google_account(ctx), lambda: albumexport.create_google_sign_in(ctx),
                 lambda: albumexport.delete_google_sign_in(ctx),
                 lambda: albumexport.update_album_export(ctx, 2, {"target_type": "google_photos"})):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_AVAILABLE


def test_sign_in_keeps_tokens_only_in_the_keyring(google, ctx, engine):
    ring, _g = google
    account = _sign_in(ctx)
    assert account == {"signed_in": True, "email": "operator@example.com", "expires": account["expires"],
                       "needs_sign_in_again": False} and account["expires"]
    saved = json.loads(ring.store[(_secrets.SERVICE, _secrets.TOKENS)])
    assert saved["refresh_token"] == "refresh-1"
    for (table,) in engine.query("SELECT name FROM sqlite_master WHERE type = 'table'"):
        for row in engine.query(f"SELECT * FROM {table}"):
            assert "refresh-1" not in json.dumps([str(v) for v in row]), table
    assert albumexport.delete_google_sign_in(ctx)["signed_in"] is False
    assert ring.store == {}
    assert albumexport.delete_google_sign_in(ctx)["signed_in"] is False      # signing out twice is fine


def test_states_and_refused_codes(google, ctx):
    link = albumexport.create_google_sign_in(ctx)
    for state, code in (("unknown", "x"), (link["state"], "")):
        with pytest.raises(ServiceError) as e:
            albumexport.set_google_sign_in_code(ctx, state, code)
        assert e.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(ServiceError) as e:
        albumexport.set_google_sign_in_code(ctx, link["state"], "refused")
    assert e.value.code is ErrorCode.EXTERNAL_FAILED
    with pytest.raises(ServiceError) as e:                  # a state is used once
        albumexport.set_google_sign_in_code(ctx, link["state"], "good-code")
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_no_keyring_says_so_and_saves_nothing(engine, ctx, monkeypatch, tmp_path):
    settings.set_feature(ctx, "google_photos_export", True)

    def missing():
        raise _secrets._no_keyring("the keyring package is not installed")
    monkeypatch.setattr(_secrets, "_load", missing)
    with pytest.raises(ServiceError) as e:
        albumexport.create_google_sign_in(ctx)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED and "keyring" in e.value.message
    assert albumexport.get_google_account(ctx)["signed_in"] is False
    albumexport.update_album_export(ctx, 2, {"target_type": "google_photos"})
    with pytest.raises(ServiceError) as e:
        albumexport.start_refresh_export(ctx, 2)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED


def test_google_album_is_created_filled_and_kept_up_to_date(google, ctx):
    _ring, g = google
    _sign_in(ctx)
    e = albumexport.update_album_export(ctx, 2, {"target_type": "google_photos", "google_album_title": "Kitchen TV"})
    assert e["target_name"] == "Kitchen TV" and e["new"] == 6 and e["gone"] == 4   # the folder copies are elsewhere
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["state"] == "succeeded" and job["result"]["added"] == 6 and job["result"]["removed"] == 4
    assert len(g.names("Kitchen TV")) == 6
    albums.remove_from_album(ctx, 2, [3])
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["result"]["removed"] == 1 and len(g.names("Kitchen TV")) == 5
    _run(ctx, albumexport.start_rebuild_export(ctx, 2))
    assert len(g.names("Kitchen TV")) == 5 and len(g.albums) == 1


def test_one_failed_upload_is_listed_and_the_rest_go_on(google, ctx, engine):
    _ring, g = google
    _sign_in(ctx)
    albumexport.update_album_export(ctx, 2, {"target_type": "google_photos", "sync_deletions": False})
    g.fail_names = {engine.query_one("SELECT relative_path FROM UniquePhotos WHERE photo_id = 5")[0].rsplit("/", 1)[-1]}
    job = _run(ctx, albumexport.start_refresh_export(ctx, 2))
    assert job["result"]["added"] == 5 and [f["id"] for f in job["result"]["failed"]] == [5]
    assert albumexport.get_album_export(ctx, 2)["new"] == 1


def test_revoked_sign_in_asks_to_sign_in_again(google, ctx, tmp_path):
    ring, g = google
    _sign_in(ctx)
    saved = json.loads(ring.store[(_secrets.SERVICE, _secrets.TOKENS)])
    ring.store[(_secrets.SERVICE, _secrets.TOKENS)] = json.dumps({**saved, "access_expires": 0})
    g.refuse_refresh = True
    albumexport.update_album_export(ctx, 2, {"target_type": "google_photos"})
    albumexport.update_album_export(ctx, 1, {"enabled": True, "target_type": "folder", "folder": str(tmp_path / "f")})
    job = _run(ctx, albumexport.start_refresh_all_exports(ctx))
    assert job["state"] == "succeeded"
    assert [(f["id"], f["code"]) for f in job["result"]["failed"]] == [(2, "PRECONDITION_FAILED")]
    assert job["result"]["albums_done"] == [1]
    assert albumexport.get_album_export(ctx, 2)["exported_count"] == 4      # nothing touched when Google refused
    account = albumexport.get_google_account(ctx)
    assert account["needs_sign_in_again"] and not account["signed_in"]
    with pytest.raises(ServiceError) as e:
        albumexport.start_refresh_export(ctx, 2)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED and "again" in e.value.message
    assert _sign_in(ctx)["signed_in"] is True


def test_google_comes_back_to_the_engines_own_address(engine, ctx, keyring_and_google):
    # The real client builds the sign-in address; nothing here reaches Google (CC-005 item 7).
    ring, _g = keyring_and_google
    _google.use_client(None)
    settings.set_feature(ctx, "google_photos_export", True)
    ring.store[(_secrets.SERVICE, _secrets.CLIENT)] = json.dumps({"client_id": "id", "client_secret": "s"})
    with pytest.raises(ServiceError) as e:
        albumexport.create_google_sign_in(ctx)                 # nothing serves the engine yet
    assert e.value.code is ErrorCode.PRECONDITION_FAILED and e.value.details["needs"] == "engine_address"
    runtime.engine().address = "http://127.0.0.1:54321"
    query = parse_qs(urlparse(albumexport.create_google_sign_in(ctx)["auth_url"]).query)
    assert query["redirect_uri"] == ["http://127.0.0.1:54321/oauth/google"]
