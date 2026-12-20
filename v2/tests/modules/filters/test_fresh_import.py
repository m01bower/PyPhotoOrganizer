"""Photo Review's sidebar right after a first import, every module real (CC-015): an import whose
photos include some with weak dates (a date only in the file name) shows all of them under Recent
imports and under its session, the same number All photos shows, while the weak ones also wait in
Needs review."""
from __future__ import annotations

import pytest

from core.filters import service as filters
from core.shared import exiftool, runtime
from tests import real_import
from tests.photo_factory import make_photo

pytestmark = pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")


def _count(ctx, node_ref: str) -> int:
    return filters.list_photos(ctx, filters.get_node_filter(ctx, node_ref), page_size=1)["total"]


def test_recent_imports_show_every_photo_of_the_first_import(tmp_path, ctx):
    real_import.start(tmp_path / "real")
    try:
        card = tmp_path / "card"
        for i in range(4):
            make_photo(card / f"IMG_{i:04d}.JPG", taken=f"2019-0{i + 1}-10 10:00:00", seed=f"cam{i}")
        make_photo(card / "20210714_183022.jpg", taken=None, seed="weak1", size=(1600, 1200))
        ids = real_import.run(ctx, card)
        assert len(ids) == 5

        waiting = {n["label"]: n["count"] for n in filters.list_tree_nodes(ctx, "needs_review")["items"]}
        assert sum(waiting.values()) >= 1          # the photo dated by its file name waits in Needs review

        library = {n["node_ref"]: n["count"] for n in filters.list_tree_nodes(ctx, "library")["items"]}
        assert library["library:all"] == library["library:recent"] == 5
        assert _count(ctx, "library:recent") == 5
        sessions = filters.list_tree_nodes(ctx, "library", "library:recent")["items"]
        assert [s["count"] for s in sessions] == [5]
        assert _count(ctx, sessions[0]["node_ref"]) == 5
    finally:
        runtime.stop_engine()


def _clone(conn, table: str, key: str, old, changes: dict) -> None:
    """Copy one row of table (where key = old) with the columns in changes set anew."""
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    picks = [("?" if c in changes else c) for c in cols]
    conn.execute(f"INSERT INTO {table} ({', '.join(cols)}) SELECT {', '.join(picks)} FROM {table} WHERE {key} = ?",
                 [changes[c] for c in cols if c in changes] + [old])


def test_session_counts_are_one_query_for_hundreds_of_imports(tmp_path, ctx):
    """An archive with 300 imports: the Recent imports sessions list counts each session as its own filter does,
    in one grouped query (well under a second), not one count per session."""
    import time
    db = real_import.start(tmp_path / "real")
    try:
        card = tmp_path / "card"
        make_photo(card / "IMG_0001.JPG", taken="2019-01-10 10:00:00", seed="cam")
        make_photo(card / "20210714_183022.jpg", taken=None, seed="weak", size=(1600, 1200))
        ids = real_import.run(ctx, card)
        pid = ids["IMG_0001.JPG"]
        first = db.query_one("SELECT session_id, start_timestamp FROM ImportSession")

        def add(conn):  # type: ignore[no-untyped-def]
            fh = conn.execute("SELECT file_hash FROM UniquePhotos WHERE photo_id = ?", (pid,)).fetchone()[0]
            for i in range(300):
                sid, h = f"clone-{i:03d}", f"{i:064x}"
                _clone(conn, "ImportSession", "session_id", first["session_id"],
                       {"session_id": sid, "start_timestamp": f"2025-01-01T00:{i // 60:02d}:{i % 60:02d}"})
                _clone(conn, "PhotoIds", "photo_id", pid, {"photo_id": None, "first_hash": h})
                new = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                _clone(conn, "PhotoFields", "photo_id", pid, {"photo_id": new})
                _clone(conn, "UniquePhotos", "file_hash", fh, {"file_hash": h, "photo_id": new, "import_session_id": sid})
        db.write(add)

        started = time.perf_counter()
        sessions = filters.list_tree_nodes(ctx, "import_sessions", page_size=500)["items"]
        took = time.perf_counter() - started
        counts = {s["node_ref"]: s["count"] for s in sessions}
        assert len(counts) == 301
        assert counts[f"session:{first['session_id']}"] == 2 == _count(ctx, f"session:{first['session_id']}")
        assert all(counts[f"session:clone-{i:03d}"] == 1 for i in range(300))
        assert _count(ctx, "session:clone-007") == 1
        assert took < 1.0, f"listing 301 sessions took {took:.2f} s"
    finally:
        runtime.stop_engine()


def test_just_imported_shows_all_of_an_import_of_more_than_five_sources(tmp_path, ctx):
    """CC-087: an import has a session for each source. One import of seven cards showed only the newest five
    sessions; now the newest five imports are shown, whole."""
    db = real_import.start(tmp_path / "real")
    try:
        card = tmp_path / "card"
        make_photo(card / "IMG_0001.JPG", taken="2019-01-10 10:00:00", seed="cam")
        real_import.run(ctx, card)
        first = db.query_one("SELECT session_id, start_timestamp FROM ImportSession")
        fh = db.query_one("SELECT file_hash FROM UniquePhotos WHERE relative_path IS NOT NULL")[0]

        def add(conn):  # type: ignore[no-untyped-def]
            for start, cards in (("2031-01-01T00:00:00", 7), ("2030-06-01T00:00:00", 2), ("2030-05-01T00:00:00", 1),
                                 ("2030-04-01T00:00:00", 1), ("2030-03-01T00:00:00", 1), ("2030-02-01T00:00:00", 1)):
                for i in range(cards):
                    _clone(conn, "ImportSession", "session_id", first["session_id"],
                           {"session_id": f"{start}-{i}-9", "start_timestamp": start})
                    _clone(conn, "UniquePhotos", "file_hash", fh,
                           {"file_hash": f"{start}-{i}", "import_session_id": f"{start}-{i}-9"})
            for start in ("2032-01-01T00:00:00", "2030-04-15T00:00:00"):     # imports that brought no photo: not counted
                _clone(conn, "ImportSession", "session_id", first["session_id"],
                       {"session_id": f"{start}-0-9", "start_timestamp": start})
        db.write(add)
        shown = filters.get_node_filter(ctx, "library:recent")["root"]["items"][0]["node"]["session_ids"]
        assert len(shown) == 7 + 2 + 1 + 1 + 1
        assert [s for s in shown if s.startswith("2031")] == [f"2031-01-01T00:00:00-{i}-9" for i in range(6, -1, -1)]
        assert not [s for s in shown if s.startswith("2030-02") or s == first["session_id"]]
    finally:
        runtime.stop_engine()
