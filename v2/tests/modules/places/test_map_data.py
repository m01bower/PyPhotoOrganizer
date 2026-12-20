"""What the app says about the map's own files (CC-087): an installed app without the world map said "built in,
up to date, 0 bytes" and showed an empty map."""
from __future__ import annotations

from core.places import _files, service as places
from core.shared import runtime
from tests import real_import


def test_map_storage_tells_the_truth_about_missing_files(tmp_path, ctx, monkeypatch):
    real_import.start(tmp_path / "real")
    try:
        monkeypatch.setattr(_files, "maps_folder", lambda: tmp_path / "maps")
        monkeypatch.setattr(_files, "pmtiles_command", lambda: "/usr/bin/pmtiles")
        world = places.list_map_areas(ctx)["items"][0]
        assert world["area_id"] == "world" and world["status"] == "missing" and world["size_bytes"] == 0
        assert places.get_map_data(ctx) == {"world_map": False, "place_names": False, "map_labels": False,
                                            "can_add_areas": True}

        for name in ("world.pmtiles", "geonames/cities1000.txt", "fonts/Noto Sans Regular/0-255.pbf"):
            path = tmp_path / "maps" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * 10)
        world = places.list_map_areas(ctx)["items"][0]
        assert world["status"] == "built_in" and world["size_bytes"] == 10
        assert places.get_map_data(ctx) == {"world_map": True, "place_names": True, "map_labels": True,
                                            "can_add_areas": True}
    finally:
        runtime.stop_engine()
