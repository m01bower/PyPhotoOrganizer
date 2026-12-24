"""Speech to text on this computer (CC-092): a short WAV in, the words out.

What: checks the recording (16-bit PCM WAV, one channel, 16 kHz, at most 60 s), says "nothing heard"
for silence, and runs whisper.cpp (through pywhispercpp) on the model in models/whisper.
Why: voice typing in the text boxes; nothing leaves the computer, nothing is stored.
Outcome: about a second for a five-second phrase on an 8-core computer (CC-092 has the measurements).

The model stays loaded while it is used and is let go after IDLE_SECONDS, so it costs no memory when
nobody speaks. One recording is turned into text at a time. TRANSCRIBE is the one place whisper.cpp
is called; tests replace it with a fake, so the real model is never needed in tests.
"""
from __future__ import annotations

import atexit
import base64
import binascii
import io
import os
import re
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.voice import _model

RATE = 16_000
MOST_SECONDS = 60
IDLE_SECONDS = 300
QUIET = 0.004
"""A recording whose loudest 20 ms is below this (as a fraction of full scale) is silence: Whisper would
make up words ("you", "Thank you.") for it."""
_ANNOTATION = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*")
"""What Whisper writes for sounds rather than words: [BLANK_AUDIO], (water rushing), *laughs*."""

_run_lock = threading.Lock()
_loaded: dict[str, Any] = {"path": None, "model": None, "timer": None}


def _whisper_cpp(samples: np.ndarray, model_path: Path) -> str:
    """Run whisper.cpp on the samples (float32, -1..1, 16 kHz). Called with _run_lock held."""
    if _loaded["path"] != str(model_path):
        import _pywhispercpp as pw
        from pywhispercpp.model import Model
        pw.whisper_log_set(lambda _level, _text: None)            # its loading notes stay out of the engine log
        _loaded["model"] = None
        _loaded["model"] = Model(str(model_path), n_threads=max(1, min(os.cpu_count() or 4, 16)),
                                 print_progress=False, print_realtime=False, print_timestamps=False,
                                 no_timestamps=True, language="en")
        _loaded["path"] = str(model_path)
    return " ".join(s.text for s in _loaded["model"].transcribe(samples))


TRANSCRIBE: Callable[[np.ndarray, Path], str] = _whisper_cpp


@atexit.register
def _let_go_at_exit() -> None:
    """Free the model while Python still runs: whisper.cpp logs as it frees it, and a Python log callback called
    after the interpreter has gone crashes the process."""
    loaded = _loaded["model"] is not None
    forget_loaded()
    if loaded:
        import _pywhispercpp as pw
        pw.whisper_log_set(None)


def forget_loaded() -> None:
    """Let the model go (after IDLE_SECONDS, or when it is removed or replaced)."""
    with _run_lock:
        if _loaded["timer"] is not None:
            _loaded["timer"].cancel()
        _loaded.update(path=None, model=None, timer=None)


def _samples(audio: str) -> np.ndarray:
    try:
        raw = base64.b64decode(audio, validate=True)
        with wave.open(io.BytesIO(raw)) as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getcomptype()) != (1, 2, RATE, "NONE"):
                raise invalid("audio", "must be 16-bit PCM, one channel, 16,000 samples a second")
            if w.getnframes() > MOST_SECONDS * RATE:
                raise invalid("audio", f"is longer than {MOST_SECONDS} seconds")
            frames = w.readframes(w.getnframes())
    except (binascii.Error, wave.Error, EOFError, ValueError) as exc:
        raise invalid("audio", f"is not a WAV file ({exc})") from None
    return np.frombuffer(frames[: len(frames) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0


def _loudest(samples: np.ndarray) -> float:
    """The loudest 20 ms of the recording, as root mean square."""
    n = len(samples) // 320 * 320
    if n == 0:
        return 0.0
    frames = samples[:n].reshape(-1, 320)
    return float(np.sqrt((frames ** 2).mean(axis=1)).max())


def clean(text: str) -> str:
    """Whisper's words without its sound notes and doubled spaces."""
    return re.sub(r"\s+", " ", _ANNOTATION.sub(" ", text)).strip()


def spoken_text(audio: str) -> dict[str, Any]:
    why = _model.why_not_runnable()
    if why and TRANSCRIBE is _whisper_cpp:
        raise ServiceError(ErrorCode.NOT_AVAILABLE, why, {"voice": "not_built"})
    samples = _samples(audio)
    m = _model.installed()
    if m is None:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "download the speech model first", {"model": "missing"})
    seconds = round(len(samples) / RATE, 2)
    started = time.monotonic()
    text = ""
    if _loudest(samples) >= QUIET:
        with _run_lock:
            if _loaded["timer"] is not None:
                _loaded["timer"].cancel()
            try:
                text = clean(TRANSCRIBE(samples, _model.model_folder() / m.file_name))
            except (OSError, RuntimeError) as exc:
                _loaded.update(path=None, model=None)
                raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the speech model could not be used: {exc}",
                                   {"model": m.size}) from None
            finally:
                timer = threading.Timer(IDLE_SECONDS, forget_loaded)
                timer.daemon = True
                _loaded["timer"] = timer
                timer.start()
    return {"text": text, "heard": bool(text), "audio_seconds": seconds,
            "seconds_taken": round(time.monotonic() - started, 2)}
