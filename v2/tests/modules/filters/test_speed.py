"""Speed smoke test: 50,000 photos, the first page of the default grid in under a second."""
from __future__ import annotations

import random
import time

from core.filters import service as filters
from tests.modules.filters.library import NOW

N = 50_000


def _fill(db) -> None:
    rnd = random.Random(7)

    def write(conn) -> None:
        conn.execute("INSERT INTO ImportSession (session_id, start_timestamp, status) VALUES ('s1', ?, 'completed')",
                     (NOW,))
        ids, fields, unique, marks, folders, review = [], [], [], [], [], []
        for pid in range(1, N + 1):
            h = f"{pid:064x}"
            r = rnd.random()
            taken = None if r < 0.03 else f"{rnd.randint(1990, 2025)}" if r < 0.05 else \
                f"{rnd.randint(1990, 2025)}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}T{rnd.randint(0, 23):02d}:00:00"
            ids.append((pid, h, NOW))
            fields.append((pid, "photo", taken))
            unique.append((h, 1000, f"f{pid}.jpg", f"x/f{pid}.jpg", pid, "s1"))
            if pid % 3 == 0:
                marks.append((pid, pid % 6, NOW))
            folders.append((pid, f"D:/Photos/{pid % 200}", NOW))
            if pid % 20 == 0:
                review.append((h, "src", pid, "Pending"))
        conn.executemany("INSERT INTO PhotoIds (photo_id, first_hash, created_timestamp) VALUES (?, ?, ?)", ids)
        conn.executemany("INSERT INTO PhotoFields (photo_id, media_kind, taken_local) VALUES (?, ?, ?)", fields)
        conn.executemany("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, "
                         "import_session_id) VALUES (?, ?, ?, ?, ?, ?)", unique)
        conn.executemany("INSERT INTO PhotoMarks (photo_id, rating, changed_timestamp) VALUES (?, ?, ?)", marks)
        conn.executemany("INSERT INTO PhotoFolders (photo_id, folder_path, is_original, added_timestamp) "
                         "VALUES (?, ?, 1, ?)", folders)
        conn.executemany("INSERT INTO UnreliableDates (file_hash, source_path, photo_id, review_status) "
                         "VALUES (?, ?, ?, ?)", review)
    db.write(write)
    db.connection().execute("ANALYZE")


def test_first_page_of_50000_is_fast(engine_db, ctx):
    _fill(engine_db)
    start = time.perf_counter()
    page = filters.list_photos(ctx, page_size=200)
    first = time.perf_counter() - start
    assert len(page["items"]) == 200 and page["total"] == N - N // 20
    start = time.perf_counter()
    nxt = filters.list_photos(ctx, cursor=page["next_cursor"], page_size=200)
    second = time.perf_counter() - start
    assert len(nxt["items"]) == 200 and nxt["total"] == page["total"]
    four_up = {"version": 1, "include_in_review": False,
               "root": {"type": "group", "negate": False, "items": [
                   {"join": "and", "node": {"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]}},
                   {"join": "and", "node": {"type": "rule", "kind": "years", "years": [2001, 2002]}}]}}
    start = time.perf_counter()
    filters.list_photos(ctx, four_up, page_size=200)
    filtered = time.perf_counter() - start
    start = time.perf_counter()
    hit = filters.find_search_suggestions(ctx, "f4999")["items"][0]         # runs at every pause in the typing (CC-090)
    typed = time.perf_counter() - start
    assert hit["count"] > 0 and typed < 1.0, f"a suggestion took {typed:.2f} s"
    assert first < 1.0, f"first page took {first:.2f} s"
    assert second < 1.0, f"second page took {second:.2f} s"
    assert filtered < 1.0, f"a filtered first page took {filtered:.2f} s"
