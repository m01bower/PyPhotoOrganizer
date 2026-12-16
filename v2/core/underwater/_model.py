"""The depth model on this machine: where it lives, whether it is there, and its download job.

What: the model file and a small state file in this machine's settings folder (D-38, the
folder that holds the machine ID, D-10), and the underwater_model_download job.
Why: the model is an optional download (about 100 MB), so the installer stays small; a
download is per machine, never recorded in the shared database.
Outcome: states are missing -> downloading (a job running) -> downloaded. A failed or
cancelled download leaves nothing behind (the partial file is deleted), so it is
missing again and can be started again.

The download address can be changed with PYPHOTO_DEPTH_MODEL_URL (tests point it at a
small local file; under pytest the real address is refused, so nothing is ever downloaded
in tests).

The engine cannot run the model yet: the ONNX runtime is not one of its packages, so depth
maps are estimated from the colours (see _pixels.estimate_depth) until it is. DEPTH_SOURCE
says which, and the depth job reports it.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now
from core.shared import runtime, storage
from core.shared.jobs import ACTIVE_STATES, JobHandle

NAME = "Depth Anything V2 Small"
LICENCE = "Apache-2.0"
SIZE_BYTES = 99_060_839                     # the published ONNX file, about 100 MB
URL = "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx"
URL_ENV = "PYPHOTO_DEPTH_MODEL_URL"
JOB_TYPE = "underwater_model_download"
DEPTH_SOURCE = "colour_estimate"
DEPTH_SOURCE_NOTE = "Depth estimated from the colours: the depth model cannot run on this computer yet"
_CHUNK = 1 << 20
_lock = threading.Lock()


def settings_folder() -> Path:
    """This machine's settings folder: the one that holds its machine ID (D-10, D-38)."""
    return Path(os.environ.get(storage.MACHINE_ID_ENV) or storage.app_settings_dir() / "machine_id").parent


def model_folder() -> Path:
    return settings_folder() / "models" / "depth-anything-v2-small"


def _state_file() -> Path:
    return model_folder() / "model.json"


def _model_file() -> Path:
    return model_folder() / "model.onnx"


def downloaded() -> dict[str, Any] | None:
    """The saved download record when the model file is complete on this machine, else None."""
    try:
        state = json.loads(_state_file().read_text(encoding="utf-8"))
        if _model_file().stat().st_size == state["size_bytes"]:
            return state
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def running_job() -> int | None:
    marks = ",".join("?" * len(ACTIVE_STATES))
    row = runtime.db().query_one(f"SELECT id FROM Jobs WHERE type = ? AND state IN ({marks}) ORDER BY id DESC "
                                 "LIMIT 1", (JOB_TYPE, *ACTIVE_STATES))
    return None if row is None else int(row[0])


def get_model() -> dict[str, Any]:
    state = downloaded()
    return {"downloaded": state is not None, "name": NAME, "licence": LICENCE,
            "size_bytes": state["size_bytes"] if state else SIZE_BYTES, "download_job_id": running_job()}


def require_model() -> None:
    if downloaded() is None:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "download the depth model first", {"model": "missing"})


def start_download(ctx: RequestContext) -> int:
    with _lock:
        if downloaded() is not None:
            raise ServiceError(ErrorCode.CONFLICT, "the depth model is already downloaded", {"model": "downloaded"})
        if running_job() is not None:
            raise ServiceError(ErrorCode.CONFLICT, "the depth model is downloading", {"model": "downloading"})
        return runtime.jobs().submit(ctx, JOB_TYPE, {})


def download(job: JobHandle) -> dict[str, Any]:
    """The job: fetch into a .part file, then move it into place and save the record."""
    url = os.environ.get(URL_ENV) or URL
    if url == URL and "PYTEST_CURRENT_TEST" in os.environ:   # a guard: tests never download the real model
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"tests must set {URL_ENV}", {"url": url})
    folder = model_folder()
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / "model.onnx.part"
    digest, done = hashlib.sha256(), 0
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, open(part, "wb") as out:  # noqa: S310 (fixed https address)
            total = int(resp.headers.get("Content-Length") or 0) or None
            while chunk := resp.read(_CHUNK):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                job.progress(done, total or SIZE_BYTES, "Downloading the depth model")
                if job.should_stop():
                    break
        if job.should_stop():
            part.unlink(missing_ok=True)
            return {"downloaded": False}
        if done == 0 or (total is not None and done != total):
            raise OSError(f"the download stopped after {done} bytes")
    except (OSError, urllib.error.URLError, ValueError) as exc:
        part.unlink(missing_ok=True)
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the depth model could not be downloaded: {exc}",
                           {"url": url}) from None
    os.replace(part, _model_file())
    record = {"name": NAME, "licence": LICENCE, "url": url, "size_bytes": done, "sha256": digest.hexdigest(),
              "downloaded": utc_now()}
    tmp = _state_file().with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=1), encoding="utf-8")
    os.replace(tmp, _state_file())
    return {"downloaded": True, "size_bytes": done, "sha256": record["sha256"]}
