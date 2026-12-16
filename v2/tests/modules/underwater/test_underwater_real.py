"""C16 real code on a real engine: synthetic blue-green photos under a temporary archive root.

The depth model always comes from a small local file (or a missing one); nothing is downloaded.
"""
from __future__ import annotations

import io
import json

import numpy as np
import pytest
from PIL import Image

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.db.connection import utc_now
from core.shared import fakes, runtime, storage
from core.underwater import _model
from core.underwater import service as underwater
import core.edits.service as edits


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


def _picture(kind: str, seed: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    h, w = 240, 320
    if kind == "land":
        return Image.fromarray((rng.random((h, w, 3)) * 255).astype(np.uint8), "RGB")
    scene = 0.3 + 0.5 * rng.random((h // 20, w // 20, 1))
    scene = np.kron(scene, np.ones((20, 20, 1))) * np.ones((1, 1, 3))
    if kind == "open_water":
        scene[:] = 0.5
    trans = np.exp(-np.array([2.5, 0.5, 0.35]) * 1.2)
    x = scene * trans + np.array([0.02, 0.35, 0.55]) * (1 - trans)
    return Image.fromarray((np.clip(x, 0, 1) * 255).astype(np.uint8), "RGB")


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """A real engine with one archive root; add(kind, taken) files a synthetic photo and returns its ID."""
    fake = tmp_path / "fake-model.onnx"
    fake.write_bytes(b"x" * 4096)
    monkeypatch.setenv(_model.URL_ENV, fake.as_uri())
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))
    fakes.reset()
    db = create_database(tmp_path / "real.db")
    runtime.start_engine(db, standins=set())
    root = tmp_path / "archive"
    root.mkdir()
    now = utc_now()
    root_id = db.write(lambda c: c.execute(
        "INSERT INTO StorageRoots (kind, name, created_timestamp) VALUES ('archive', 'Archive', ?)", (now,)).lastrowid)
    db.write(lambda c: c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                                 (root_id, storage.machine_id(), str(root))))
    n = [0]

    def add(kind: str = "water", taken: str | None = "2021-10-19T10:00:00", orientation: int = 1) -> int:
        n[0] += 1
        name = f"p{n[0]}.{'mp4' if kind == 'video' else 'jpg'}"
        path = root / name
        if kind == "video":
            path.write_bytes(b"\x00\x00\x00\x18ftypmp42 not a real movie")
        else:
            _picture(kind, n[0]).save(path, "JPEG", quality=92)
        digest = f"{n[0]:064x}"

        def write(c):  # type: ignore[no-untyped-def]
            pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)", (digest, now)).lastrowid
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, root_id) "
                      "VALUES (?,?,?,?,?,?)", (digest, path.stat().st_size, name, name, pid, root_id))
            c.execute("INSERT INTO PhotoFields (photo_id, media_kind, orientation, taken_local) VALUES (?,?,?,?)",
                      (pid, "video" if kind == "video" else "photo", orientation, taken))
            return pid
        return int(db.write(write))

    add.db = db  # type: ignore[attr-defined]
    yield add
    runtime.stop_engine()


def _download(ctx):
    job_id = underwater.start_underwater_model_download(ctx)
    assert runtime.jobs().wait(job_id) == "succeeded"


def _fix(ctx, ids):
    r = underwater.add_underwater_fix(ctx, ids)
    if r["job_id"] is not None:
        assert runtime.jobs().wait(r["job_id"]) == "succeeded"
    return r


def test_model_lives_in_the_machine_settings_folder(engine, ctx, tmp_path):
    assert underwater.get_underwater_model(ctx)["downloaded"] is False
    _download(ctx)
    folder = _model.model_folder()
    assert folder.is_relative_to(tmp_path)                       # next to the test's machine ID, never ~/.config
    record = json.loads((folder / "model.json").read_text())
    assert record["size_bytes"] == 4096 and record["licence"] == "Apache-2.0"
    assert underwater.get_underwater_model(ctx)["size_bytes"] == 4096
    assert engine.db.query_one("SELECT COUNT(*) FROM ChangeLog")[0] == 0   # machine-only: nothing in the database


def test_a_failed_download_leaves_nothing_and_can_start_again(engine, ctx, tmp_path, monkeypatch):
    monkeypatch.setenv(_model.URL_ENV, (tmp_path / "missing.onnx").as_uri())
    job_id = underwater.start_underwater_model_download(ctx)
    assert runtime.jobs().wait(job_id) == "failed"
    job = runtime.jobs().get_job(ctx, job_id)
    assert job["result"]["error"]["code"] == "EXTERNAL_FAILED"
    assert not list(_model.model_folder().glob("*.part"))
    m = underwater.get_underwater_model(ctx)
    assert m["downloaded"] is False and m["download_job_id"] is None
    monkeypatch.setenv(_model.URL_ENV, (tmp_path / "fake-model.onnx").as_uri())
    _download(ctx)


def test_tests_never_reach_the_real_address(engine, ctx, monkeypatch):
    monkeypatch.delenv(_model.URL_ENV)
    job_id = underwater.start_underwater_model_download(ctx)
    assert runtime.jobs().wait(job_id) == "failed"
    assert "tests must set" in runtime.jobs().get_job(ctx, job_id)["result"]["error"]["message"]


def test_add_measures_and_writes_the_instruction(engine, ctx):
    _download(ctx)
    water, land, video = engine("water"), engine("land", "2021-10-19T10:10:00"), engine("video")
    r = _fix(ctx, [water, land, video, water])
    assert r["changed"] == 2 and [(f["id"], f["code"]) for f in r["failed"]] == [(video, "INVALID_INPUT")]
    f = underwater.get_underwater_fix(ctx, water)
    assert f["on"] and f["recognised"] and f["touchups"] == f["measured"] and f["depth_map_ready"]
    assert f["measured"]["water_type"] == "blue_ocean" and f["dive_key"] == f"dive-{water}"
    other = underwater.get_underwater_fix(ctx, land)
    assert other["on"] and not other["recognised"] and other["dive_key"] is None
    rows = engine.db.query("SELECT photo_id, kind, params, request_id, state FROM PhotoEdits ORDER BY photo_id")
    assert [(x["photo_id"], x["kind"], x["state"]) for x in rows] == [(water, "underwater", "active"),
                                                                      (land, "underwater", "active")]
    # edits write the rows (CC-004 item 18); the photos' own measured values are one Undo step (CC-005 item 6)
    assert len({x["request_id"] for x in rows}) == 1 and rows[0]["request_id"].startswith(ctx.request_id)
    assert json.loads(rows[0]["params"]) == f["measured"]
    logged = engine.db.query("SELECT DISTINCT request_id FROM ChangeLog WHERE field LIKE 'underwater.%' "
                             "OR field = 'edits'")
    assert all(x[0].startswith(ctx.request_id) for x in logged)
    again = underwater.add_underwater_fix(ctx, [water])
    assert again == {"changed": 0, "failed": [], "job_id": None}         # already on, depth map ready
    assert edits.undo_edit(ctx, water)["changed"] == 2                  # Undo takes the whole fix back
    assert not underwater.get_underwater_fix(ctx, water)["on"] and not underwater.get_underwater_fix(ctx, land)["on"]


def test_open_water_is_checked_and_looks_right_clears_it(engine, ctx):
    _download(ctx)
    a, b = engine("open_water", "2021-10-19T09:00:00"), engine("open_water", "2021-10-19T09:05:00")
    _fix(ctx, [a, b])
    page = underwater.list_underwater_checks(ctx, page_size=1)
    assert [c["photo"]["photo_id"] for c in page["items"]] == [a] and page["total"] == 2
    assert page["items"][0]["reason"].startswith("Mostly open water")
    rest = underwater.list_underwater_checks(ctx, cursor=page["next_cursor"], page_size=1)
    assert [c["photo"]["photo_id"] for c in rest["items"]] == [b] and rest["next_cursor"] == ""
    assert engine.db.query_one("SELECT COUNT(*) FROM PhotoIssues WHERE issue = 'underwater_check'")[0] == 2
    assert underwater.approve_underwater_checks(ctx, [a, a]) == {"changed": 1, "failed": []}
    assert engine.db.query_one("SELECT COUNT(*) FROM PhotoIssues WHERE issue = 'underwater_check'")[0] == 1
    with pytest.raises(ServiceError) as e:
        underwater.list_underwater_checks(ctx, cursor="bad!")
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_dives_split_on_the_gap_and_keys_are_stored(engine, ctx):
    _download(ctx)
    ids = [engine("water", t) for t in ("2021-10-19T09:00:00", "2021-10-19T09:30:00", "2021-10-19T11:00:00")]
    no_time = engine("water", None)
    _fix(ctx, ids + [no_time])
    assert underwater.get_dive(ctx, ids[0])["photo_ids"] == ids[:2]
    assert underwater.get_dive(ctx, ids[2])["photo_ids"] == [ids[2]]
    assert underwater.get_dive(ctx, no_time)["photo_ids"] == [no_time]
    assert underwater.set_dive_gap(ctx, 120) == 120 and underwater.get_dive_gap(ctx) == 120
    d = underwater.get_dive(ctx, ids[2])
    assert d["photo_ids"] == ids and d["first_taken"] == "2021-10-19T09:00:00" and d["gap_minutes"] == 120
    keys = {r[0] for r in engine.db.query("SELECT dive_key FROM UnderwaterState WHERE photo_id IN (?,?,?)", ids)}
    assert keys == {f"dive-{ids[0]}"}
    assert engine.db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE field = 'value' AND "
                               "target_id = 'dive_gap_minutes'")[0] == 1


def test_touchups_reset_remove_and_back_on_at_once(engine, ctx):
    _download(ctx)
    ids = [engine("water", f"2021-10-19T09:0{i}:00") for i in range(3)]
    _fix(ctx, ids)
    underwater.set_underwater_touchups(ctx, [ids[1]], {"warmth": 20})
    r = underwater.set_underwater_touchups(ctx, ids, {"saturation": 15, "water_type": "green_lake"})
    assert r == {"changed": 2, "failed": [], "kept_own": 1}
    assert underwater.get_underwater_fix(ctx, ids[1])["touchups"]["saturation"] == 0
    assert underwater.set_underwater_touchups_for_dive(ctx, ids[0])["kept_own"] == 1
    assert underwater.restore_underwater_touchups(ctx, [ids[1]]) == {"changed": 1, "failed": []}
    assert underwater.restore_underwater_touchups(ctx, [ids[1]]) == {"changed": 0, "failed": []}
    measured = underwater.get_underwater_fix(ctx, ids[0])["measured"]
    assert underwater.remove_underwater_fix(ctx, [ids[0], ids[0]]) == {"changed": 1, "failed": []}
    off = underwater.get_underwater_fix(ctx, ids[0])
    assert not off["on"] and off["touchups"] is None and off["measured"] == measured and off["depth_map_ready"]
    assert underwater.add_underwater_fix(ctx, [ids[0]]) == {"changed": 1, "failed": [], "job_id": None}


def test_depth_map_follows_the_orientation_flag(engine, ctx):
    _download(ctx)
    pid = engine("water", orientation=6)                 # a quarter turn: shown tall
    _fix(ctx, [pid])
    m = underwater.get_depth_map(ctx, pid, "medium")
    assert (m["width"], m["height"]) == (300, 400) and m["media_type"] == "image/jpeg"
    assert Image.open(io.BytesIO(m["data"])).size == (300, 400)
    for bad in ("full", "phone"):
        with pytest.raises(ServiceError) as e:
            underwater.get_depth_map(ctx, pid, bad)  # type: ignore[arg-type]
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_depth_job_reports_its_depth_source(engine, ctx):
    _download(ctx)
    r = _fix(ctx, [engine("water")])
    job = runtime.jobs().get_job(ctx, r["job_id"])
    assert job["type"] == "underwater_fix" and job["result"]["depth_source"] == "colour_estimate"
    assert "estimated from the colours" in job["message"]


def test_feature_off_and_bad_input(engine, ctx):
    pid = engine("water")
    with pytest.raises(ServiceError) as e:
        underwater.add_underwater_fix(ctx, [pid])
    assert e.value.code is ErrorCode.PRECONDITION_FAILED
    for call in (lambda: underwater.add_underwater_fix(ctx, []),
                 lambda: underwater.remove_underwater_fix(ctx, list(range(10_001)))):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.INVALID_INPUT
    assert underwater.remove_underwater_fix(ctx, [pid, 999]) == \
        {"changed": 0, "failed": [{"id": 999, "code": "NOT_FOUND", "reason": "photo not found"}]}
    engine.db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = '[]' WHERE id = 1"))
    with pytest.raises(ServiceError) as e:
        underwater.get_dive_gap(ctx)
    assert e.value.code is ErrorCode.NOT_AVAILABLE
