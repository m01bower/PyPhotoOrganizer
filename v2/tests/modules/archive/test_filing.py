"""C5 filing at import, end to end from prepared staging rows, with real photo files."""
from __future__ import annotations

import json

import pytest

import core.albums.service as albums
import core.filewriter.service as filewriter
from core.archive import service as archive
from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError

from .conftest import sha


@pytest.fixture
def ctx():
    return RequestContext.new("import")


def _make_album(lib, sid, on):
    """The import's "Make an album from its folders" choice, as C1 keeps it in the session's notes (CC-064)."""
    lib.db.write(lambda c: c.execute("UPDATE ImportSession SET notes = ? WHERE session_id = ?",
                                     (json.dumps({"make_album": on}), sid)))


def _file_all(ctx, sid):
    failed = []
    while True:
        p = archive.run_file_step(ctx, sid, limit=2)
        failed += p["failed"]
        if p["remaining"] == 0:
            return failed


def test_session_filed_into_date_folders_with_dated_names(lib, ctx, monkeypatch):
    made = []
    monkeypatch.setattr(albums, "create_folder_tree_album",
                        lambda ctx, sid, folder, name=None, add_to=None: made.append((folder, name)) or {"album_id": 7})
    queued = []
    monkeypatch.setattr(filewriter, "run_queue_writes",
                        lambda ctx, ids, fields: queued.append((sorted(ids), fields)) or {"changed": 0, "failed": []})
    sid = lib.session("2024-07-01_090000")
    _make_album(lib, sid, True)
    day = lib.photo("Homes/Spain/IMG_1.JPG", taken="2019-06-14 10:00:00")
    month = lib.photo("Homes/Old/scan.jpg", taken=None)
    none = lib.photo("Homes/Old/unknown.jpg", taken=None)
    before = {p: sha(p) for p in (day, month, none)}
    s1, p1 = lib.stage(sid, day)
    s2, p2 = lib.stage(sid, month, date="1987-08", precision="month", level=3)
    s3, p3 = lib.stage(sid, none, date=None, precision=None, level=None)

    assert _file_all(ctx, sid) == []
    for path, rel in [(day, "2019/06/14/2019-06-14-100000.jpg"), (month, "1987/08/00/1987-08-00-000000.jpg"),
                      (none, "0000/00/00/0000-00-00-000000.jpg")]:
        assert sha(lib.path("disk_a", rel)) == before[path]
    assert {p: sha(p) for p in before} == before                       # sources untouched
    for s in (s1, s2, s3):
        assert (lib.staging(s)["status"], lib.staging(s)["step"]) == ("Archived", "filed")
    u = lib.db.query_one("SELECT * FROM UniquePhotos WHERE photo_id = ?", (p2,))
    assert (u["create_year"], u["create_month"], u["create_day"], u["date_precision"]) == ("1987", "08", "00", "month")
    assert u["file_name"] == "scan.jpg" and u["root_id"] == lib.roots["disk_a"]
    flags = {r[0]: (r[1], r[2]) for r in lib.db.query("SELECT photo_id, flag_reason, review_status FROM UnreliableDates")}
    assert flags == {p2: ("date_level_3", "Pending"), p3: ("date_level_5", "Pending")}
    folder = lib.db.query_one("SELECT folder_path, is_original, source_device FROM PhotoFolders WHERE photo_id = ?",
                              (p1,))
    assert tuple(folder) == (str(lib.tmp / "card/Homes/Spain"), 1, "Card")
    fields = lib.db.query_one("SELECT camera_model, taken_local FROM PhotoFields WHERE photo_id = ?", (p1,))
    assert tuple(fields) == ("EOS 80D", "2019-06-14T10:00:00")
    asked = {f: sorted(i for ids, fs in queued if fs == [f] or f in fs for i in ids) for f in ("photo_id", "date")}
    assert asked == {"photo_id": [p1, p2, p3], "date": [p1]}             # no date written while it needs a look

    result = archive.run_finish_step(ctx, sid)
    assert result["failed"] == [] and made == [(str(lib.tmp / "card/Homes"), "Card")]
    entry = lib.db.query("SELECT new_value FROM ChangeLog WHERE target_type = 'import_session' AND target_id = ?", (sid,))
    assert len(entry) == 1 and json.loads(entry[0][0])["added"] == 3 and json.loads(entry[0][0])["album_id"] == 7
    archive.run_finish_step(ctx, sid)                                   # a second call records nothing more
    assert len(lib.db.query("SELECT 1 FROM ChangeLog WHERE target_type = 'import_session'")) == 1


def test_name_clash_gets_numbered_and_names_off_keeps_original(lib, ctx):
    sid = lib.session("s1")
    a = lib.photo("a/IMG_1.JPG", seed="a")
    b = lib.photo("b/IMG_1.JPG", seed="b")
    lib.stage(sid, a)
    lib.stage(sid, b)
    _file_all(ctx, sid)
    assert sorted(p.name for p in lib.path("disk_a", "2019/06/14").iterdir()) == \
        ["2019-06-14-100000-1.jpg", "2019-06-14-100000.jpg"]

    lib.db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = '[]' WHERE id = 1"))
    sid2 = lib.session("s2")
    c = lib.photo("c/IMG_1.JPG", seed="c")
    lib.stage(sid2, c)
    _file_all(ctx, sid2)
    assert lib.path("disk_a", "2019/06/14/IMG_1.JPG").is_file()


def test_copies_not_kept_add_also_found_in(lib, ctx):
    sid = lib.session("s1")
    kept = lib.photo("one/IMG.JPG", seed="x")
    copy = lib.photo("two/IMG.JPG", seed="x")
    _, pid = lib.stage(sid, kept)
    lib.stage(sid, copy, kept=False, photo_id=pid, status="NotKept")
    _file_all(ctx, sid)
    rows = {r[0].rsplit("/", 1)[1]: r[1] for r in
            lib.db.query("SELECT folder_path, is_original FROM PhotoFolders WHERE photo_id = ?", (pid,))}
    assert rows == {"one": 1, "two": 0}
    assert lib.db.query_one("SELECT COUNT(*) FROM UniquePhotos")[0] == 1


def test_a_copy_that_does_not_match_fails_and_leaves_nothing(lib, ctx):
    sid = lib.session("s1")
    p = lib.photo("IMG.JPG")
    st, _ = lib.stage(sid, p, file_hash="0" * 64)
    failed = _file_all(ctx, sid)
    assert [f["code"] for f in failed] == ["EXTERNAL_FAILED"]
    assert lib.staging(st)["step"] == "failed" and "changed while it was being imported" in lib.staging(st)["problem"]
    assert list(lib.path("disk_a", "2019/06/14").iterdir()) == []
    assert lib.db.query_one("SELECT COUNT(*) FROM UniquePhotos")[0] == 0


def test_fill_limit_moves_to_next_disk_and_a_year_stays_on_its_disk(lib, ctx):
    lib.db.write(lambda c: c.execute("UPDATE StorageRoots SET fill_limit_pct = 1"))
    lib.add_root("disk_b", position=2)
    sid = lib.session("s1")
    lib.stage(sid, lib.photo("a.jpg", seed="a"))
    _file_all(ctx, sid)
    assert lib.path("disk_b", "2019/06/14/2019-06-14-100000.jpg").is_file()
    lib.db.write(lambda c: c.execute("UPDATE StorageRoots SET fill_limit_pct = NULL"))
    sid2 = lib.session("s2")
    lib.stage(sid2, lib.photo("b.jpg", seed="b"), date="2019-01-01T08:00:00")
    lib.stage(sid2, lib.photo("c.jpg", seed="c"), date="2020-01-01T08:00:00")
    _file_all(ctx, sid2)
    assert lib.path("disk_b", "2019/01/01/2019-01-01-080000.jpg").is_file()    # 2019 already lives on disk B
    assert lib.path("disk_a", "2020/01/01/2020-01-01-080000.jpg").is_file()


def test_spot_check_samples_good_photos(lib, ctx):
    lib.db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET spot_check_rate = 1 WHERE id = 1"))
    sid = lib.session("s1")
    lib.stage(sid, lib.photo("a.jpg"))
    _file_all(ctx, sid)
    assert lib.db.query_one("SELECT flag_reason, review_status FROM UnreliableDates")[:] == ("spot_check", "Pending")


def test_move_deletes_only_verified_originals_at_the_end(lib, ctx, monkeypatch):
    monkeypatch.setattr(albums, "create_folder_tree_album", lambda *a, **k: {"album_id": 1})
    sid = lib.session("move", mode="move")
    good = lib.photo("m/good.jpg", seed="g")
    bad = lib.photo("m/bad.jpg", seed="b")
    lib.stage(sid, good)
    lib.stage(sid, bad, file_hash="f" * 64)
    _file_all(ctx, sid)
    assert good.exists() and bad.exists()                               # nothing deleted while filing
    result = archive.run_finish_step(ctx, sid)
    assert result["done"] == 1 and not good.exists() and bad.exists()
    assert lib.db.query_one("SELECT SUM(original_deleted) FROM ImportStaging")[0] == 1


def test_move_waits_until_every_file_is_done(lib, ctx):
    sid = lib.session("move", mode="move")
    good = lib.photo("good.jpg")
    lib.stage(sid, good)
    lib.stage(sid, lib.photo("late.jpg", seed="late"), step="scored")      # still with an earlier step
    _file_all(ctx, sid)
    result = archive.run_finish_step(ctx, sid)
    assert good.exists() and result["done"] == 0 and result["failed"][0]["code"] == "CONFLICT"


def test_copy_never_deletes(lib, ctx):
    sid = lib.session("copy")
    p = lib.photo("keep.jpg")
    lib.stage(sid, p)
    _file_all(ctx, sid)
    archive.run_finish_step(ctx, sid)
    assert p.exists()


def test_unknown_session_is_not_found(lib, ctx):
    for fn in (archive.run_file_step, archive.run_finish_step):
        with pytest.raises(ServiceError) as e:
            fn(ctx, "nope")
        assert e.value.code == "NOT_FOUND"


@pytest.mark.parametrize("notes", [False, None])
def test_no_folder_tree_album_unless_the_operator_asked(lib, ctx, monkeypatch, notes):    # CC-064
    made = []
    monkeypatch.setattr(albums, "create_folder_tree_album", lambda *a, **k: made.append(a) or {"album_id": 7})
    sid = lib.session("tree-off")
    if notes is not None:
        _make_album(lib, sid, notes)
    lib.stage(sid, lib.photo("Trips/Tuscany/a.jpg", seed="a"))
    lib.stage(sid, lib.photo("Trips/Rome/b.jpg", seed="b"))
    _file_all(ctx, sid)
    assert archive.run_finish_step(ctx, sid)["failed"] == [] and made == []
    entry = lib.db.query_one("SELECT new_value FROM ChangeLog WHERE target_type = 'import_session' AND target_id = ?",
                             (sid,))
    assert json.loads(entry[0])["album_id"] is None and json.loads(entry[0])["added"] == 2
    assert lib.db.query_one("SELECT COUNT(*) FROM PhotoTags WHERE origin = 'album'")[0] == 0
