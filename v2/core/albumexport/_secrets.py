"""Secrets in the system keyring, with no fallback (Spec 3, Secrets only in the system keyring).

What: read, keep and remove the album export's secrets (the Google sign-in
tokens and the app's Google registration) under one keyring service.
Why: no password, token or key is ever written to a file or the database.
Outcome: when no keyring is available (the `keyring` package is missing or
only its "fail" backend is found) every call raises PRECONDITION_FAILED and
nothing is saved anywhere.
"""
from __future__ import annotations

import json
from typing import Any

from core.contracts.errors import ErrorCode, ServiceError

SERVICE = "PyPhotoOrganizer"
TOKENS = "google_photos_tokens"          # JSON: access/refresh tokens, expiry, email
CLIENT = "google_photos_client"          # JSON: {"client_id", "client_secret"} from the operator's Google registration


def _no_keyring(why: str) -> ServiceError:
    return ServiceError(ErrorCode.PRECONDITION_FAILED,
                        f"no system keyring is available to keep the sign-in ({why}); nothing was saved",
                        {"needs": "keyring"})


def _load() -> Any:
    """The keyring backend, or PRECONDITION_FAILED. Tests replace this with an in-memory one."""
    try:
        import keyring  # noqa: PLC0415 - optional: only needed for secrets
    except ImportError:
        raise _no_keyring("the keyring package is not installed") from None
    backend = keyring.get_keyring()
    module = type(backend).__module__
    if module.startswith(("keyring.backends.fail", "keyring.backends.null")):
        raise _no_keyring("no keyring backend was found")
    return backend


def available() -> bool:
    try:
        _load()
    except ServiceError:
        return False
    return True


def get(name: str) -> dict[str, Any] | None:
    backend = _load()
    try:
        raw = backend.get_password(SERVICE, name)
    except Exception as exc:  # the keyring refused (locked, D-Bus gone)
        raise _no_keyring(str(exc)) from None
    return json.loads(raw) if raw else None


def put(name: str, value: dict[str, Any]) -> None:
    backend = _load()
    try:
        backend.set_password(SERVICE, name, json.dumps(value))
    except Exception as exc:
        raise _no_keyring(str(exc)) from None


def delete(name: str) -> None:
    backend = _load()
    try:
        if backend.get_password(SERVICE, name) is not None:
            backend.delete_password(SERVICE, name)
    except Exception as exc:
        raise _no_keyring(str(exc)) from None
