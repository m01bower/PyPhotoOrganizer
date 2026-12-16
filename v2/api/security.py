"""Who may call the engine: the secret key, the Host check and the origin check (Stack decisions SD-15).

What: a Guard made once per start, holding a random secret key, a one-time launch
token, and the Host names and page origins the engine answers.
Why: listening only to this computer is not enough; any web page open in the
operator's browser can send requests to it. The key stops it calling at all, the
Host check stops DNS rebinding, and the origin check stops another page's requests.
Outcome: a request is let through only with the key (header or cookie), its own
Host, and no foreign origin.
"""
from __future__ import annotations

import secrets
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field

KEY_HEADER = "X-PyPhoto-Key"
KEY_COOKIE = "pyphoto_key"
LAUNCH_PATH = "/launch"


@dataclass
class Guard:
    allowed_hosts: frozenset[str]
    """Host header values the engine answers to, such as '127.0.0.1:8765'."""
    allowed_origins: frozenset[str]
    """Page origins whose requests are let through, such as 'http://127.0.0.1:8765'."""
    secure_cookie: bool = False
    """Server mode: the key cookie is sent over HTTPS only."""
    key: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    _launch_token: str | None = field(default_factory=lambda: secrets.token_urlsafe(32))
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @staticmethod
    def local(port: int, extra_hosts: Iterable[str] = (), extra_origins: Iterable[str] = (),
              secure_cookie: bool = False) -> "Guard":
        """The guard for an engine on this computer at `port`, plus any extra names and origins."""
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}", *extra_hosts}
        origins = {f"http://{h}" for h in hosts} | {f"https://{h}" for h in extra_hosts} | set(extra_origins)
        return Guard(allowed_hosts=frozenset(hosts), allowed_origins=frozenset(origins),
                     secure_cookie=secure_cookie)

    @property
    def launch_path(self) -> str:
        """The one-time address that hands a plain browser the key cookie. Read it once, at start."""
        if self._launch_token is None:
            raise RuntimeError("the launch address was already used")
        return f"{LAUNCH_PATH}/{self._launch_token}"

    def use_launch_token(self, token: str) -> bool:
        """True the first time the right token is shown; never again."""
        with self._lock:
            if self._launch_token is None or not secrets.compare_digest(token, self._launch_token):
                return False
            self._launch_token = None
            return True

    def refusal(self, host: str | None, origin: str | None, fetch_site: str | None,
                key: str | None, needs_key: bool, sign_in_return: bool = False) -> str | None:
        """Why a request is refused, or None to let it through.

        sign_in_return: Google's redirect back after sign-in (GET /oauth/google). It comes from
        Google's page without the key; the sign-in's one-time state is its proof instead.
        """
        if host not in self.allowed_hosts:
            return "this engine does not answer to that address"
        if sign_in_return:
            return None
        if origin is not None and origin not in self.allowed_origins:
            return "requests from other web pages are refused"
        if origin is None and fetch_site == "cross-site":
            return "requests from other web pages are refused"
        if needs_key and (key is None or not secrets.compare_digest(key.encode(), self.key.encode())):
            return "the engine's key is missing or wrong"
        return None
