"""Voice typing's real code (CC-092): the download (resumed, checked, one model at a time), the guard
against the real address in tests, and the words cleaned of Whisper's sound notes. No internet, no model."""
from __future__ import annotations

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.shared import runtime
from core.voice import _model, _speech
from core.voice import service as voice
from tests.voice_server import FakeModelServer, fake_files, wav


@pytest.fixture
def world(tmp_path, monkeypatch):
    files, sums = fake_files()
    server = FakeModelServer(files)
    monkeypatch.setenv(_model.URL_ENV, server.url)
    monkeypatch.setattr(_model, "CATALOGUE", {
        "quick": _model.Model("quick", "q", "quick.bin", len(files["quick.bin"]), sums["quick.bin"]),
        "better": _model.Model("better", "b", "better.bin", len(files["better.bin"]), sums["better.bin"]),
    })
    monkeypatch.setattr(_model, "why_not_runnable", lambda: None)
    heard = []
    monkeypatch.setattr(_speech, "TRANSCRIBE", lambda samples, path: heard.append(path) or " [BLANK_AUDIO] Hello  (wind) there. ")
    runtime.start_engine(create_database(tmp_path / "v.db"), standins=set())
    yield server, files, heard
    runtime.stop_engine()
    server.close()
    _speech.forget_loaded()


def _run(size="quick"):
    job_id = voice.start_voice_model_download(RequestContext.new("test"), size)
    return job_id, runtime.jobs().wait(job_id)


def test_a_broken_download_goes_on_where_it_stopped(world):
    server, files, _ = world
    server.cut_after = 1_000_000
    _, state = _run()
    assert state == "failed"
    part = _model.model_folder() / "quick.bin.part"
    assert part.stat().st_size == 1_000_000 and _model.installed() is None
    server.cut_after = None
    _, state = _run()
    assert state == "succeeded" and _model.installed().size == "quick"
    assert server.requests[-1] == ("quick.bin", "bytes=1000000-")
    assert (_model.model_folder() / "quick.bin").read_bytes() == files["quick.bin"] and not part.exists()


def test_a_damaged_file_is_deleted(world):
    server, files, _ = world
    files["quick.bin"] = b"x" * len(files["quick.bin"])
    job_id, state = _run()
    assert state == "failed"
    assert "damaged" in runtime.jobs().get_job(RequestContext.new("test"), job_id)["errors"][0]["reason"]
    assert not (_model.model_folder() / "quick.bin.part").exists() and _model.installed() is None


def test_one_model_at_a_time_and_remove(world):
    assert _run("quick")[1] == "succeeded"
    assert _run("better")[1] == "succeeded"
    assert not (_model.model_folder() / "quick.bin").exists()
    v = voice.remove_voice_model(RequestContext.new("test"))
    assert v["installed"] is None and list(_model.model_folder().iterdir()) == []


def test_the_words_come_back_clean_and_the_audio_is_not_kept(world, tmp_path):
    _, _, heard = world
    _run()
    said = voice.get_spoken_text(RequestContext.new("test"), wav(1.5))
    assert said["text"] == "Hello there." and said["heard"] and heard == [_model.model_folder() / "quick.bin"]
    assert sorted(p.name for p in _model.model_folder().iterdir()) == ["quick.bin"]   # no recording saved
    assert voice.get_spoken_text(RequestContext.new("test"), wav(1.0, loud=False))["heard"] is False
    assert len(heard) == 1, "silence never reaches the model"


def test_only_sound_notes_is_nothing_heard(world, monkeypatch):
    _run()
    monkeypatch.setattr(_speech, "TRANSCRIBE", lambda s, p: "(water rushing) [MUSIC]")
    said = voice.get_spoken_text(RequestContext.new("test"), wav())
    assert said["text"] == "" and said["heard"] is False


def test_the_real_address_is_refused_in_tests(world, monkeypatch):
    monkeypatch.delenv(_model.URL_ENV)
    job_id, state = _run()
    assert state == "failed"
    assert "tests must set" in runtime.jobs().get_job(RequestContext.new("test"), job_id)["errors"][0]["reason"]


def test_a_build_without_whisper_says_so(world, monkeypatch):
    monkeypatch.setattr(_model, "why_not_runnable", lambda: "This copy of the app was built without voice typing.")
    monkeypatch.setattr(_speech, "TRANSCRIBE", _speech._whisper_cpp)
    v = voice.get_voice_typing(RequestContext.new("test"))
    assert v["can_run"] is False and "without voice typing" in v["why_not"]
    for call in (lambda: voice.start_voice_model_download(RequestContext.new("test"), "quick"),
                 lambda: voice.get_spoken_text(RequestContext.new("test"), wav())):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_AVAILABLE


def test_recommended_follows_the_cores(world, monkeypatch):
    monkeypatch.setattr(_model.os, "cpu_count", lambda: 4)
    assert voice.get_voice_typing(RequestContext.new("test"))["recommended"] == "quick"
    monkeypatch.setattr(_model.os, "cpu_count", lambda: 32)
    assert voice.get_voice_typing(RequestContext.new("test"))["recommended"] == "better"


def test_the_catalogue_is_pinned():
    assert _model.URL.startswith("https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c")
    for m in _model.CATALOGUE.values():
        assert len(m.sha256) == 64 and m.file_name.startswith("ggml-") and m.size_bytes > 50_000_000
