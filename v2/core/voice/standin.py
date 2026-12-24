"""Voice typing stand-in (CC-092): a model that "downloads" in four steps and a listener that hears
one fixed phrase for any recording with sound in it."""
from __future__ import annotations

import base64
import binascii
import io
import wave
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.shapes import JobId
from core.shared import fakes, runtime
from core.voice.service import SpokenText, VoiceModelSize, VoiceTyping

PHRASE = "Grandma at the beach"
_OPTIONS = [{"size": "quick", "name": "Whisper base (English)", "size_bytes": 59_721_011, "licence": "MIT",
             "host": "huggingface.co"},
            {"size": "better", "name": "Whisper small (English)", "size_bytes": 190_098_681, "licence": "MIT",
             "host": "huggingface.co"}]
_state: dict[str, Any] = {}


def _reset() -> None:
    _state.update(installed=None, job_id=None)


_reset()
fakes.on_reset(_reset)


def _shape(ctx: RequestContext) -> VoiceTyping:
    job_id = _state["job_id"]
    if job_id is not None and runtime.jobs().get_job(ctx, job_id)["state"] not in ("queued", "running", "paused",
                                                                                   "cancelling"):
        job_id = _state["job_id"] = None
    size = _state["installed"]
    return {"can_run": True, "why_not": None, "installed": size,
            "installed_bytes": next((o["size_bytes"] for o in _OPTIONS if o["size"] == size), None),
            "recommended": "better", "options": [dict(o) for o in _OPTIONS],  # type: ignore[misc]
            "download_job_id": job_id, "language": "English"}


def get_voice_typing(ctx: RequestContext) -> VoiceTyping:
    return _shape(ctx)


def start_voice_model_download(ctx: RequestContext, size: VoiceModelSize) -> JobId:
    if size not in ("quick", "better"):
        raise invalid("size", "must be quick or better")
    now = _shape(ctx)
    if now["installed"] == size or now["download_job_id"] is not None:
        raise ServiceError(ErrorCode.CONFLICT, "that speech model is already there or downloading")
    total = next(o["size_bytes"] for o in _OPTIONS if o["size"] == size)

    def handler(job):  # type: ignore[no-untyped-def]
        for i in range(1, 5):
            job.progress(total * i // 4, total, "Downloading the speech model")
        _state["installed"] = size
        return {"downloaded": True, "size": size, "size_bytes": total}

    runtime.jobs().register("voice_model_download", handler)
    _state["job_id"] = runtime.jobs().submit(ctx, "voice_model_download", {"size": size})
    return _state["job_id"]


def remove_voice_model(ctx: RequestContext) -> VoiceTyping:
    if _shape(ctx)["download_job_id"] is not None:
        raise ServiceError(ErrorCode.CONFLICT, "the speech model is downloading: cancel it first")
    _state["installed"] = None
    return _shape(ctx)


def get_spoken_text(ctx: RequestContext, audio: str) -> SpokenText:
    try:
        with wave.open(io.BytesIO(base64.b64decode(audio, validate=True))) as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, 16_000):
                raise invalid("audio", "must be 16-bit PCM, one channel, 16,000 samples a second")
            if w.getnframes() > 60 * 16_000:
                raise invalid("audio", "is longer than 60 seconds")
            frames = w.readframes(w.getnframes())
    except (binascii.Error, wave.Error, EOFError, ValueError) as exc:
        raise invalid("audio", f"is not a WAV file ({exc})") from None
    if _state["installed"] is None:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "download the speech model first", {"model": "missing"})
    heard = any(frames[i:i + 2] not in (b"\x00\x00",) for i in range(0, len(frames), 2))
    return {"text": PHRASE if heard else "", "heard": heard, "audio_seconds": round(len(frames) / 32_000, 2),
            "seconds_taken": 0.0}
