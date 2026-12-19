"""CC-083: the base folder (~/PyPhotoOrganizer holding PhotoVault, VideoVault, PhotoRevisions and DeletedVault)
was renamed or moved. Pointing to the one folder it is now finds all four at once, recognised by the library's
mark in each (written by Setup), or by the files the library recorded in it, never by a look-alike folder of
the same name; a folder set elsewhere on its own is found when it is below the chosen folder and asked for by
itself when not. Nothing is made, moved or written. Temporary folders only, every module real."""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.db.connection import utc_now
from core.shared import fakes, runtime
from core.storage import _find
from core.storage import service as storage

NAMES = {"archive": "PhotoVault", "video": "VideoVault", "prior_revision": "PhotoRevisions",
         "delete_vault": "DeletedVault"}


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def empty(tmp_path):
    fakes.reset()
    (tmp_path / "db").mkdir()
    db = create_database(tmp_path / "db" / "new.db")
    runtime.start_engine(db, standins=set())
    yield db
    runtime.stop_engine()


def _set_up(ctx, base: Path, **moved: Path) -> dict[str, int]:
    four = [{"kind": k, "name": n, "path": str(moved.get(k, base / n))} for k, n in NAMES.items()]
    return {r["kind"]: r["root_id"] for r in storage.set_up_folders(ctx, four, [])}


def _photo(db, root_id: int, folder: Path, rel: str, body: bytes) -> None:
    """A file the library recorded in a root (as an import would leave it)."""
    path = folder / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    h = hashlib.sha256(body).hexdigest()

    def write(c):  # type: ignore[no-untyped-def]
        pid = c.execute("INSERT INTO PhotoIds (first_hash, created_timestamp) VALUES (?, ?)", (h, utc_now())).lastrowid
        c.execute("INSERT INTO UniquePhotos (file_hash, file_size, file_name, photo_id, root_id, relative_path) "
                  "VALUES (?, ?, ?, ?, ?, ?)", (h, len(body), path.name, pid, root_id, rel))
    db.write(write)


def _missing(ctx) -> set[str]:
    return {m["kind"] for m in storage.list_missing_folders(ctx)}


def _snapshot(top: Path) -> list[tuple[str, int]]:
    return sorted((str(p.relative_to(top)), p.stat().st_size if p.is_file() else -1) for p in top.rglob("*"))


def test_a_renamed_base_folder_is_found_whole_from_the_one_folder(empty, ctx, tmp_path):
    base = tmp_path / "home" / "PyPhotoOrganizer"
    ids = _set_up(ctx, base)
    assert all((base / n / _find.MARKER).is_file() for n in NAMES.values())         # Setup marks each folder
    for n in range(6):
        _photo(empty, ids["archive"], base / "PhotoVault", f"2019/06/{n + 10}/IMG_{n}.jpg", b"photo %d" % n)
    assert storage.list_missing_folders(ctx) == []

    renamed = tmp_path / "home" / "Mina foton"
    base.rename(renamed)
    lost = storage.list_missing_folders(ctx)
    assert [m["kind"] for m in lost] == list(NAMES)
    assert lost[0]["last_path"] == str(base / "PhotoVault")

    before = _snapshot(tmp_path / "home")
    seen = storage.preview_find_folders(ctx, str(tmp_path / "home"))           # one level above works too
    assert seen["found"] == 4 and seen["still_missing"] == 0
    assert {f["kind"]: (f["found_path"], f["found_by"]) for f in seen["folders"]} == \
        {k: (str(renamed / n), "marker") for k, n in NAMES.items()}
    assert _missing(ctx) == set(NAMES)                                         # looking changes nothing

    done = storage.set_found_folders(ctx, str(renamed))
    assert done["found"] == 4 and storage.list_missing_folders(ctx) == []
    assert storage.get_root_in_use(ctx, "delete_vault")["root"]["root_id"] == ids["delete_vault"]
    assert _snapshot(tmp_path / "home") == before                              # nothing made, moved or written
    log = empty.query("SELECT new_value FROM ChangeLog WHERE target_type = 'storage_root' AND field = 'location' "
                      "AND new_value LIKE '%found_by%'")
    assert len(log) == 4


def test_recorded_files_recognise_a_folder_without_its_mark_and_a_look_alike_is_never_taken(empty, ctx, tmp_path):
    base = tmp_path / "PyPhotoOrganizer"
    ids = _set_up(ctx, base)
    for n in range(30):
        _photo(empty, ids["archive"], base / "PhotoVault", f"20{n % 10:02d}/01/0{n % 9 + 1}/P{n}.jpg", b"p%d" % n)
    (base / "PhotoVault" / _find.MARKER).unlink()                               # a library set up before marks
    moved = tmp_path / "Disk2" / "Foton"
    moved.parent.mkdir()
    shutil.move(str(base), str(moved))
    # Look-alikes: another library's PhotoVault (its own mark) and a plain folder of the same name.
    other = tmp_path / "Disk2" / "Someone else" / "PhotoVault"
    other.mkdir(parents=True)
    (other / _find.MARKER).write_text('{"app": "PyPhotoOrganizer", "kind": "archive", "root_id": %d, '
                                      '"created": "2001-01-01T00:00:00Z"}' % ids["archive"])
    (tmp_path / "Disk2" / "Junk" / "PhotoVault").mkdir(parents=True)

    seen = {f["kind"]: f for f in storage.preview_find_folders(ctx, str(tmp_path / "Disk2"))["folders"]}
    assert (seen["archive"]["found_path"], seen["archive"]["found_by"]) == (str(moved / "PhotoVault"), "files")
    assert {seen[k]["found_by"] for k in ("video", "prior_revision", "delete_vault")} == {"marker"}

    # Only the look-alikes below the chosen folder: the archive is not found there, and nothing is taken.
    alone = {f["kind"]: f for f in storage.preview_find_folders(ctx, str(tmp_path / "Disk2" / "Junk"))["folders"]}
    assert alone["archive"]["found_path"] is None
    alone = {f["kind"]: f for f in storage.preview_find_folders(ctx, str(other.parent))["folders"]}
    assert alone["archive"]["found_path"] is None


def test_a_folder_set_elsewhere_is_found_below_or_asked_for_by_itself(empty, ctx, tmp_path):
    base = tmp_path / "PyPhotoOrganizer"
    elsewhere = tmp_path / "Big disk" / "Raderade"
    _set_up(ctx, base, delete_vault=elsewhere)
    base.rename(tmp_path / "Photos 2026")
    elsewhere.rename(tmp_path / "Big disk" / "Raderade bilder")             # its own folder moved too

    first = storage.set_found_folders(ctx, str(tmp_path / "Photos 2026"))
    assert first["found"] == 3 and first["still_missing"] == 1
    assert [m["kind"] for m in storage.list_missing_folders(ctx)] == ["delete_vault"]      # ask only for it
    second = storage.set_found_folders(ctx, str(tmp_path / "Big disk" / "Raderade bilder"))   # pointed to itself
    assert second["folders"][0]["found_by"] == "marker" and storage.list_missing_folders(ctx) == []


def test_bad_folders_are_refused_in_plain_words(empty, ctx, tmp_path):
    _set_up(ctx, tmp_path / "PyPhotoOrganizer")
    with pytest.raises(ServiceError) as e:
        storage.preview_find_folders(ctx, "not/a/full/path")
    assert e.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(ServiceError) as e:
        storage.set_found_folders(ctx, str(tmp_path / "gone"))
    assert e.value.code is ErrorCode.EXTERNAL_FAILED
    # Nothing missing: a search finds nothing to do and records nothing.
    assert storage.preview_find_folders(ctx, str(tmp_path))["folders"] == []
