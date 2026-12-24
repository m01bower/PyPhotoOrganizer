"""Voice typing: the contract (CC-092).

What: speak instead of type in the app's text boxes (the search box, Title, Caption, Tags). The
screens record a short phrase and send it here; the words come back, to be put in the box.
Why: the operator likes to speak more and more; typing is slow for many people who use the app.
Outcome: text in the box, editable, never sent anywhere by itself.

Rules every function here follows:
- Speech is turned into text on this computer, by a Whisper model run by whisper.cpp (MIT). Nothing
  is sent over the internet, and the audio is never stored: it is held in memory for the one call.
- The model is not part of the installer. It is downloaded once, on the operator's say-so, into this
  computer's settings folder (models/whisper), checked by its SHA-256. One model is kept at a time.
- English. Nothing in the library is changed: no ChangeLog row, no Undo step.

Contract change CC-092. Signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import JobId
from core.shared.runtime import contract


def _model():  # type: ignore[no-untyped-def]
    """The models on this computer and their download (real code)."""
    from core.voice import _model as model
    return model


def _speech():  # type: ignore[no-untyped-def]
    """Speech to text (real code)."""
    from core.voice import _speech as speech
    return speech


VoiceModelSize = Literal["quick", "better"]
"""quick: Whisper base, about 60 MB, fast on any computer. better: Whisper small, about 190 MB, better with
names and quiet speech, slower on a computer with few cores."""


class VoiceModelOption(TypedDict):
    size: VoiceModelSize
    name: str                      # "Whisper base (English)"
    size_bytes: int                # what the download is
    licence: str                   # "MIT"
    host: str                      # where it is downloaded from: "huggingface.co"


class VoiceTyping(TypedDict):
    can_run: bool                  # this build of the app can turn speech into text (False: why_not says why)
    why_not: str | None
    installed: VoiceModelSize | None   # the model on this computer, if any
    installed_bytes: int | None
    recommended: VoiceModelSize    # for this computer: better when it has 8 or more cores
    options: list[VoiceModelOption]
    download_job_id: JobId | None  # the download running now, if any
    language: str                  # "English"


class SpokenText(TypedDict):
    text: str                      # the words, with capitals and stops as spoken; "" when nothing was heard
    heard: bool                    # False: silence, or only noise
    audio_seconds: float
    seconds_taken: float           # how long the computer took to write it


@contract
def get_voice_typing(ctx: RequestContext) -> VoiceTyping:
    """Whether voice typing is ready on this computer: the model downloaded, its size, the choices.

    Why: the microphone asks for the download the first time; Settings shows the model and Remove.
    Errors: none.
    """
    return _model().get_voice_typing()  # type: ignore[no-any-return]


@contract
def start_voice_model_download(ctx: RequestContext, size: VoiceModelSize) -> JobId:
    """Download the speech model of this size, once, with a progress bar; it can be cancelled.

    Outcome: a job (type voice_model_download). The file is checked by its SHA-256 before it is used;
    when it succeeds, the other size, if it was there, is removed. A cancelled or broken download
    is taken up again where it stopped the next time.
    Errors: INVALID_INPUT (size), NOT_AVAILABLE (this build cannot run speech), CONFLICT (that size is
    already there, or a download is running); the job fails with EXTERNAL_FAILED when the download fails.
    """
    return _model().start_download(ctx, size)  # type: ignore[no-any-return]


@contract
def remove_voice_model(ctx: RequestContext) -> VoiceTyping:
    """Remove the speech model from this computer (and any half-done download). Nothing else changes.

    Errors: CONFLICT (a download is running: cancel it first).
    """
    return _model().remove_model()  # type: ignore[no-any-return]


@contract
def get_spoken_text(ctx: RequestContext, audio: str) -> SpokenText:
    """The words in a short recording: what the operator said into the microphone.

    audio: a WAV file, base64: 16-bit PCM, one channel, 16,000 samples a second, at most 60 seconds.
    Outcome: the text, to be put in the box the operator spoke into. The audio is not kept.
    Errors: INVALID_INPUT (not such a WAV, or longer than 60 seconds), PRECONDITION_FAILED (no model on
    this computer: details {"model": "missing"}), NOT_AVAILABLE (this build cannot run speech),
    EXTERNAL_FAILED (the model file cannot be read).
    """
    return _speech().spoken_text(audio)  # type: ignore[no-any-return]
