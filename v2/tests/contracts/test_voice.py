"""Contract tests for voice typing (CC-092). Both the stand-in and the real module must pass. The real code
downloads from a fake local server and hears through a fake transcriber: no model, no internet."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.shared import runtime
from core.voice import service as voice
from tests.voice_server import FakeModelServer, fake_files, wav


@pytest.fixture(autouse=True)
def _fake_world(monkeypatch):
    from core.voice import _model, _speech
    files, sums = fake_files()
    server = FakeModelServer(files)
    monkeypatch.setenv(_model.URL_ENV, server.url)
    monkeypatch.setattr(_model, "CATALOGUE", {
        "quick": _model.Model("quick", "Whisper base (English)", "quick.bin", len(files["quick.bin"]), sums["quick.bin"]),
        "better": _model.Model("better", "Whisper small (English)", "better.bin", len(files["better.bin"]), sums["better.bin"]),
    })
    monkeypatch.setattr(_model, "why_not_runnable", lambda: None)
    monkeypatch.setattr(_speech, "TRANSCRIBE", lambda samples, path: "Grandma at the beach")
    yield
    server.close()


def _download(ctx, size="quick"):
    job_id = voice.start_voice_model_download(ctx, size)
    assert runtime.jobs().wait(job_id) == "succeeded"
    return job_id


def test_nothing_until_downloaded(impl, ctx):
    v = voice.get_voice_typing(ctx)
    assert v["installed"] is None and v["download_job_id"] is None and v["can_run"] is True
    assert [o["size"] for o in v["options"]] == ["quick", "better"]
    assert all(o["licence"] == "MIT" and o["size_bytes"] > 0 for o in v["options"])
    with pytest.raises(ServiceError) as e:
        voice.get_spoken_text(ctx, wav())
    assert e.value.code is ErrorCode.PRECONDITION_FAILED and e.value.details.get("model") == "missing"


def test_download_once_then_the_words(impl, ctx):
    job_id = _download(ctx)
    assert jobs.get_job(ctx, job_id)["type"] == "voice_model_download"
    v = voice.get_voice_typing(ctx)
    assert v["installed"] == "quick" and v["installed_bytes"] > 0
    with pytest.raises(ServiceError) as e:
        voice.start_voice_model_download(ctx, "quick")
    assert e.value.code is ErrorCode.CONFLICT
    said = voice.get_spoken_text(ctx, wav(2.0))
    assert said["text"] == "Grandma at the beach" and said["heard"] is True and said["audio_seconds"] == 2.0


def test_silence_is_nothing_heard(impl, ctx):
    _download(ctx)
    said = voice.get_spoken_text(ctx, wav(1.0, loud=False))
    assert said == {**said, "text": "", "heard": False}


def test_bad_audio_is_refused(impl, ctx):
    _download(ctx)
    for bad in ("not base64!", "aGVsbG8=", wav(rate=44_100), wav(channels=2), wav(61.0)):
        with pytest.raises(ServiceError) as e:
            voice.get_spoken_text(ctx, bad)
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_other_size_replaces_and_remove(impl, ctx):
    _download(ctx, "quick")
    _download(ctx, "better")
    assert voice.get_voice_typing(ctx)["installed"] == "better"
    v = voice.remove_voice_model(ctx)
    assert v["installed"] is None
    with pytest.raises(ServiceError) as e:
        voice.start_voice_model_download(ctx, "medium")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT
