"""CC-006: the scan keeps a sidecar over the inline limit out of the database and out of memory; it
records the sidecar's place in the source root, its SHA-256 and size."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from core.imports import service as imports
from core.shared import runtime
from core.shared.sidecars import INLINE_LIMIT
from tests.photo_factory import make_photo, make_sidecar

BIG = 5 * 1024 * 1024


def test_large_sidecars_are_recorded_by_place_not_bytes(engine, ctx, tmp_path, monkeypatch):
    root = tmp_path / "Editing app"
    photo = make_photo(root / "Trip" / "IMG_1.jpg")
    make_sidecar(photo, "xmp", **{"xmp:Rating": 4})
    big = root / "Trip" / "IMG_1.myb"
    big.write_bytes(os.urandom(BIG))
    alone = root / "Trip" / "IMG_9.myb"                    # a sidecar with no photo
    alone.write_bytes(os.urandom(BIG))
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (big, alone)}
    original = Path.read_bytes

    def guarded(self: Path) -> bytes:                       # nothing big is read whole
        assert self.suffix != ".myb", f"{self} was read into memory"
        return original(self)
    monkeypatch.setattr(Path, "read_bytes", guarded)

    rid = imports.add_import_source(ctx, str(root), name="Editing app", kind="folder")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid}]})
    assert runtime.jobs().wait(job) == "succeeded"

    rows = {Path(r["source_path"]).name: r for r in engine.query("SELECT * FROM Sidecars")}
    for name, link in (("IMG_1.myb", "locked"), ("IMG_9.myb", "none")):
        r = rows[name]
        assert r["content"] is None and r["size"] == BIG and r["sha256"] == hashes[name]
        assert (r["root_id"], r["relative_path"], r["link_strength"]) == (rid, f"Trip/{name}", link)
    xmp = rows["IMG_1.xmp"]
    assert xmp["content"] is not None and xmp["root_id"] is None and xmp["relative_path"] is None
    assert engine.query_one("SELECT COUNT(*) FROM Sidecars WHERE length(content) > ?", (INLINE_LIMIT,))[0] == 0
    assert engine.path.stat().st_size < BIG                 # the database stays small
