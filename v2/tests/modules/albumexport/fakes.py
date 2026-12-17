"""Test doubles for L1: an in-memory keyring and a fake Google Photos. Nothing here reaches Google
or the machine's own keyring."""
from __future__ import annotations

import base64
import itertools
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core.albumexport import _google, _secrets


class FakeKeyring:
    """The three backend calls the module makes, kept in memory."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, name: str) -> str | None:
        return self.store.get((service, name))

    def set_password(self, service: str, name: str, value: str) -> None:
        self.store[(service, name)] = value

    def delete_password(self, service: str, name: str) -> None:
        del self.store[(service, name)]


def _id_token(email: str) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).rstrip(b"=").decode()
    return f"head.{body}.sig"


class FakeGoogle:
    """Google's side: codes it accepts, albums the app made, photos in them."""

    def __init__(self) -> None:
        self.albums: dict[str, dict[str, Any]] = {}          # id -> {"title", "items": {media_id: (name, bytes)}}
        self.refuse_code = "refused"
        self.refuse_refresh = False
        self.fail_names: set[str] = set()                    # add_photo fails for these file names
        self.calls: list[str] = []
        self.fail_list = False                               # list_album_items fails (an old sign-in's scopes)
        self._ids = itertools.count(1)

    def sign_in_url(self, state: str, challenge: str) -> str:
        return f"https://accounts.example.test/auth?state={state}&code_challenge={challenge}"

    def exchange_code(self, code: str, verifier: str) -> dict[str, Any]:
        self.calls.append("exchange")
        if code == self.refuse_code:
            raise _google.GoogleRefused("400: invalid_grant")
        return {"access_token": "access-1", "expires_in": 3600, "refresh_token": "refresh-1",
                "refresh_token_expires_in": 604800, "id_token": _id_token("operator@example.com")}

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        self.calls.append("refresh")
        if self.refuse_refresh:
            raise _google.GoogleRefused("400: invalid_grant")
        return {"access_token": f"access-{next(self._ids)}", "expires_in": 3600}

    def find_or_create_album(self, access: str, title: str) -> str:
        for aid, a in self.albums.items():
            if a["title"] == title:
                return aid
        aid = f"g{next(self._ids)}"
        self.albums[aid] = {"title": title, "items": {}}
        return aid

    def add_photo(self, access: str, album_id: str, path: Path, file_name: str) -> str:
        if file_name in self.fail_names:
            raise _google.GoogleFailed("500: backend error")
        media = f"m{next(self._ids)}"
        self.albums[album_id]["items"][media] = (file_name, path.read_bytes())
        return media

    def remove_photos(self, access: str, album_id: str, media_ids: list[str]) -> None:
        for m in media_ids:
            self.albums[album_id]["items"].pop(m, None)

    def list_album_items(self, access: str, album_id: str) -> set[str]:
        self.calls.append("list")
        if self.fail_list:
            raise _google.GoogleFailed("403: insufficient scope")
        return set(self.albums[album_id]["items"])

    def names(self, title: str) -> list[str]:
        return sorted(n for a in self.albums.values() if a["title"] == title for n, _ in a["items"].values())


@pytest.fixture
def keyring_and_google(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[FakeKeyring, FakeGoogle]]:
    ring, google = FakeKeyring(), FakeGoogle()
    monkeypatch.setattr(_secrets, "_load", lambda: ring)
    _google.use_client(google)
    yield ring, google
    _google.use_client(None)
