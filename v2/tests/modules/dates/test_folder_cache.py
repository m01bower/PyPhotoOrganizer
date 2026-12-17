"""R3: a folder is read once for all the step calls of an import, and read again when its files change."""
from __future__ import annotations

import pytest

from core.dates import _data, _weights
from core.dates._data import Loader
from tests.modules.dates.test_scoring import SESSION, ctx, lib  # noqa: F401  (fixtures)


@pytest.fixture
def reads(monkeypatch):
    seen: list[str] = []
    real = Loader._read_folder

    def counted(self, folder, stop_at):  # type: ignore[no-untyped-def]
        seen.append(folder)
        return real(self, folder, stop_at)
    monkeypatch.setattr(Loader, "_read_folder", counted)
    _data._FOLDERS.clear()
    return seen


def _folder(lib) -> str:  # type: ignore[no-untyped-def]
    return str(lib.src / "2017-05-20 Party").replace("\\", "/")


def test_step_calls_share_one_reading_of_a_folder(lib, ctx, reads):  # noqa: F811
    for i in range(4):
        lib.add(f"2017-05-20 Party/IMG_{i}.jpg", taken=f"2017-05-20 1{i}:00:00")
    lib.score_all(ctx)                             # two step calls of two files each
    assert reads == [_folder(lib)]
    fr = lib.db.query_one("SELECT matching_refs, dated_refs FROM FolderReliability")
    assert tuple(fr) == (4, 4)


def test_a_folder_is_read_again_when_its_files_change(lib, ctx, reads):  # noqa: F811
    for i in range(2):
        lib.add(f"2017-05-20 Party/IMG_{i}.jpg", taken=f"2017-05-20 1{i}:00:00")
    first = Loader(lib.db, _weights.current()).folder(_folder(lib), SESSION)
    assert (first.files, first.dated) == (2, 2)
    again = Loader(lib.db, _weights.current()).folder(_folder(lib), SESSION)
    assert (again.files, len(reads)) == (2, 1)                 # unchanged: kept
    lib.add("2017-05-20 Party/IMG_9.jpg", taken="2016-01-01 10:00:00")
    third = Loader(lib.db, _weights.current()).folder(_folder(lib), SESSION)
    assert (third.files, third.dated, third.matching, len(reads)) == (3, 3, 2, 2)
    lib.db.write(lambda c: c.execute("UPDATE ImportStaging SET status = 'Filtered' WHERE original_filename = 'IMG_9.jpg'"))
    assert Loader(lib.db, _weights.current()).folder(_folder(lib), SESSION).files == 2
