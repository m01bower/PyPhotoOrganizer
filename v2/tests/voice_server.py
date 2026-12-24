"""A fake download server for voice typing's tests (CC-092): serves made-up model files from memory,
with range requests, on 127.0.0.1. Nothing is fetched from the internet."""
from __future__ import annotations

import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np


class FakeModelServer:
    def __init__(self, files: dict[str, bytes]):
        self.files = files
        self.requests: list[tuple[str, str | None]] = []
        self.cut_after: int | None = None        # send only this many bytes, then close (a broken download)
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):  # noqa: D401 - quiet
                pass

            def do_GET(self):  # noqa: N802
                name = self.path.rsplit("/", 1)[-1]
                rng = self.headers.get("Range")
                owner.requests.append((name, rng))
                data = owner.files.get(name)
                if data is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                start = int(rng[6:].split("-")[0]) if rng else 0
                body = data[start:]
                if owner.cut_after is not None:
                    body = body[:owner.cut_after]
                self.send_response(206 if rng else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/models/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def fake_files() -> tuple[dict[str, bytes], dict[str, str]]:
    """Two small made-up model files and their SHA-256, by file name."""
    files = {"quick.bin": b"q" * 3_000_000, "better.bin": b"b" * 5_000_000}
    return files, {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}


def wav(seconds: float = 1.0, loud: bool = True, rate: int = 16_000, channels: int = 1) -> str:
    """A WAV as base64: a 220 Hz tone (loud) or silence."""
    import base64
    import io
    import wave
    n = int(seconds * rate)
    t = np.arange(n) / rate
    s = (np.sin(2 * np.pi * 220 * t) * 8000 if loud else np.zeros(n)).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.repeat(s, channels).tobytes())
    return base64.b64encode(buf.getvalue()).decode()
