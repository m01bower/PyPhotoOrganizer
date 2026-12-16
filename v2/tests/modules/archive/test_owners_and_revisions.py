"""C5 CC-004: owners, new file revisions, pure folder moves and the hand-overs after filing."""
from __future__ import annotations

import json

import pytest

import core.places.service as places
import core.similar.service as similar
from core.archive import service as archive
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now
from core.shared import features
from core.shared.runtime import NotBuilt
from tests import photo_factory

from .conftest import sha


@pytest.fixture
def ctx():
    return RequestContext.new("test")


def _code(fn, *args):
    with pytest.raises(ServiceError) as e:
        fn(*args)
    return e.value.code


def _archived(lib, ctx, name="IMG_1.JPG", date="2019-06-14T10:00:00", **kw):
    sid = f"s-{name}"
    lib.session(sid)
    _, pid = lib.stage(sid, lib.photo(name, seed=name), date=date, **kw)
    while archive.run_file_step(ctx, sid)["remaining"]:
        pass
    return pid


def _current(lib, pid):
    return lib.db.query_one("SELECT * FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS "
                            "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash)", (pid,))


def _person(lib, name="Anna"):
    return lib.db.write(lambda c: c.execute("INSERT INTO People (name, is_operator, created_timestamp) "
                                            "VALUES (?, 0, ?)", (name, utc_now())).lastrowid)


# -- owners ----------------------------------------------------------------------------------

@pytest.mark.parametrize("review_on", [False, True])      # waiting photos get their owner too
def test_filing_gives_the_photo_its_sources_owner(lib, ctx, review_on):
    anna = _person(lib)
    src = lib.add_root("card", kind="source", position=None)
    lib.db.write(lambda c: c.execute("INSERT INTO SourceDirectories (root_id, order_index, added_date, owner_id) "
                                     "VALUES (?, 1, ?, ?)", (src, utc_now(), anna)))
    sid = lib.session("s1", review=review_on)
    s_hers, hers = lib.stage(sid, lib.photo("a.jpg", seed="a"))
    _, mine = lib.stage(sid, lib.photo("b.jpg", seed="b"))
    lib.db.write(lambda c: c.execute("UPDATE ImportStaging SET source_root_id = ? WHERE id = ?", (src, s_hers)))
    archive.run_file_step(ctx, sid)
    assert lib.staging(s_hers)["status"] == ("Queued" if review_on else "Archived")
    owners = dict(lib.db.query("SELECT photo_id, owner_id FROM PhotoIds"))
    assert owners == {hers: anna, mine: 1}


def test_set_photo_owner_is_one_audited_step(lib, ctx):
    anna = _person(lib)
    a, b = _archived(lib, ctx, "a.jpg"), _archived(lib, ctx, "b.jpg")
    assert archive.set_photo_owner(ctx, [a, b, a, 999], anna) == \
        {"changed": 2, "failed": [{"id": 999, "code": "NOT_FOUND", "reason": "no photo with that ID in the archive"}]}
    rows = lib.db.query("SELECT request_id, old_value, new_value FROM ChangeLog WHERE field = 'owner_id'")
    assert len(rows) == 2 and len({r[0] for r in rows}) == 1 and (rows[0][1], rows[0][2]) == ("1", str(anna))
    assert archive.set_photo_owner(ctx, [a], anna)["changed"] == 0
    assert _code(archive.set_photo_owner, ctx, [a], 77) is ErrorCode.NOT_FOUND
    assert _code(archive.set_photo_owner, ctx, [], anna) is ErrorCode.INVALID_INPUT


def test_marks_given_while_waiting_get_the_file_when_approved(lib, ctx):
    from core.jobs import service as jobs
    from core.shared import runtime
    sid = lib.session("w", review=True)
    _, pid = lib.stage(sid, lib.photo("a.jpg", seed="a"))
    archive.run_file_step(ctx, sid)
    assert lib.db.query_one("SELECT 1 FROM PhotoFields WHERE photo_id = ?", (pid,)) is not None   # while waiting
    lib.db.write(lambda c: c.execute("INSERT INTO TriageActions (file_hash, action_type, marked_timestamp, photo_id) "
                                     "VALUES (NULL, 'favorite', ?, ?)", (utc_now(), pid)))
    job = archive.approve_waiting_photos(ctx, [pid])
    assert runtime.jobs().wait(job) == "succeeded" and jobs.get_job(ctx, job)["result"]["changed"] == 1
    assert lib.db.query_one("SELECT file_hash FROM TriageActions WHERE photo_id = ?", (pid,))[0] == \
        _current(lib, pid)["file_hash"]


# -- revisions -------------------------------------------------------------------------------

@pytest.fixture
def prior(lib):
    return lib.add_root("prior", kind="prior_revision", position=None)


def _returned(lib, name, seed):
    lib.roots.setdefault("out", lib.add_root("out", kind="export", position=None))
    return photo_factory.make_photo(lib.tmp / "out" / name, seed=seed), name


def test_revision_chain_keeps_photo_and_prior_files(lib, ctx, prior):
    pid = _archived(lib, ctx)
    first = _current(lib, pid)
    first_bytes = lib.path("disk_a", first["relative_path"]).read_bytes()
    given, rel = _returned(lib, "edited.jpg", "edited")
    given_hash = sha(given)

    h1 = archive.run_add_revision(ctx, pid, lib.roots["out"], rel, "check_in")
    assert h1 == given_hash and given.is_file()                          # the given file stays where it was
    now = _current(lib, pid)
    assert (now["file_hash"], now["relative_path"], now["revised_photo"], now["revision_reason"]) == \
        (h1, first["relative_path"], first["file_hash"], "check_in")
    assert sha(lib.path("disk_a", now["relative_path"])) == h1
    old = lib.db.query_one("SELECT * FROM UniquePhotos WHERE file_hash = ?", (first["file_hash"],))
    assert old["root_id"] == prior and old["storage_type"] == "prior_revision"
    assert lib.path("prior", old["relative_path"]).read_bytes() == first_bytes
    assert lib.db.query_one("SELECT thumbnail_version FROM PhotoIds WHERE photo_id = ?", (pid,))[0] == 2

    rotated, rel2 = _returned(lib, "turned.jpg", "turned")
    h2 = archive.run_add_revision(ctx, pid, lib.roots["out"], rel2, "apply_rotations")
    chain = lib.db.query("SELECT file_hash, revised_photo, root_id FROM UniquePhotos WHERE photo_id = ? "
                         "ORDER BY rowid", (pid,))
    assert [(r[0], r[1]) for r in chain] == [(first["file_hash"], None), (h1, first["file_hash"]), (h2, h1)]
    assert [r[2] for r in chain] == [prior, prior, lib.roots["disk_a"]]
    priors = {lib.db.query_one("SELECT relative_path FROM UniquePhotos WHERE file_hash = ?", (h,))[0]
              for h in (first["file_hash"], h1)}
    assert len(priors) == 2                                              # the second one got a free name
    assert archive.run_add_revision(ctx, pid, lib.roots["out"], rel2, "apply_rotations") == h2   # same file
    logged = lib.db.query("SELECT new_value FROM ChangeLog WHERE field = 'file_hash' ORDER BY id")
    assert [json.loads(r[0])["reason"] for r in logged] == ["check_in", "apply_rotations"]


def test_revision_refusals(lib, ctx, prior):
    pid = _archived(lib, ctx)
    _, rel = _returned(lib, "edited.jpg", "edited")
    out = lib.roots["out"]
    assert _code(archive.run_add_revision, ctx, pid, out, "missing.jpg", "check_in") is ErrorCode.NOT_FOUND
    assert _code(archive.run_add_revision, ctx, 999, out, rel, "check_in") is ErrorCode.NOT_FOUND
    assert _code(archive.run_add_revision, ctx, pid, out, "/abs.jpg", "check_in") is ErrorCode.INVALID_INPUT
    assert _code(archive.run_add_revision, ctx, pid, out, rel, "other") is ErrorCode.INVALID_INPUT
    sid = lib.session("waiting", review=True)
    _, waiting = lib.stage(sid, lib.photo("w.jpg", seed="w"))
    archive.run_file_step(ctx, sid)
    assert _code(archive.run_add_revision, ctx, waiting, out, rel, "check_in") is ErrorCode.CONFLICT


def test_revision_without_prior_archive_changes_nothing(lib, ctx):
    pid = _archived(lib, ctx)
    before = _current(lib, pid)
    _, rel = _returned(lib, "edited.jpg", "edited")
    assert _code(archive.run_add_revision, ctx, pid, lib.roots["out"], rel, "check_in") is \
        ErrorCode.PRECONDITION_FAILED
    assert sha(lib.path("disk_a", before["relative_path"])) == before["file_hash"]
    assert [p.name for p in lib.path("disk_a", before["relative_path"]).parent.iterdir()] == \
        [before["relative_path"].rpartition("/")[2]]


def test_failed_record_puts_the_files_back(lib, ctx, prior, monkeypatch):
    from core.shared import audit_route
    pid = _archived(lib, ctx)
    before = _current(lib, pid)
    _, rel = _returned(lib, "edited.jpg", "edited")
    real = audit_route.record_change

    def boom(ctx_, conn, t, i, field, *a, **k):
        if field == "file_hash":
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, "boom")
        return real(ctx_, conn, t, i, field, *a, **k)
    monkeypatch.setattr(audit_route, "record_change", boom)
    with pytest.raises(ServiceError):
        archive.run_add_revision(ctx, pid, lib.roots["out"], rel, "replace_copy")
    assert sha(lib.path("disk_a", before["relative_path"])) == before["file_hash"]
    assert not any(p.is_file() for p in (lib.tmp / "prior").rglob("*"))
    assert _current(lib, pid)["file_hash"] == before["file_hash"]


# -- pure folder moves -----------------------------------------------------------------------

def test_move_archive_files_keeps_names_and_records(lib, ctx):
    a = _archived(lib, ctx, "a.jpg", date="2019-06-14T10:00:00", level=3)
    b = _archived(lib, ctx, "b.jpg", date="2019-06-14T11:00:00")
    ra, rb = _current(lib, a)["relative_path"], _current(lib, b)["relative_path"]
    r = archive.run_move_archive_files(ctx, [{"photo_id": a, "folder": "Old/June"},
                                             {"photo_id": b, "folder": "2019/06/14"},     # already there
                                             {"photo_id": 999, "folder": "x"},
                                             {"photo_id": b, "folder": "C:/x"}])
    assert r["changed"] == 1 and {f["id"]: f["code"] for f in r["failed"]} == {999: "NOT_FOUND", b: "INVALID_INPUT"}
    new = f"Old/June/{ra.rpartition('/')[2]}"
    assert _current(lib, a)["relative_path"] == new and lib.path("disk_a", new).is_file()
    assert not lib.path("disk_a", ra).exists()
    assert lib.db.query_one("SELECT relative_archive_path FROM UnreliableDates WHERE photo_id = ?", (a,))[0] == new
    assert tuple(lib.db.query_one("SELECT original_filename, renamed_filename FROM FileRenameHistory")) == (ra, new)
    assert lib.db.query_one("SELECT old_value, new_value FROM ChangeLog WHERE field = 'relative_path'")[1] == \
        json.dumps(new)
    lib.path("disk_a", f"Old/June/{rb.rpartition('/')[2]}").write_bytes(b"someone else")
    clash = archive.run_move_archive_files(ctx, [{"photo_id": b, "folder": "Old/June"}])
    assert clash["changed"] == 0 and clash["failed"][0]["code"] == "CONFLICT"
    assert lib.path("disk_a", rb).is_file()


# -- hand-overs ------------------------------------------------------------------------------

@pytest.mark.parametrize("review_on,setting,expect_similar", [(False, 1, True), (True, 1, False), (False, 0, False)])
def test_finish_hands_over_places_and_similar(lib, ctx, monkeypatch, review_on, setting, expect_similar):
    seen = {"places": [], "similar": []}
    monkeypatch.setattr(places, "run_record_import_places",
                        lambda ctx, sid: seen["places"].append(sid) or {"changed": 0, "failed": []})
    monkeypatch.setattr(similar, "start_find_similar",
                        lambda ctx, scope="archive", date_from=None, date_to=None, photo_ids=None:
                        seen["similar"].append((scope, photo_ids)) or 1)
    lib.db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET similar_on_import = ? WHERE id = 1", (setting,)))
    sid = lib.session("s1", review=review_on)
    _, pid = lib.stage(sid, lib.photo("a.jpg", seed="a"))
    archive.run_file_step(ctx, sid)
    assert archive.run_finish_step(ctx, sid)["failed"] == []
    assert seen["places"] == [sid]
    assert seen["similar"] == ([("photos", [pid])] if expect_similar else [])


def test_finish_goes_on_while_places_and_similar_are_not_built(lib, ctx, monkeypatch):
    def not_built(name):
        def fn(*a, **k):
            raise NotBuilt(name)
        return fn
    monkeypatch.setattr(places, "run_record_import_places", not_built("places.run_record_import_places"))
    monkeypatch.setattr(similar, "start_find_similar", not_built("similar.start_find_similar"))
    assert features.is_on(lib.db, "similar_photos")
    sid = lib.session("s1")
    lib.stage(sid, lib.photo("a.jpg", seed="a"))
    archive.run_file_step(ctx, sid)
    assert archive.run_finish_step(ctx, sid)["failed"] == []
    assert lib.db.query_one("SELECT 1 FROM ChangeLog WHERE target_type = 'import_session'") is not None
