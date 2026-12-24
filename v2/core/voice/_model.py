"""The speech models on this computer: where they live, whether one is there, and its download job.

What: one Whisper model file (whisper.cpp's ggml format) in this computer's settings folder,
models/whisper/, and the voice_model_download job (CC-092).
Why: the model is an optional download (60 or 190 MB), so the installer stays small; it is per
computer, never recorded in the shared database.
Outcome: a download goes into <file>.part; a cancelled or broken one keeps its .part and is taken up
where it stopped (an HTTP range request) the next time. The whole file is checked against the
SHA-256 written below before it is moved into place; a file that does not match is deleted.

Licences: whisper.cpp and its converted models, MIT (https://github.com/ggml-org/whisper.cpp/blob/master/LICENSE,
https://huggingface.co/ggerganov/whisper.cpp); OpenAI's Whisper weights, MIT
(https://github.com/openai/whisper/blob/main/LICENSE).

The address can be changed with PYPHOTO_VOICE_MODEL_URL (a folder address; tests point it at a local
server). Under pytest the real address is refused, so nothing is ever downloaded in tests.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.shared import runtime, storage
from core.shared.jobs import ACTIVE_STATES, JobHandle

JOB_TYPE = "voice_model_download"
URL_ENV = "PYPHOTO_VOICE_MODEL_URL"
# A fixed revision of the model repository, so the files (and their SHA-256) never change under us.
URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/"
HOST = "huggingface.co"
LANGUAGE = "English"
_CHUNK = 1 << 20
_lock = threading.Lock()


@dataclass(frozen=True)
class Model:
    size: str
    name: str
    file_name: str
    size_bytes: int
    sha256: str


CATALOGUE: dict[str, Model] = {
    "quick": Model("quick", "Whisper base (English)", "ggml-base.en-q5_1.bin", 59_721_011,
                   "4baf70dd0d7c4247ba2b81fafd9c01005ac77c2f9ef064e00dcf195d0e2fdd2f"),
    "better": Model("better", "Whisper small (English)", "ggml-small.en-q5_1.bin", 190_098_681,
                    "bfdff4894dcb76bbf647d56263ea2a96645423f1669176f4844a1bf8e478ad30"),
}


def why_not_runnable() -> str | None:
    """None when this build can run whisper.cpp; else the reason, in plain words."""
    if importlib.util.find_spec("pywhispercpp") is None:
        return "This copy of the app was built without voice typing."
    return None


def settings_folder() -> Path:
    """This machine's settings folder: the one that holds its machine ID (D-10)."""
    return Path(os.environ.get(storage.MACHINE_ID_ENV) or storage.app_settings_dir() / "machine_id").parent


def model_folder() -> Path:
    return settings_folder() / "models" / "whisper"


def installed() -> Model | None:
    """The model whose complete file is on this computer (it was checked when it was downloaded)."""
    for m in CATALOGUE.values():
        try:
            if (model_folder() / m.file_name).stat().st_size == m.size_bytes:
                return m
        except OSError:
            continue
    return None


def running_job() -> int | None:
    marks = ",".join("?" * len(ACTIVE_STATES))
    row = runtime.db().query_one(f"SELECT id FROM Jobs WHERE type = ? AND state IN ({marks}) ORDER BY id DESC "
                                 "LIMIT 1", (JOB_TYPE, *ACTIVE_STATES))
    return None if row is None else int(row[0])


def recommended() -> str:
    return "better" if (os.cpu_count() or 1) >= 8 else "quick"


def get_voice_typing() -> dict[str, Any]:
    m = installed()
    why = why_not_runnable()
    return {"can_run": why is None, "why_not": why, "installed": m.size if m else None,
            "installed_bytes": m.size_bytes if m else None, "recommended": recommended(),
            "options": [{"size": o.size, "name": o.name, "size_bytes": o.size_bytes, "licence": "MIT", "host": HOST}
                        for o in CATALOGUE.values()],
            "download_job_id": running_job(), "language": LANGUAGE}


def start_download(ctx: RequestContext, size: str) -> int:
    if size not in CATALOGUE:
        raise invalid("size", "must be quick or better")
    why = why_not_runnable()
    if why:
        raise ServiceError(ErrorCode.NOT_AVAILABLE, why, {"voice": "not_built"})
    with _lock:
        now = installed()
        if now is not None and now.size == size:
            raise ServiceError(ErrorCode.CONFLICT, "that speech model is already on this computer", {"model": "installed"})
        if running_job() is not None:
            raise ServiceError(ErrorCode.CONFLICT, "the speech model is downloading", {"model": "downloading"})
        return runtime.jobs().submit(ctx, JOB_TYPE, {"size": size})


def remove_model() -> dict[str, Any]:
    with _lock:
        if running_job() is not None:
            raise ServiceError(ErrorCode.CONFLICT, "the speech model is downloading: cancel it first",
                               {"model": "downloading"})
        folder = model_folder()
        for m in CATALOGUE.values():
            for f in (folder / m.file_name, folder / (m.file_name + ".part")):
                f.unlink(missing_ok=True)
    from core.voice import _speech
    _speech.forget_loaded()
    return get_voice_typing()


def _hash_of(path: Path) -> tuple[Any, int]:
    digest, done = hashlib.sha256(), 0
    if path.exists():
        with open(path, "rb") as f:
            while chunk := f.read(_CHUNK):
                digest.update(chunk)
                done += len(chunk)
    return digest, done


def download(job: JobHandle) -> dict[str, Any]:
    """The job: fetch into a .part file (going on from what is there), check it, move it into place."""
    m = CATALOGUE[job.params["size"]]
    base = os.environ.get(URL_ENV) or URL
    if base == URL and "PYTEST_CURRENT_TEST" in os.environ:   # a guard: tests never download the real model
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"tests must set {URL_ENV}", {"url": base})
    url = base.rstrip("/") + "/" + m.file_name
    folder = model_folder()
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / (m.file_name + ".part")
    digest, done = _hash_of(part)
    if done > m.size_bytes:
        part.unlink()
        digest, done = hashlib.sha256(), 0
    message = f"Downloading the speech model ({m.name})"
    job.progress(done, m.size_bytes, message)
    try:
        if done < m.size_bytes:
            request = urllib.request.Request(url, headers={"Range": f"bytes={done}-"} if done else {})
            with urllib.request.urlopen(request, timeout=60) as resp:  # noqa: S310 (fixed https address)
                if done and resp.status != 206:                         # the server sends it all again
                    digest, done = hashlib.sha256(), 0
                with open(part, "ab" if done else "wb") as out:
                    while chunk := resp.read(_CHUNK):
                        out.write(chunk)
                        digest.update(chunk)
                        done += len(chunk)
                        job.progress(done, m.size_bytes, message)
                        if job.should_stop():
                            return {"downloaded": False, "size_bytes": done}   # the .part stays, for next time
            if done != m.size_bytes:
                raise OSError(f"the download stopped after {done:,} of {m.size_bytes:,} bytes")
    except (OSError, urllib.error.URLError, ValueError) as exc:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the speech model could not be downloaded: {exc}",
                           {"url": url}) from None
    if digest.hexdigest() != m.sha256:
        part.unlink(missing_ok=True)
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, "the downloaded speech model is damaged (its check did not "
                           "match); it was deleted, try again", {"url": url})
    os.replace(part, folder / m.file_name)
    for other in CATALOGUE.values():                                    # one model at a time
        if other.size != m.size:
            (folder / other.file_name).unlink(missing_ok=True)
            (folder / (other.file_name + ".part")).unlink(missing_ok=True)
    from core.voice import _speech
    _speech.forget_loaded()
    return {"downloaded": True, "size": m.size, "size_bytes": done, "sha256": m.sha256}
