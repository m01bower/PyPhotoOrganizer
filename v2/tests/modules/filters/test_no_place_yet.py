"""CC-096: the built-in "No place yet" list: photos without an approved place (a suggestion is not a place)."""
from __future__ import annotations

from core.db.connection import utc_now
from core.filters import service as filters
from core.shared import runtime
from tests.modules.filters import library


def test_no_place_yet_lists_photos_without_an_approved_place(engine_db, ctx):
    def build(c):
        library.add_photo(c, 1, taken="2019-06-14T10:00:00", latlon=(36.7, -3.8))         # camera GPS
        library.add_photo(c, 2, taken="2019-06-14T10:10:00", place=("Spain", "Andalusia", "Nerja"))
        library.add_photo(c, 3, taken="2019-06-14T10:20:00")                              # nothing
        library.add_photo(c, 4, taken="2019-06-14T10:30:00")                              # only a suggestion
        c.execute("INSERT INTO PhotoGPS (photo_id, latitude, longitude, precision, status, method, created_timestamp) "
                  "VALUES (4, 36.7, -3.8, 'estimated', 'suggested', 'neighbour', ?)", (utc_now(),))
    runtime.db().write(build)
    nodes = {n["node_ref"]: n for n in filters.list_tree_nodes(ctx, "library")["items"]}
    assert nodes["library:no_place"]["label"] == "No place yet"
    assert nodes["library:no_place"]["count"] == 2
    f = filters.get_node_filter(ctx, "library:no_place")
    ids = sorted(p["photo_id"] for p in filters.list_photos(ctx, f, page_size=50)["items"])
    assert ids == [3, 4]
