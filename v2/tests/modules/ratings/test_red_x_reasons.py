"""CC-012: Delete marked photos groups the red-X photos by why they were marked."""
from __future__ import annotations

from typing import Any

from core.db.connection import utc_now
from core.ratings import service as ratings


def _group(lib, kind: str, members: dict[int, str | None]) -> None:
    def add(c: Any) -> None:
        gid = c.execute("INSERT INTO SimilarGroups (kind, status, created_timestamp) VALUES (?, 'settled', ?)",
                        (kind, utc_now())).lastrowid
        for pid, decision in members.items():
            c.execute("INSERT INTO SimilarGroupMembers (group_id, photo_id, decision) VALUES (?, ?, ?)",
                      (gid, pid, decision))
    lib.db.write(add)


def test_reasons_name_the_photo_kept_instead(lib, ctx):
    keep, shot, copy, original, plain = (lib.photo(f"{n}.jpg") for n in ("keep", "shot", "copy", "orig", "plain"))
    lib.db.write(lambda c: c.execute("UPDATE PhotoFields SET title = 'Farmhouse' WHERE photo_id = ?", (keep,)))
    _group(lib, "similar", {keep: "keep", shot: "reject"})
    _group(lib, "duplicate", {original: None, copy: None})
    ratings.toggle_red_x(ctx, [shot, copy, plain])
    listed = ratings.list_red_x_photos(ctx)
    why = {r["photo_id"]: r for r in listed["reasons"]}
    assert [r["photo_id"] for r in listed["reasons"]] == [p["photo_id"] for p in listed["photos"]["items"]]
    assert (why[shot]["reason"], why[shot]["kept_photo_id"], why[shot]["kept_name"]) == ("similar", keep, "Farmhouse")
    assert (why[copy]["reason"], why[copy]["kept_photo_id"], why[copy]["kept_name"]) == ("copy", original, "orig.jpg")
    assert (why[plain]["reason"], why[plain]["kept_photo_id"]) == ("marked", None)
    assert why[plain]["marked"] and why[plain]["file_size"] > 0


def test_a_group_whose_every_photo_is_marked_is_plain_marked(lib, ctx):
    a, b = lib.photo("a.jpg"), lib.photo("b.jpg")
    _group(lib, "similar", {a: None, b: None})
    ratings.toggle_red_x(ctx, [a, b])
    assert {r["reason"] for r in ratings.list_red_x_photos(ctx)["reasons"]} == {"marked"}
