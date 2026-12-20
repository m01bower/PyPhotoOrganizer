"""The choices this computer's screens keep (CC-087): they were lost at each restart, because the browser's storage
belongs to the engine's address and the port changes. The engine hands them to the page before it draws."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.app import build_app
from api.security import KEY_HEADER, Guard
from core.db import create_database
from core.shared import fakes, runtime


@pytest.fixture
def engine(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("PYPHOTO_MACHINE_ID_FILE", str(tmp_path / "machine" / "machine_id"))
    fakes.reset()
    runtime.start_engine(create_database(tmp_path / "api.db"), standins=set())
    yield
    runtime.stop_engine()


def _client(port: int, source: str = "screen") -> TestClient:
    guard = Guard.local(port)
    return TestClient(build_app(guard, source=source), base_url=f"http://127.0.0.1:{port}",  # type: ignore[arg-type]
                      headers={KEY_HEADER: guard.key})


def test_a_choice_is_there_after_a_restart_on_another_port(engine, tmp_path):
    first = _client(8101)
    r = first.post("/api/v1/settings/update_screen_choices", json={"changes": {"pyphoto.theme": "dark</script>"}})
    assert r.status_code == 200
    assert "screen_choices.json" in [p.name for p in (tmp_path / "machine").iterdir()]

    again = _client(8102).get("/screen-choices.js")
    assert again.status_code == 200 and again.headers["content-type"].startswith("text/javascript")
    assert again.headers["cache-control"] == "no-store"
    assert '"pyphoto.theme": "dark\\u003c/script>"' in again.text   # never ends the page's script early


def test_a_broken_file_is_no_choices_and_the_next_choice_mends_it(engine, tmp_path):
    (tmp_path / "machine").mkdir(exist_ok=True)
    (tmp_path / "machine" / "screen_choices.json").write_text("{half", encoding="utf-8")
    client = _client(8103)
    assert client.post("/api/v1/settings/get_screen_choices", json={}).json() == {}
    assert client.get("/screen-choices.js").status_code == 200
    r = client.post("/api/v1/settings/update_screen_choices", json={"changes": {"pyphoto.textSize": "large"}})
    assert r.json() == {"pyphoto.textSize": "large"}


def test_the_script_needs_the_key_and_is_empty_on_a_server(engine):
    guard = Guard.local(8104)
    assert TestClient(build_app(guard), base_url="http://127.0.0.1:8104").get("/screen-choices.js").status_code == 403
    web = _client(8105, source="web")
    assert web.get("/screen-choices.js").text == ""
    r = web.post("/api/v1/settings/update_screen_choices", json={"changes": {"pyphoto.theme": "dark"}})
    assert r.json()["code"] == "NOT_AVAILABLE"
