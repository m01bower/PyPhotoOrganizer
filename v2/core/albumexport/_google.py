"""Google Photos: the sign-in, its tokens and the small client the export talks through
(Spec 3, Export targets).

What: begin and finish the OAuth sign-in (with PKCE), keep the tokens in the
system keyring only, hand out a fresh access token, and the GoogleClient
interface with the one real client (HTTPS to Google, standard library only).
Why: the app never sees the password, and the rest of the module never
talks to Google except through GoogleClient, so tests use a fake and never
reach Google.
Outcome: account() says whether the app is signed in; access_token() gives a
working token or PRECONDITION_FAILED when the sign-in was revoked or has
expired (the operator is asked to sign in again, never a silent failure).

The app's Google registration (client ID and secret, made once by the
operator in Google Cloud) is itself a secret, kept in the keyring under
google_photos_client; until it is there, signing in is PRECONDITION_FAILED.
Google sends the operator back to the engine's own /oauth/google on the port
it listens on (runtime.engine().address, set by `python -m api`, CC-005 item 7).
"""
from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.albumexport import _secrets
from core.shared import runtime

SCOPES = ("openid", "email", "https://www.googleapis.com/auth/photoslibrary.appendonly",
          "https://www.googleapis.com/auth/photoslibrary.edit.appcreateddata",
          "https://www.googleapis.com/auth/photoslibrary.readonly.appcreateddata")
RETURN_PATH = "/oauth/google"
"""Where Google sends the operator back: the web layer serves it on the engine's own address (CC-005 item 7)."""
SIGN_IN_MINUTES = 10


class GoogleRefused(Exception):
    """Google said no to the sign-in: a refused code, a revoked or expired refresh token."""


class GoogleFailed(Exception):
    """Google could not be reached or failed on a request."""


class GoogleClient(Protocol):
    """Everything the module asks of Google. Tokens are dicts as Google's token endpoint returns them."""

    def sign_in_url(self, state: str, challenge: str) -> str: ...
    def exchange_code(self, code: str, verifier: str) -> dict[str, Any]: ...
    def refresh(self, refresh_token: str) -> dict[str, Any]: ...
    def find_or_create_album(self, access: str, title: str) -> str: ...
    def add_photo(self, access: str, album_id: str, path: Path, file_name: str) -> str: ...
    def remove_photos(self, access: str, album_id: str, media_ids: list[str]) -> None: ...
    def list_album_items(self, access: str, album_id: str) -> set[str]: ...


# --- the real client ----------------------------------------------------------------------------

class HttpsGoogleClient:
    """Google's OAuth and Photos Library endpoints over HTTPS. Not used by the tests."""

    AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN = "https://oauth2.googleapis.com/token"
    API = "https://photoslibrary.googleapis.com/v1"

    def __init__(self, client_id: str, client_secret: str, redirect_uri: str):
        self.client_id, self.client_secret, self.redirect_uri = client_id, client_secret, redirect_uri

    def sign_in_url(self, state: str, challenge: str) -> str:
        return self.AUTH + "?" + urllib.parse.urlencode({
            "client_id": self.client_id, "redirect_uri": self.redirect_uri, "response_type": "code",
            "scope": " ".join(SCOPES), "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"})

    def exchange_code(self, code: str, verifier: str) -> dict[str, Any]:
        return self._token({"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                            "redirect_uri": self.redirect_uri})

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def find_or_create_album(self, access: str, title: str) -> str:
        page = ""
        while True:
            query = {"pageSize": "50", "excludeNonAppCreatedData": "true", **({"pageToken": page} if page else {})}
            got = self._call(access, "GET", "/albums?" + urllib.parse.urlencode(query))
            for album in got.get("albums", []):
                if album.get("title") == title:
                    return str(album["id"])
            page = got.get("nextPageToken", "")
            if not page:
                break
        return str(self._call(access, "POST", "/albums", {"album": {"title": title}})["id"])

    def add_photo(self, access: str, album_id: str, path: Path, file_name: str) -> str:
        mime = mimetypes.guess_type(file_name)[0] or "application/octet-stream"
        req = urllib.request.Request(self.API + "/uploads", data=path.read_bytes(), method="POST", headers={
            "Authorization": f"Bearer {access}", "Content-Type": "application/octet-stream",
            "X-Goog-Upload-Content-Type": mime, "X-Goog-Upload-Protocol": "raw"})
        upload_token = self._send(req).decode("utf-8")
        got = self._call(access, "POST", "/mediaItems:batchCreate", {"albumId": album_id, "newMediaItems": [
            {"simpleMediaItem": {"uploadToken": upload_token, "fileName": file_name}}]})
        result = got["newMediaItemResults"][0]
        if "mediaItem" not in result:
            raise GoogleFailed(result.get("status", {}).get("message", "Google did not keep the photo"))
        return str(result["mediaItem"]["id"])

    def remove_photos(self, access: str, album_id: str, media_ids: list[str]) -> None:
        for start in range(0, len(media_ids), 50):
            self._call(access, "POST", f"/albums/{album_id}:batchRemoveMediaItems",
                       {"mediaItemIds": media_ids[start:start + 50]})

    def list_album_items(self, access: str, album_id: str) -> set[str]:
        """The media items of an app-made album the app can see: Google shows the app only those it added."""
        out: set[str] = set()
        page = ""
        while True:
            got = self._call(access, "POST", "/mediaItems:search",
                             {"albumId": album_id, "pageSize": 100, **({"pageToken": page} if page else {})})
            out |= {str(m["id"]) for m in got.get("mediaItems", [])}
            page = got.get("nextPageToken", "")
            if not page:
                return out

    def _token(self, form: dict[str, str]) -> dict[str, Any]:
        data = urllib.parse.urlencode({**form, "client_id": self.client_id,
                                       "client_secret": self.client_secret}).encode()
        req = urllib.request.Request(self.TOKEN, data=data, method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        return dict(json.loads(self._send(req, refused_on=(400, 401))))

    def _call(self, access: str, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        req = urllib.request.Request(self.API + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json"})
        return dict(json.loads(self._send(req) or b"{}"))

    @staticmethod
    def _send(req: urllib.request.Request, refused_on: tuple[int, ...] = (401,)) -> bytes:
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed https addresses
                return bytes(resp.read())
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")[:300]
            raise (GoogleRefused if exc.code in refused_on else GoogleFailed)(f"{exc.code}: {text}") from None
        except (urllib.error.URLError, OSError) as exc:
            raise GoogleFailed(str(exc)) from None


# --- which client ------------------------------------------------------------------------------

_client_override: GoogleClient | None = None


def use_client(client: GoogleClient | None) -> None:
    """Tests (and nothing else) put a fake client here; None goes back to the real one."""
    global _client_override
    _client_override = client


def client() -> GoogleClient:
    if _client_override is not None:
        return _client_override
    reg = _secrets.get(_secrets.CLIENT)
    if not reg or not reg.get("client_id") or not reg.get("client_secret"):
        raise ServiceError(ErrorCode.PRECONDITION_FAILED,
                           "the app is not registered with Google yet: put its client ID and secret in the keyring",
                           {"needs": "google_registration"})
    return HttpsGoogleClient(reg["client_id"], reg["client_secret"], return_address())


def return_address() -> str:
    """The engine's own /oauth/google on the port it listens on. PRECONDITION_FAILED when no web
    address serves this engine (Google could not send the operator back)."""
    address = runtime.engine().address
    if not address:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED,
                           "signing in to Google needs the app's own web address: start the engine with python -m api",
                           {"needs": "engine_address"})
    return address.rstrip("/") + RETURN_PATH


# --- sign-in and tokens --------------------------------------------------------------------------

_pending: dict[str, tuple[str, float]] = {}      # state -> (PKCE verifier, expiry); never written anywhere
_lock = threading.Lock()


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def begin_sign_in() -> dict[str, str]:
    _secrets._load()                              # no keyring: say so before sending anyone to Google
    google = client()
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    expires = time.time() + SIGN_IN_MINUTES * 60
    with _lock:
        for old in [s for s, (_, t) in _pending.items() if t < time.time()]:
            del _pending[old]
        _pending[state] = (verifier, expires)
    return {"auth_url": google.sign_in_url(state, challenge), "state": state, "expires": _iso(expires)}


def finish_sign_in(state: str, code: str) -> None:
    _secrets._load()
    with _lock:
        verifier, expires = _pending.get(state, ("", 0.0)) if isinstance(state, str) else ("", 0.0)
        if not verifier or expires < time.time():
            raise invalid("state", "unknown or expired sign-in; start signing in again")
        if not isinstance(code, str) or not code.strip():
            raise invalid("code", "the code from Google is needed")
        del _pending[state]
    try:
        got = client().exchange_code(code.strip(), verifier)
    except (GoogleRefused, GoogleFailed) as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"Google refused the sign-in: {exc}",
                           {"service": "google"}) from None
    if not got.get("refresh_token"):
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "Google gave no lasting sign-in (no refresh token)",
                           {"service": "google"})
    _secrets.put(_secrets.TOKENS, _tokens(got, {}))


def _email(id_token: str | None) -> str | None:
    """The email in the ID token Google sent with the tokens (received over HTTPS from Google itself)."""
    if not id_token or id_token.count(".") != 2:
        return None
    body = id_token.split(".")[1]
    try:
        return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))).get("email")
    except ValueError:
        return None


def _tokens(got: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    refresh_in = got.get("refresh_token_expires_in")
    return {"access_token": got["access_token"], "access_expires": now + float(got.get("expires_in", 3600)),
            "refresh_token": got.get("refresh_token") or old.get("refresh_token"),
            "refresh_expires": _iso(now + float(refresh_in)) if refresh_in else old.get("refresh_expires"),
            "email": _email(got.get("id_token")) or old.get("email"), "needs_sign_in_again": False}


def _expired(tokens: dict[str, Any]) -> bool:
    ends = tokens.get("refresh_expires")
    return bool(ends) and ends <= datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def account() -> dict[str, Any]:
    tokens = _secrets.get(_secrets.TOKENS) if _secrets.available() else None
    if not tokens:
        return {"signed_in": False, "email": None, "expires": None, "needs_sign_in_again": False}
    again = bool(tokens.get("needs_sign_in_again")) or _expired(tokens)
    return {"signed_in": not again, "email": tokens.get("email"), "expires": tokens.get("refresh_expires"),
            "needs_sign_in_again": again}


def sign_out() -> None:
    if _secrets.available():
        _secrets.delete(_secrets.TOKENS)


def _sign_in_first(why: str) -> ServiceError:
    return ServiceError(ErrorCode.PRECONDITION_FAILED, why, {"needs": "google_sign_in"})


def check_signed_in() -> None:
    if not _secrets.available():
        raise _secrets._no_keyring("Google Photos needs it")
    state = account()
    if state["needs_sign_in_again"]:
        raise _sign_in_first("the Google sign-in has expired or was revoked: sign in to Google Photos again")
    if not state["signed_in"]:
        raise _sign_in_first("sign in to Google Photos first (Settings › Accounts)")


def access_token() -> str:
    """A working access token, refreshed when it is about to run out."""
    check_signed_in()
    tokens = _secrets.get(_secrets.TOKENS) or {}
    if tokens.get("access_expires", 0) > time.time() + 60:
        return str(tokens["access_token"])
    try:
        got = client().refresh(tokens["refresh_token"])
    except GoogleRefused:
        _secrets.put(_secrets.TOKENS, {**tokens, "needs_sign_in_again": True})
        raise _sign_in_first("the Google sign-in has expired or was revoked: sign in to Google Photos again") from None
    except GoogleFailed as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"Google could not be reached: {exc}",
                           {"service": "google"}) from None
    fresh = _tokens(got, tokens)
    _secrets.put(_secrets.TOKENS, fresh)
    return str(fresh["access_token"])


def mark_revoked() -> None:
    """A call was refused mid-export: the operator must sign in again."""
    tokens = _secrets.get(_secrets.TOKENS)
    if tokens:
        _secrets.put(_secrets.TOKENS, {**tokens, "needs_sign_in_again": True})

