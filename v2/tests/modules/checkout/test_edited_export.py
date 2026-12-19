"""Export and check-out of an edited photo (CC-029): the copy looks as the photo does in the app,
"original" sends the archive file as it is, and approving a changed return takes the edits that went
out off the photo."""
from __future__ import annotations

from PIL import Image

from core.checkout import service as checkout
from core.shared import runtime
from tests.modules.checkout.conftest import sha
from tests.modules.images.edited_photo import TURNED_RIGHT, check_edited, check_exif, store_edits, write_photo

NAME = "2019-06-14_10-00-00.jpg"


def _export(ctx, lib, ids, folder, **kw):
    job = checkout.start_export(ctx, ids, str(folder), **kw)
    runtime.jobs().wait(job)
    result = runtime.engine().jobs.get_job(ctx, job)["result"]
    assert result["failed"] == [], result
    return result


def _edited(lib) -> int:
    pid = lib.photo()
    write_photo(lib.file(pid))
    store_edits(lib.db, pid)
    return pid


def test_export_draws_every_edit_and_keeps_exif_and_the_name(lib, ctx, tmp_path):
    pid = _edited(lib)
    before = sha(lib.file(pid))
    item = checkout.preview_export(ctx, [pid])["sample"][0]
    assert item["image_action"] == "copy_edited" and item["warnings"] == []
    _export(ctx, lib, [pid], tmp_path / "out", mode="original")          # nothing written into the copy
    check_edited(tmp_path / "out" / NAME)
    check_exif(tmp_path / "out" / NAME)
    _export(ctx, lib, [pid], tmp_path / "enriched")                     # the archive's knowledge written in
    check_edited(tmp_path / "enriched" / NAME)
    assert sha(lib.file(pid)) == before


def test_original_picture_is_the_archive_file_as_it_is(lib, ctx, tmp_path):
    pid = _edited(lib)
    item = checkout.preview_export(ctx, [pid], mode="original", picture="original")["sample"][0]
    assert item["image_action"] == "copy" and item["warnings"]
    _export(ctx, lib, [pid], tmp_path / "out", mode="original", picture="original")
    assert sha(tmp_path / "out" / NAME) == sha(lib.file(pid))


def test_an_unedited_photo_is_copied_byte_for_byte(lib, ctx, tmp_path):
    pid = lib.photo()
    write_photo(lib.file(pid), flag=6)                                   # the camera's own turn stays its flag
    lib.sql("UPDATE PhotoFields SET orientation = 6 WHERE photo_id = ?", (pid,))
    assert checkout.preview_export(ctx, [pid], mode="original")["sample"][0]["image_action"] == "copy"
    _export(ctx, lib, [pid], tmp_path / "out", mode="original")
    assert sha(tmp_path / "out" / NAME) == sha(lib.file(pid))


def test_a_bad_picture_choice_is_refused(lib, ctx, tmp_path):
    import pytest

    from core.contracts.errors import ErrorCode, ServiceError
    for call in (lambda: checkout.preview_export(ctx, [1], picture="raw"),  # type: ignore[arg-type]
                 lambda: checkout.start_export(ctx, [1], str(tmp_path), picture="raw")):  # type: ignore[arg-type]
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.INVALID_INPUT


def _check_out_and_edit_outside(ctx, lib, tmp_path, pid):
    _export(ctx, lib, [pid], tmp_path / "out", check_out=True, mode="original")
    cid = checkout.list_check_outs(ctx, photo_id=pid)["items"][0]["check_out_id"]
    copy = tmp_path / "out" / NAME
    with Image.open(copy) as img:                        # edited in another app: the picture changed
        img.load()
        exif = img.info.get("exif")
        img.transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(copy, "JPEG", exif=exif)
    runtime.jobs().wait(checkout.start_check_in(ctx, [cid]))
    assert checkout.get_check_out(ctx, cid)["outcome"] == "pixels_changed"
    return cid


def _record_calls(monkeypatch):
    from core.archive import standin as archive
    from core.edits import standin as edits
    calls: list = []
    monkeypatch.setattr(archive, "run_add_revision", lambda ctx, pid, root, rel, reason: calls.append("revision") or "h")
    monkeypatch.setattr(edits, "remove_edit", lambda ctx, pid, edit_id: calls.append(("remove", edit_id)))
    monkeypatch.setattr(edits, "update_orientation", lambda ctx, ids, q: calls.append(("turn", q)))
    return calls


def test_approving_a_returned_edited_copy_takes_its_edits_off(lib, ctx, tmp_path, monkeypatch):
    calls = _record_calls(monkeypatch)
    pid = _edited(lib)
    drawn = [r[0] for r in lib.db.query("SELECT id FROM PhotoEdits WHERE photo_id = ? ORDER BY position", (pid,))]
    cid = _check_out_and_edit_outside(ctx, lib, tmp_path, pid)
    assert checkout.approve_check_in(ctx, [cid]) == {"changed": 1, "failed": []}
    # the new file is upright with flag 1: turned right once (flag 6) needs three more turns right to show as 1
    assert calls == ["revision", ("remove", drawn[0]), ("remove", drawn[1]), ("turn", 3)]


def test_edits_and_turns_made_while_out_stay(lib, ctx, tmp_path, monkeypatch):
    calls = _record_calls(monkeypatch)
    pid = _edited(lib)
    drawn = [r[0] for r in lib.db.query("SELECT id FROM PhotoEdits WHERE photo_id = ? ORDER BY position", (pid,))]
    cid = _check_out_and_edit_outside(ctx, lib, tmp_path, pid)
    lib.sql("UPDATE PhotoFields SET orientation = 3 WHERE photo_id = ?", (pid,))      # one more turn right
    lib.sql("INSERT INTO PhotoEdits (photo_id, position, kind, params, request_id, created_timestamp) "
            "VALUES (?, 3, 'brightness', '{\"amount\": 10}', 'later', '2026-01-01T00:00:00Z')", (pid,))
    checkout.approve_check_in(ctx, [cid])
    assert calls == ["revision", ("remove", drawn[0]), ("remove", drawn[1]), ("turn", 3)]   # flag 3 -> 6


def test_an_original_check_out_keeps_the_edits(lib, ctx, tmp_path, monkeypatch):
    calls = _record_calls(monkeypatch)
    pid = _edited(lib)
    _export(ctx, lib, [pid], tmp_path / "out", check_out=True, picture="original")
    assert lib.db.query_one("SELECT orientation FROM PhotoFields WHERE photo_id = ?", (pid,))[0] == TURNED_RIGHT
    cid = checkout.list_check_outs(ctx, photo_id=pid)["items"][0]["check_out_id"]
    copy = tmp_path / "out" / NAME
    with Image.open(copy) as img:
        img.load()
        img.transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(copy, "JPEG", exif=img.info.get("exif"))
    runtime.jobs().wait(checkout.start_check_in(ctx, [cid]))
    checkout.approve_check_in(ctx, [cid])
    assert calls == ["revision"]


# --- CC-040: "has edits" is the edit state, so a turn alone counts and the camera's flag does not ---

def _preview_original(ctx, pid):
    return checkout.preview_export(ctx, [pid], mode="original", picture="original")["sample"][0]


def test_originals_warn_for_a_photo_only_turned(lib, ctx):
    pid = lib.photo()
    write_photo(lib.file(pid))
    lib.sql("UPDATE PhotoFields SET orientation = ? WHERE photo_id = ?", (TURNED_RIGHT, pid))   # turned, no instruction
    item = _preview_original(ctx, pid)
    assert item["image_action"] == "copy"
    assert item["warnings"] == ["The original picture goes out, without the edits made in the app"]
    assert checkout.preview_export(ctx, [pid], mode="original")["sample"][0]["image_action"] == "copy_edited"


def test_originals_do_not_warn_for_the_cameras_own_flag(lib, ctx):
    pid = lib.photo()
    write_photo(lib.file(pid), flag=6)
    lib.sql("UPDATE PhotoFields SET orientation = 6 WHERE photo_id = ?", (pid,))
    assert _preview_original(ctx, pid)["warnings"] == []


def test_originals_do_not_warn_once_a_turn_is_turned_back(lib, ctx):
    pid = lib.photo()
    write_photo(lib.file(pid), flag=6)
    lib.sql("UPDATE PhotoFields SET orientation = 3 WHERE photo_id = ?", (pid,))                # turned right
    assert _preview_original(ctx, pid)["warnings"]
    lib.sql("UPDATE PhotoFields SET orientation = 6 WHERE photo_id = ?", (pid,))                # and back
    assert _preview_original(ctx, pid)["warnings"] == []


def test_export_draws_a_turn_alone_and_a_straighten_alone_upright(lib, ctx, tmp_path):
    """CC-079: Export always writes the photo upright, quarter turns and straightening drawn in, in the copy
    only; the archive file is unchanged (Apply rotations is not needed to send a turned photo out)."""
    turned, level = lib.photo("2019-06-14_10-00-01.jpg"), lib.photo("2019-06-14_10-00-02.jpg", seed="level")
    for pid in (turned, level):
        write_photo(lib.file(pid))
    store_edits(lib.db, turned, edits=[])                                  # one turn right, nothing else
    store_edits(lib.db, level, orientation=1, edits=[("straighten", {"angle": 4.0})])
    before = {pid: sha(lib.file(pid)) for pid in (turned, level)}
    for pid, folder in ((turned, "t"), (level, "s")):
        assert checkout.preview_export(ctx, [pid])["sample"][0]["image_action"] == "copy_edited"
        _export(ctx, lib, [pid], tmp_path / folder, mode="original")
    with Image.open(tmp_path / "t" / "2019-06-14_10-00-01.jpg") as img:
        assert img.size == (300, 400) and int(img.getexif().get(0x0112) or 1) == 1
    with Image.open(tmp_path / "s" / "2019-06-14_10-00-02.jpg") as img:
        assert img.size[0] < 400 and int(img.getexif().get(0x0112) or 1) == 1     # corners cut to stay rectangular
    assert {pid: sha(lib.file(pid)) for pid in (turned, level)} == before


# --- CC-080: Turn photos upright for old photo frames ---

def test_upright_draws_the_cameras_flag_into_a_photo_without_edits(lib, ctx, tmp_path):
    pid = lib.photo()
    write_photo(lib.file(pid), flag=6)                                   # sideways on a frame that ignores the flag
    lib.sql("UPDATE PhotoFields SET orientation = 6 WHERE photo_id = ?", (pid,))   # the camera's own turn
    before = sha(lib.file(pid))
    for picture in ("edited", "original"):
        item = checkout.preview_export(ctx, [pid], mode="original", picture=picture, upright=True)["sample"][0]
        assert item["image_action"] == "copy_edited" and item["warnings"] == []
        _export(ctx, lib, [pid], tmp_path / picture, mode="original", picture=picture, upright=True)
        with Image.open(tmp_path / picture / NAME) as img:
            # stored turned (300 x 400) with flag 6; the copy is the picture as shown, flag 1
            assert img.size == (400, 300) and int(img.getexif().get(0x0112) or 1) == 1
    assert sha(lib.file(pid)) == before                                  # the archive file is never changed


def test_upright_leaves_an_upright_file_and_off_leaves_the_flag(lib, ctx, tmp_path):
    flat = lib.photo("2019-06-14_10-00-01.jpg")
    write_photo(lib.file(flat))                                          # flag 1 already: copied as it is
    _export(ctx, lib, [flat], tmp_path / "on", mode="original", upright=True)
    assert sha(tmp_path / "on" / "2019-06-14_10-00-01.jpg") == sha(lib.file(flat))
    turned = lib.photo("2019-06-14_10-00-02.jpg", seed="flag")
    write_photo(lib.file(turned), flag=6)
    lib.sql("UPDATE PhotoFields SET orientation = 6 WHERE photo_id = ?", (turned,))
    _export(ctx, lib, [turned], tmp_path / "off", mode="original")      # off (the default): byte for byte
    assert sha(tmp_path / "off" / "2019-06-14_10-00-02.jpg") == sha(lib.file(turned))


def test_upright_must_be_true_or_false(lib, ctx, tmp_path):
    import pytest

    from core.contracts.errors import ErrorCode, ServiceError
    with pytest.raises(ServiceError) as e:
        checkout.preview_export(ctx, [1], upright="yes")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT
