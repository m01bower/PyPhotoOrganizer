"""CC-058: export recreates a sidecar only from what the database keeps of it; a .myb (a bundle of
pictures) is never written, a large .xmp goes out without its embedded pictures, and the exported and
checked-in versions are absorbed like any sidecar (no file place is recorded)."""
from __future__ import annotations

import base64
import hashlib
import io
import os
import zipfile

from core.checkout import service as checkout
from core.db.connection import utc_now
from core.shared import runtime, sidecars
from core.shared.sidecars import INLINE_LIMIT

BIG = 300 * 1024


def _wait(ctx, job_id):
    runtime.jobs().wait(job_id)
    return runtime.engine().jobs.get_job(ctx, job_id)["result"]


def _xmp_with_thumbnail() -> bytes:
    thumb = base64.b64encode(os.urandom(BIG)).decode()
    return ('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:xmpGImg="http://ns.adobe.com/xap/1.0/g/img/"'
            ' xmp:Rating="4"><xmp:Thumbnails><rdf:Alt><rdf:li><xmpGImg:image>' + thumb +
            '</xmpGImg:image></rdf:li></rdf:Alt></xmp:Thumbnails></rdf:Description></rdf:RDF></x:xmpmeta>').encode()


def _myb() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("IMG_1.jpg", os.urandom(BIG))
        z.writestr("Adjustments.plist", b"<plist/>")
    return buf.getvalue()


def test_export_writes_what_is_kept_and_never_a_bundle(lib, ctx, tmp_path):
    pid = lib.photo("IMG_1.CR2", data=b"raw bytes" * 100)
    src = tmp_path / "src"
    src.mkdir()
    (src / "IMG_1.xmp").write_bytes(_xmp_with_thumbnail())
    (src / "IMG_1.myb").write_bytes(_myb())
    for name, kind in (("IMG_1.xmp", "xmp"), ("IMG_1.myb", "myb")):
        a = sidecars.absorb(src / name, kind)
        assert a.dropped and a.content is not None and len(a.content) < 4096
        lib.sql("INSERT INTO Sidecars (photo_id, source_path, kind, link_strength, content, sha256, size, "
                "read_timestamp, dropped) VALUES (?, ?, ?, 'locked', ?, ?, ?, ?, ?)",
                (pid, f"Cards/{name}", kind, a.content, a.sha256, a.size, utc_now(), a.dropped))
    result = _wait(ctx, checkout.start_export(ctx, [pid], str(tmp_path / "out"), check_out=True,
                                              sidecar_formats=["xmp", "aae"]))
    assert result["failed"] == []
    out = tmp_path / "out"
    assert sorted(p.name for p in out.iterdir()) == ["IMG_1.CR2", "IMG_1.xmp"]     # no .myb
    written = (out / "IMG_1.xmp").read_bytes()
    assert b"xmpGImg:image" in written and len(written) < 8192                        # its picture taken out
    exported = lib.db.query_one("SELECT * FROM Sidecars WHERE version_kind = 'exported'")
    assert exported["root_id"] is None and exported["relative_path"] is None and exported["content"] is not None

    (out / "IMG_1.xmp").write_bytes(_xmp_with_thumbnail())                            # edited elsewhere
    cid = checkout.list_check_outs(ctx, photo_id=pid)["items"][0]["check_out_id"]
    _wait(ctx, checkout.start_check_in(ctx, [cid]))
    back = lib.db.query_one("SELECT * FROM Sidecars WHERE version_kind = 'checked_in'")
    assert back["relative_path"] is None and back["dropped"].startswith("1 picture")
    assert back["sha256"] == hashlib.sha256((out / "IMG_1.xmp").read_bytes()).hexdigest()
    assert lib.db.query_one("SELECT COUNT(*) FROM Sidecars WHERE length(content) > ?", (INLINE_LIMIT,))[0] == 0
