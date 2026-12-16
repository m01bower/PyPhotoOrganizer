"""CC-006: a sidecar kept as a file (content NULL) is exported from its file, and the exported and
checked-in versions of a large one are recorded by place, not bytes."""
from __future__ import annotations

import hashlib
import os

from core.checkout import service as checkout
from core.db.connection import utc_now
from core.shared import runtime
from core.shared.sidecars import INLINE_LIMIT
from tests.modules.checkout.conftest import ARCHIVE

BIG = 5 * 1024 * 1024


def _wait(ctx, job_id):
    runtime.jobs().wait(job_id)
    return runtime.engine().jobs.get_job(ctx, job_id)["result"]


def test_a_large_sidecar_goes_out_from_its_file_and_comes_back_by_place(lib, ctx, tmp_path):
    pid = lib.photo("IMG_1.CR2", data=b"raw bytes" * 100)
    data = os.urandom(BIG)
    (lib.archive / "2019" / "IMG_1.aae").write_bytes(data)
    lib.sql("INSERT INTO Sidecars (photo_id, source_path, kind, link_strength, content, sha256, size, read_timestamp, "
            "root_id, relative_path) VALUES (?, 'Cards/IMG_1.aae', 'aae', 'locked', NULL, ?, ?, ?, ?, '2019/IMG_1.aae')",
            (pid, hashlib.sha256(data).hexdigest(), BIG, utc_now(), ARCHIVE))
    result = _wait(ctx, checkout.start_export(ctx, [pid], str(tmp_path / "out"), check_out=True,
                                              sidecar_formats=["xmp", "aae"]))
    assert result["failed"] == []
    out = tmp_path / "out" / "IMG_1.aae"
    assert out.read_bytes() == data
    exported = lib.db.query_one("SELECT * FROM Sidecars WHERE version_kind = 'exported'")
    assert exported["content"] is None and exported["relative_path"] == "IMG_1.aae" and exported["size"] == BIG

    out.write_bytes(os.urandom(BIG))                            # edited elsewhere
    cid = checkout.list_check_outs(ctx, photo_id=pid)["items"][0]["check_out_id"]
    _wait(ctx, checkout.start_check_in(ctx, [cid]))
    back = lib.db.query_one("SELECT * FROM Sidecars WHERE version_kind = 'checked_in'")
    assert back["content"] is None and back["relative_path"] == "IMG_1.aae"
    assert back["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    assert lib.db.query_one("SELECT COUNT(*) FROM Sidecars WHERE length(content) > ?", (INLINE_LIMIT,))[0] == 0
