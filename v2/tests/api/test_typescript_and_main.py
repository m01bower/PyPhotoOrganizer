"""C17: the generated TypeScript types, and the `python -m api` entry point end to end."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from api import typescript
from api.routes import published_functions
from api.security import KEY_HEADER
from core.db import create_database

V2 = Path(__file__).resolve().parents[2]


def test_types_file_is_up_to_date():
    assert typescript.DEFAULT_OUT.exists(), "run: python -m api.typescript"
    assert typescript.DEFAULT_OUT.read_text(encoding="utf-8") == typescript.generate(), \
        "screens/src/api/types.ts is out of date: run python -m api.typescript"


def test_types_cover_every_function_and_shape():
    text = typescript.generate()
    for r in published_functions():
        assert f'"{r.key}": {{ params:' in text
    assert "run_" not in text.split("export interface ApiFunctions")[1].split("export type ApiKey")[0]
    assert "export interface Page<T> {" in text and "  total?: number | null;" in text
    assert "export interface PhotoSummary {" in text and "  taken: TakenDate | null;" in text
    assert 'export type ImageSize = "phone" | "small"' in text
    assert '"albums/get_album": { params: { album_id: number }; result: AlbumDetail };' in text
    # two modules' shapes with one name get the module in front
    assert "export interface CopiesSimilarMember {" in text and "export interface SimilarSimilarMember {" in text


def test_unknown_python_type_fails_loudly():
    w = typescript._Writer([])
    with pytest.raises(TypeError):
        w.ts(set[int])


def test_check_mode(tmp_path):
    out = tmp_path / "types.ts"
    assert typescript.main(["--out", str(out), "--check"]) == 1
    assert typescript.main(["--out", str(out)]) == 0
    assert typescript.main(["--out", str(out), "--check"]) == 0


def test_entry_point_serves_with_a_fresh_key(tmp_path):
    create_database(tmp_path / "run.db").close()
    proc = subprocess.Popen([sys.executable, "-m", "api", "--db", str(tmp_path / "run.db"), "--standins", "all"],
                            cwd=V2, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        ready = json.loads(proc.stdout.readline())  # type: ignore[union-attr]
        assert ready["event"] == "ready" and ready["url"] == f"http://127.0.0.1:{ready['port']}/"
        assert ready["launch_url"].startswith(ready["url"] + "launch/")
        api = ready["url"] + "api/v1/images/get_thumbnail_cache"
        for _ in range(100):                     # the port is bound before uvicorn starts answering
            try:
                r = httpx.post(api, headers={KEY_HEADER: ready["key"]}, timeout=5)
                break
            except httpx.ConnectError:
                time.sleep(0.05)
        assert r.status_code == 200 and r.json()["limit_mb"] == 2000
        assert httpx.post(api, timeout=5).status_code == 403
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_entry_point_refuses_a_missing_database(tmp_path):
    r = subprocess.run([sys.executable, "-m", "api", "--db", str(tmp_path / "none.db")], cwd=V2,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "no database" in r.stderr


def test_server_mode_needs_a_host_name(tmp_path):
    create_database(tmp_path / "s.db").close()
    r = subprocess.run([sys.executable, "-m", "api", "--db", str(tmp_path / "s.db"), "--host", "0.0.0.0"],
                       cwd=V2, capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "--allow-host" in r.stderr
