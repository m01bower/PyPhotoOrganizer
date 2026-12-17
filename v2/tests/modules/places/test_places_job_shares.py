"""R2 (CC-045): the place_photos job writes in short batches with room between them, so an app write made
while it runs never fails as busy, and the job shows progress from its first step."""
from __future__ import annotations

import threading
import time

import core.places.service as places
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now
from core.places import _positions
from core.shared import runtime

PHOTOS = 1500
WAIT_MS = 300
"""The app writer's busy wait in this test: far below the engine's five seconds, so a job that kept the
database to itself for longer than a moment would make it fail."""


def _archive(lib) -> None:  # type: ignore[no-untyped-def]
    """PHOTOS photos with camera GPS read at import, written straight into the tables (fast)."""
    now = utc_now()

    def ins(c):  # type: ignore[no-untyped-def]
        c.execute("INSERT OR IGNORE INTO ImportSession (session_id, start_timestamp) VALUES ('s1', ?)", (now,))
        for i in range(PHOTOS):
            pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)",
                            (f"h{i:060d}", now)).lastrowid
            c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, storage_type, "
                      "photo_id) VALUES (?, 1, ?, ?, 'photo', ?)", (f"h{i:060d}", f"P{i}.jpg", f"2019/P{i}.jpg", pid))
            c.execute("INSERT INTO PhotoFields (photo_id, media_kind, taken_local) VALUES (?, 'photo', ?)",
                      (pid, f"2019-06-{i % 28 + 1:02d}T{i % 24:02d}:00:00"))
            if i % 2:
                for tag, value in (("GPSLatitude", 43.47 + i / 1e5), ("GPSLongitude", 11.04)):
                    c.execute("INSERT INTO MetadataEvidence (session_id, photo_id, source_path, origin, tag_group, "
                              "tag_name, value, read_timestamp) VALUES ('s1', ?, 'x.jpg', 'file', 'Composite', ?, ?, ?)",
                              (pid, tag, str(value), now))
            else:
                c.execute("INSERT INTO EventClues (photo_id, source_path, clue_type, value) VALUES (?, 'x', "
                          "'folder_word', 'Siena')", (pid,))
    lib.db.write(ins)


def test_app_writes_take_their_turn_while_the_job_runs(lib, ctx, monkeypatch):
    monkeypatch.setattr(_positions, "BATCH", 100)
    real_replace = _positions._replace

    def slow_replace(*args, **kwargs):  # type: ignore[no-untyped-def]
        time.sleep(0.002)                 # each photo costs what it costs in a 50,000-photo archive's transaction
        return real_replace(*args, **kwargs)
    monkeypatch.setattr(_positions, "_replace", slow_replace)
    _archive(lib)
    stop = threading.Event()
    waits: list[float] = []
    busy: list[str] = []

    def writer() -> None:
        runtime.db().connection().execute(f"PRAGMA busy_timeout = {WAIT_MS}")
        n = 0
        while not stop.is_set():
            t = time.monotonic()
            try:
                runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET last_used_date = ? WHERE id = 1",
                                                       (str(n),)))
                waits.append(time.monotonic() - t)
            except ServiceError as exc:
                assert exc.code is ErrorCode.BUSY
                busy.append(exc.message)
            n += 1
            time.sleep(0.01)
        runtime.db().close()
    seen: list[tuple[str | None, int | None]] = []
    thread = threading.Thread(target=writer)
    thread.start()
    try:
        job_id = places.start_location_suggestions(ctx, None)
        while runtime.jobs()._state(job_id) in ("queued", "running"):
            row = lib.db.query_one("SELECT message, progress_total FROM Jobs WHERE id = ?", (job_id,))
            seen.append((row[0], row[1]))
            time.sleep(0.005)
    finally:
        stop.set()
        thread.join()
    assert runtime.jobs()._state(job_id) == "succeeded"
    result = runtime.jobs().get_job(ctx, job_id)["result"]
    assert result["camera_positions"] == PHOTOS // 2 and result["suggested"] > 0
    assert busy == [] and len(waits) > 10
    assert max(waits) < 0.6
    messages = [m for m, _ in seen if m]
    assert messages and messages[0] == "Placing camera positions"        # progress from the first step
    assert ("Placing camera positions", PHOTOS // 2) in seen             # with its count
