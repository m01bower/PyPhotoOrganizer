"""CC-058 with the real engine: iPhone edits become this app's "From iPhone" edits at import, no sidecar
is written into the archive, the iPhone's edited copies are not photos, a re-import updates only the
iPhone's edits (or asks in Needs review), and the start-up step absorbs sidecars recorded as files.
Every file here is made up (tests/modules/edits/iphone_kit.py)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from core.contracts.errors import ServiceError
from core.db import create_database
from core.db.connection import open_database, utc_now
from core.edits import service as edits
from core.imports import _absorb, service as imports
from core.shared import fakes, runtime, sidecars, storage
from tests import real_import
from tests.modules.edits.iphone_kit import myb, record, save_jpeg, textured
from tests.modules.imports.conftest import add_archive_root

SIZE = (1200, 900)


@pytest.fixture
def real(tmp_path):
    fakes.reset()
    runtime.start_engine(create_database(tmp_path / "lib.db"), standins=set())
    add_archive_root(runtime.db(), tmp_path / "archive")
    yield tmp_path
    runtime.stop_engine()


def _import(ctx, folder: Path) -> tuple[str, dict]:
    try:
        rid = imports.add_import_source(ctx, str(folder), name=folder.name, kind="card")["root_id"]
    except ServiceError as e:                                              # imported before: the same source
        rid = e.details["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid}], "skip_folder_names": []})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    real_import.wait_for_background_jobs(job)                              # the file write job it started
    sid = runtime.db().query_one("SELECT session_id FROM ImportSession WHERE job_id = ? ORDER BY rowid DESC",
                                 (job,))[0]
    return sid, imports.get_import_session(ctx, sid)["totals"]


def _pid(name: str) -> int:
    return runtime.db().query_one("SELECT photo_id FROM ImportStaging WHERE source_path LIKE ? AND photo_id IS NOT "
                                  "NULL ORDER BY id DESC", ("%/" + name,))[0]


def _kinds(ctx, pid: int) -> list[tuple[str, bool]]:
    return [(e["kind"], e["from_iphone"]) for e in edits.get_edits(ctx, pid)["edits"]]


def _crop(ctx, pid: int) -> tuple[float, ...]:
    [c] = [e["params"] for e in edits.get_edits(ctx, pid)["edits"] if e["kind"] == "crop"]
    return tuple(round(c[k], 2) for k in ("left", "top", "right", "bottom"))


def _archive_files(tmp: Path) -> list[str]:
    return sorted(p.suffix.lower() for p in (tmp / "archive").rglob("*")           # the folder's mark aside
                  if p.is_file() and p.name != storage.FOLDER_MARK)


def _hashes(folder: Path) -> dict[str, str]:
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()}


def _phone(folder: Path, edited: bool = True) -> Path:
    """IMG_0001: an .AAE crop and its edited copy IMG_E0001; IMG_0002: a .myb with Adjustments.plist (a
    turn and Vivid), FullSizeRender and a Live Photo video; IMG_0003: only an edited copy (no record)."""
    one = save_jpeg(textured(SIZE, 1), folder / "IMG_0001.JPG", "2021:05:01 10:00:00")
    (folder / "IMG_0001.AAE").write_bytes(record(crop=(120, 90, 600, 450), looks=("SmartTone",)))
    save_jpeg(textured(SIZE, 1).crop((120, 360, 720, 810)), folder / "IMG_E0001.JPG", "2021:05:01 10:00:00")
    two = save_jpeg(textured(SIZE, 2), folder / "IMG_0002.JPG", "2021:05:02 10:00:00")
    myb(folder / "IMG_0002.myb", two, plist=record(orientation=6, effect="3DVivid"),
        render=textured(SIZE, 2).transpose(5), render_taken="2021:05:02 10:00:00", video=os.urandom(300_000))
    three = textured(SIZE, 3)
    save_jpeg(three, folder / "IMG_0003.JPG", "2021:05:03 10:00:00")
    save_jpeg(three.crop((0, 0, 900, 900)), folder / "IMG_E0003.JPG")
    assert one.exists()
    if not edited:      # the records only: what CC-058's "From iPhone" edits are for (CC-093)
        for name in ("IMG_E0001.JPG", "IMG_0002.myb", "IMG_E0003.JPG"):
            (folder / name).unlink()
    return folder


def test_an_import_makes_iphone_edits_and_writes_no_sidecar(real, ctx):
    """The records alone (no edited picture): CC-058's "From iPhone" edits over the original."""
    card = _phone(real / "phone", edited=False)
    before = _hashes(card)
    sid, totals = _import(ctx, card)
    assert _hashes(card) == before                                         # the originals are only read
    assert _archive_files(real) == [".jpg"] * 3                            # no sidecar
    p1 = _pid("IMG_0001.JPG")
    assert _kinds(ctx, p1) == [("crop", True)] and _crop(ctx, p1) == (0.1, 0.4, 0.6, 0.9)
    e1 = edits.get_edits(ctx, p1)
    assert e1["iphone"] == {"notes": ["Light"], "how": "record", "question": None}
    assert e1["edits"][0]["name"].endswith("From iPhone")


def _versions(pid: int) -> list[tuple]:
    """(where, is the edited picture) of the photo's earlier file kept in Prior revisions and its edited version."""
    return [tuple(r) for r in runtime.db().query(
        "SELECT storage_type, revision_reason IS 'edited_version' FROM UniquePhotos WHERE photo_id = ? AND storage_type = 'prior_revision' "
        "OR photo_id = ? AND revision_reason = 'edited_version' ORDER BY rowid", (pid, pid))]


def test_edited_pictures_become_versions_of_their_photos(real, ctx):           # CC-093
    card = _phone(real / "phone")
    before = _hashes(card)
    sid, totals = _import(ctx, card)
    assert _hashes(card) == before                                         # the originals are only read
    db = runtime.db()
    names = [r[0] for r in db.query("SELECT source_path FROM ImportStaging WHERE photo_id IS NOT NULL")]
    assert not [n for n in names if "IMG_E" in n]                          # IMG_E* is never a photo of its own
    assert db.query_one("SELECT COUNT(DISTINCT photo_id) FROM UniquePhotos")[0] == 3
    assert totals["iphone_edited_copies"] == 3                             # two IMG_E files, one FullSizeRender
    p1, p2, p3 = _pid("IMG_0001.JPG"), _pid("IMG_0002.JPG"), _pid("IMG_0003.JPG")
    for pid in (p1, p2, p3):                    # the original kept untouched in Prior revisions, the edit shown
        assert _versions(pid) == [("prior_revision", 0), ("archive", 1)]
        assert edits.get_edits(ctx, pid)["edits"] == []                    # the iPhone's crop is in the picture
    prior = db.query_one("SELECT file_hash FROM UniquePhotos WHERE photo_id = ? AND storage_type = 'prior_revision'",
                         (p1,))[0]
    assert prior == hashlib.sha256((card / "IMG_0001.JPG").read_bytes()).hexdigest()
    assert edits.get_edits(ctx, p2)["quarter_turns"] == 0                  # the FullSizeRender is upright
    assert db.query_one("SELECT COUNT(*) FROM Sidecars WHERE root_id IS NOT NULL AND dropped IS NULL")[0] == 0
    assert db.query_one("SELECT MAX(length(content)) FROM Sidecars")[0] < 8192   # the database stays small
    note = db.query_one("SELECT dropped FROM Sidecars WHERE kind = 'myb'")[0]
    assert note.startswith("2 pictures") and "1 video" in note and "edited on the iPhone" in note
    lines = imports.list_metadata_evidence(ctx, p2)["items"]
    assert ("iPhoneEdit", "AdjustmentTimestamp") in {(r["tag_group"], r["tag_name"]) for r in lines}
    dates = [r[0] for r in db.query("SELECT date_value FROM DateEvidence WHERE photo_id = ?", (p2,))]
    assert dates and not [d for d in dates if d.startswith("2023")]       # 2023: the record's edit time
    left = imports.list_left_out_files(ctx, sid)["items"]
    assert not [f for f in left if f["why"] == "edited_copy"]              # kept now, not left out

    _, again = _import(ctx, card)                                          # a re-import knows them: no change
    for pid in (p1, p2, p3):
        assert _versions(pid) == [("prior_revision", 0), ("archive", 1)]


def test_a_reimport_updates_only_the_iphone_edits(real, ctx):
    card = _phone(real / "phone", edited=False)
    _import(ctx, card)
    p1 = _pid("IMG_0001.JPG")
    edits.add_edit(ctx, [p1], {"kind": "brightness", "params": {"amount": 20}})   # the operator's own edit
    _, again = _import(ctx, card)                                          # the same files: nothing changes
    assert again["iphone_edits_updated"] == 0 and _crop(ctx, p1) == (0.1, 0.4, 0.6, 0.9)

    (card / "IMG_0001.AAE").write_bytes(record(crop=(0, 0, 600, 900)))     # edited again on the iPhone
    _, totals = _import(ctx, card)
    assert totals["iphone_edits_updated"] == 1 and totals["iphone_edits_to_check"] == 0
    assert _crop(ctx, p1) == (0.0, 0.0, 0.5, 1.0)
    assert sorted(_kinds(ctx, p1)) == [("brightness", False), ("crop", True)]
    assert edits.get_edits(ctx, p1)["iphone"]["notes"] == []
    assert _archive_files(real) == [".jpg"] * 3


def test_both_changed_the_crop_so_it_waits_in_needs_review(real, ctx):
    card = _phone(real / "phone", edited=False)
    _import(ctx, card)
    p1 = _pid("IMG_0001.JPG")
    [crop] = [e for e in edits.get_edits(ctx, p1)["edits"] if e["kind"] == "crop"]
    edits.update_edit(ctx, p1, crop["edit_id"], {**crop["params"], "left": 0.2})   # the operator's crop now
    mine = _crop(ctx, p1)
    (card / "IMG_0001.AAE").write_bytes(record(crop=(0, 0, 600, 900)))
    _, totals = _import(ctx, card)
    assert totals["iphone_edits_to_check"] == 1 and totals["iphone_edits_updated"] == 0
    assert _crop(ctx, p1) == mine                                          # nothing changed yet
    q = edits.get_edits(ctx, p1)["iphone"]["question"]
    assert q and "crop" in q and "iPhone" in q
    issue = runtime.db().query_one("SELECT issue FROM PhotoIssues WHERE photo_id = ? AND issue = 'iphone_edits'", (p1,))
    assert issue is not None

    assert edits.set_iphone_edits_choice(ctx, [p1], "iphone")["changed"] == 1
    assert _crop(ctx, p1) == (0.0, 0.0, 0.5, 1.0)
    assert edits.get_edits(ctx, p1)["iphone"]["question"] is None
    assert runtime.db().query_one("SELECT COUNT(*) FROM PhotoIssues WHERE issue = 'iphone_edits'")[0] == 0


def test_keep_mine_leaves_the_operators_edit(real, ctx):
    card = _phone(real / "phone", edited=False)
    _import(ctx, card)
    p1 = _pid("IMG_0001.JPG")
    [crop] = [e for e in edits.get_edits(ctx, p1)["edits"] if e["kind"] == "crop"]
    edits.update_edit(ctx, p1, crop["edit_id"], {**crop["params"], "left": 0.2})
    mine = _crop(ctx, p1)
    (card / "IMG_0001.AAE").write_bytes(record(crop=(0, 0, 600, 900)))
    _import(ctx, card)
    edits.set_iphone_edits_choice(ctx, [p1], "mine")
    assert _crop(ctx, p1) == mine and edits.get_edits(ctx, p1)["iphone"]["question"] is None
    _, totals = _import(ctx, card)                                         # answered: not asked again
    assert totals["iphone_edits_to_check"] == 0 and _crop(ctx, p1) == mine


# --- the start-up step: sidecars recorded as files by an older version (CC-006) ---

def _old_rows(tmp: Path, ctx, where: str) -> tuple[int, Path, Path]:
    """A photo imported, then its .myb recorded the CC-006 way: content NULL, a copy in the archive.
    where: 'archive' (both there), 'source' (the archive copy deleted), 'gone' (deleted everywhere)."""
    card = tmp / "phone"
    photo = save_jpeg(textured(SIZE, 5), card / "IMG_0005.JPG", "2021:05:05 10:00:00")
    _import(ctx, card)
    pid = _pid("IMG_0005.JPG")
    bundle = myb(card / "IMG_0005.myb", photo, plist=record(crop=(120, 90, 600, 450)), video=os.urandom(200_000))
    db = runtime.db()
    rel = db.query_one("SELECT u.relative_path, u.root_id FROM UniquePhotos u WHERE u.photo_id = ? AND u.relative_path "
                       "IS NOT NULL AND NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash)",
                       (pid,))                                             # its file now (a tag write revises it)
    copy_rel = rel[0].rsplit(".", 1)[0] + ".myb"
    copy = tmp / "archive" / copy_rel
    copy.write_bytes(bundle.read_bytes())
    data = bundle.read_bytes()
    db.write(lambda c: c.execute(
        "INSERT INTO Sidecars (photo_id, source_path, kind, link_strength, version_kind, content, sha256, size, "
        "read_timestamp, root_id, relative_path) VALUES (?, ?, 'myb', 'locked', 'original', NULL, ?, ?, ?, ?, ?)",
        (pid, str(bundle), hashlib.sha256(data).hexdigest(), len(data), utc_now(), rel[1], copy_rel)))
    if where in ("source", "gone"):
        copy.unlink()
    if where == "gone":
        bundle.unlink()
    return pid, copy, bundle


def _restart(tmp: Path) -> None:
    runtime.stop_engine()
    runtime.start_engine(open_database(tmp / "lib.db"), standins=set())


@pytest.mark.parametrize("where", ["archive", "source", "gone"])
def test_the_start_up_step_absorbs_sidecars_kept_as_files(real, ctx, where):
    pid, copy, bundle = _old_rows(real, ctx, where)
    before = _hashes(real / "phone")
    _restart(real)                                                         # the step runs at engine start
    db = runtime.db()
    row = db.query_one("SELECT content, dropped, root_id, relative_path FROM Sidecars WHERE kind = 'myb'")
    assert row["root_id"] is None and row["relative_path"] is None         # no place in the archive any more
    assert not copy.exists() and _archive_files(real) == [".jpg"]
    assert _hashes(real / "phone") == before                               # the original is never changed
    if where == "gone":
        assert row["content"] is None and "no longer there" in row["dropped"]
        assert edits.get_edits(ctx, pid)["edits"] == []
    else:
        assert row["content"] is not None and len(bytes(row["content"])) < 8192
        assert list(sidecars.kept_parts(bytes(row["content"]))) == ["Adjustments.plist"]
        assert _kinds(ctx, pid) == [("crop", True)] and _crop(ctx, pid) == (0.1, 0.4, 0.6, 0.9)
    vaulted = [p for p in real.rglob("*.myb") if _absorb.VAULT_FOLDER in str(p)]
    assert len(vaulted) == (1 if where == "archive" else 0)                # moved, never deleted
    if vaulted:
        assert hashlib.sha256(vaulted[0].read_bytes()).hexdigest() == hashlib.sha256(bundle.read_bytes()).hexdigest()

    snapshot = [tuple(r) for r in db.query("SELECT * FROM Sidecars ORDER BY id")]
    edits_now = edits.get_edits(ctx, pid)["edits"]
    counts = _absorb.absorb(ctx)                                           # again: nothing left to do
    assert counts == {k: 0 for k in counts}
    _restart(real)
    assert [tuple(r) for r in runtime.db().query("SELECT * FROM Sidecars ORDER BY id")] == snapshot
    assert edits.get_edits(ctx, pid)["edits"] == edits_now


def test_the_start_up_step_asks_when_the_operator_changed_the_same_kind(real, ctx):
    pid, _, _ = _old_rows(real, ctx, "source")
    edits.add_edit(ctx, [pid], {"kind": "crop", "params": {"shape": "free", "orientation": "wide", "left": 0.3,
                                                           "top": 0.0, "right": 1.0, "bottom": 1.0}})
    _restart(real)
    assert _crop(ctx, pid) == (0.3, 0.0, 1.0, 1.0)
    assert edits.get_edits(ctx, pid)["iphone"]["question"]


def test_find_edited_versions_picks_up_photos_imported_before(real, ctx, monkeypatch):     # CC-093
    """A library imported before CC-093 kept only the originals; where IMG_E is still at its source, the
    utility keeps it now. A picture changed since it was read is left (never a guess)."""
    from core.checkout import _edited, service as checkout
    from core.utilities import service as utilities
    card = _phone(real / "phone")
    with monkeypatch.context() as m:              # imported the old way
        m.setattr(_edited, "keep_session", lambda ctx, sid: {"changed": 0, "failed": []})
        _import(ctx, card)
    p1, p2, p3 = _pid("IMG_0001.JPG"), _pid("IMG_0002.JPG"), _pid("IMG_0003.JPG")
    assert all(_versions(p) == [] for p in (p1, p2, p3))                  # the old way: originals only
    save_jpeg(textured(SIZE, 9), card / "IMG_E0003.JPG")                 # changed since: not what was read
    job = utilities.start_utility(ctx, "find_edited_versions", {})
    assert runtime.jobs().wait(job, timeout=60) == "succeeded"
    assert runtime.jobs().get_job(ctx, job)["result"]["changed"] == 2
    for pid in (p1, p2):
        assert _versions(pid) == [("prior_revision", 0), ("archive", 1)]
        assert edits.get_edits(ctx, pid)["edits"] == []
    assert _versions(p3) == [] and _crop(ctx, p3) == (0.0, 0.0, 0.75, 1.0)   # left as it was
    again = checkout.start_find_edited_versions(ctx)
    assert runtime.jobs().wait(again, timeout=60) == "succeeded"
    assert runtime.jobs().get_job(ctx, again)["result"]["changed"] == 0
