"""Check the archive (CC-004 item 25): every archive file read and compared, nothing changed."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

import core.dates.service as dates
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.db.connection import utc_now
from core.shared import fakes, runtime, storage
from tests.photo_factory import make_photo

MODULES = {p.parent.name for p in Path(runtime.__file__).parents[1].glob("*/service.py")}


@pytest.fixture
def engine(tmp_path):
    fakes.reset()
    db = create_database(tmp_path / "check.db")
    runtime.start_engine(db, standins=MODULES - {"dates"})
    yield db
    runtime.stop_engine()


def _root(db, tmp_path: Path, name: str, located: bool = True) -> int:  # type: ignore[no-untyped-def]
    root_id = db.write(lambda c: c.execute("INSERT INTO StorageRoots (kind, name, created_timestamp) "
                                           "VALUES ('archive', ?, ?)", (name, utc_now())).lastrowid)
    if located:
        (tmp_path / name).mkdir()
        db.write(lambda c: c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                                     (root_id, storage.machine_id(), str(tmp_path / name))))
    return int(root_id)


def _photo(db, tmp_path: Path, root_id: int, rel: str, root_name: str = "archive") -> int:  # type: ignore[no-untyped-def]
    path = tmp_path / root_name / rel
    make_photo(path, size=(40, 30))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    def ins(c):  # type: ignore[no-untyped-def]
        pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)", (digest, utc_now())).lastrowid
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, relative_path, photo_id, root_id) "
                  "VALUES (?, 1, ?, ?, ?, ?)", (digest, rel, rel, pid, root_id))
        return int(pid)
    return db.write(ins)


def test_missing_changed_and_unreachable_files_are_reported(engine, tmp_path):
    ctx = RequestContext.new("test")
    root = _root(engine, tmp_path, "archive")
    good, gone, edited = (_photo(engine, tmp_path, root, f"2019/{n}.jpg") for n in ("good", "gone", "edited"))
    (tmp_path / "archive/2019/gone.jpg").unlink()
    with open(tmp_path / "archive/2019/edited.jpg", "ab") as f:
        f.write(b"changed by another program")
    elsewhere = _root(engine, tmp_path, "usb", located=False)
    far = _photo(engine, tmp_path, elsewhere, "far.jpg", root_name="not-located")
    before = engine.query("SELECT * FROM UniquePhotos ORDER BY file_hash")

    job_id = dates.start_check_archive(ctx, ["files"])
    assert runtime.jobs().wait(job_id) == "succeeded"
    job = runtime.jobs().get_job(ctx, job_id)
    result = job["result"]
    assert (result["changed"], result["checked"], result["missing"], result["changed_files"],
            result["unreachable"]) == (0, 4, 1, 1, 1)
    # CC-079: a disk this computer has no location for is said once, its files not listed one by one
    assert sorted((f["id"], f["code"]) for f in job["errors"]) == sorted([(gone, "NOT_FOUND"), (edited, "CONFLICT")])
    assert good not in [f["id"] for f in job["errors"]] and far not in [f["id"] for f in job["errors"]]
    kinds = {f["kind"]: f for f in result["findings"]}
    assert set(kinds) == {"disk_unknown", "missing_files", "changed_files"}
    assert kinds["missing_files"]["photo_ids"] == [gone] and kinds["changed_files"]["photo_ids"] == [edited]
    assert kinds["disk_unknown"]["fix"] is None and "Archive and disks" in kinds["disk_unknown"]["what_to_do"]
    assert [line["outcome"] for line in result["checks"]] == ["found"] and result["all_good"] is False
    assert [tuple(r) for r in engine.query("SELECT * FROM UniquePhotos ORDER BY file_hash")] == \
        [tuple(r) for r in before]                                          # nothing changed


def test_one_check_at_a_time(engine, tmp_path):
    ctx = RequestContext.new("test")
    engine.write(lambda c: c.execute("INSERT INTO Jobs (type, state, user_id, source, request_id, created_timestamp, "
                                     "runner_id) VALUES ('check_archive', 'queued', 1, 'test', 'r', 'now', NULL)"))
    with pytest.raises(ServiceError) as e:
        dates.start_check_archive(ctx)
    assert e.value.code is ErrorCode.CONFLICT


def test_resumes_from_its_checkpoint(engine, tmp_path):
    from core.dates import _check
    root = _root(engine, tmp_path, "archive")
    ids = [_photo(engine, tmp_path, root, f"{n}.jpg") for n in range(3)]
    seen: list[int] = []

    class Handle:
        ctx = RequestContext.new("test")
        params: dict = {"checks": ["files"]}
        checkpoint = {"checks": ["files"], "at": 0, "lines": {}, "findings": [],
                      "files": {**_check.new_state(), "after": ids[0], "checked": 1}}

        def save_checkpoint(self, cp):  # type: ignore[no-untyped-def]
            seen.append(cp["files"]["after"])

        def progress(self, *a):  # type: ignore[no-untyped-def]
            pass

        def should_stop(self) -> bool:
            return False

    result = _check.run(Handle())  # type: ignore[arg-type]
    assert result["checked"] == 3 and seen[0] == ids[-1] and result["all_good"]
