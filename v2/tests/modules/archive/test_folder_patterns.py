"""CC-101: the archive folder pattern of Settings › General › Archive folders is what filing, the waiting list,
refiling and Move into standard layout use, and every folder it can write is read back to the same date.

The four offered choices and two own patterns are each tested with a real import of made-up photos."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from core.archive import service as archive
from core.contracts.context import RequestContext
from core.dates._evidence import folder_date
from core.settings import service as settings
from core.shared import exiftool, runtime
from core.shared.folder_pattern import date_folder
from core.storage import service as storage
from tests import real_import
from tests.photo_factory import make_photo

OFFERED = ["{YYYY}/{MM}/{DD}", "{YYYY}/{MM}-{month_sname}/{DD}", "{YYYY}/{MM}", "{YYYY}"]
OWN = ["{YYYY}/{month_name}", "{YYYY}/{MM}/{DD} {day_name}"]
TODAY = date(2026, 12, 26)

# (layout, time photo 14 Mar 2015, month-only July 1998, undated)
EXPECTED = {
    "{YYYY}/{MM}/{DD}": ("2015/03/14", "1998/07/00", "0000/00/00"),
    "{YYYY}/{MM}-{month_sname}/{DD}": ("2015/03-Mar/14", "1998/07-Jul/00", "0000/00-00/00"),
    "{YYYY}/{MM}": ("2015/03", "1998/07", "0000/00"),
    "{YYYY}": ("2015", "1998", "0000"),
    "{YYYY}/{month_name}": ("2015/March", "1998/July", "0000/00"),
    "{YYYY}/{MM}/{DD} {day_name}": ("2015/03/14 Saturday", "1998/07/00 00", "0000/00/00 00"),
}


@pytest.mark.parametrize("layout", OFFERED + OWN)
def test_each_layout_gives_its_folders(layout):
    assert (date_folder("2015-03-14T09:26:53", layout), date_folder("1998-07", layout),
            date_folder(None, layout)) == EXPECTED[layout]


def test_unknown_parts_and_other_spellings():
    assert date_folder("1975", "{YYYY}/{month_sname}/{day_sname}") == "1975/00/00"
    assert date_folder("1975-06", "{year}/{month}/{day} {day_name}") == "1975/06/00 00"
    assert date_folder("2015-03-14", "{yyyy}\\{Month_Name}") == "2015/March"        # any case, \ between folders
    assert date_folder("2015-03-14", "Photos {YYYY}/{MM} {month_sname}") == "Photos 2015/03 Mar"
    assert date_folder("2015-09-02", "{YYYY}/{month_sname}") == "2015/Sep"         # English, three letters
    assert date_folder("2015-03-14", None) == date_folder("2015-03-14", "") == "2015/03/14"
    assert date_folder("2015-03-14", "{YYYY}/a:b") == "2015/a_b"                    # safe on every system


@pytest.mark.parametrize("layout", OFFERED + OWN + ["{YYYY}/{month_sname}/{DD} {day_sname}", "{year}/{month_name} {YYYY}"])
@pytest.mark.parametrize("value", ["2015-03-14T09:26:53", "2009-05-01", "1998-07", "1890"])
def test_every_folder_the_app_writes_is_read_back_to_its_date(layout, value):
    folder = date_folder(value, layout)
    found = folder_date("Archive/" + folder, TODAY)
    depth = 4 if layout == "{YYYY}" else 7 if "{DD}" not in layout else 10
    want = value[:10][:depth]
    want = want if not want.endswith(("-00",)) else want[:-3]
    assert found is not None and found.value == want, (layout, folder)


pytestmark_import = pytest.mark.skipif(not exiftool.available(), reason="ExifTool is needed for a real import")


def _card(tmp: Path) -> Path:
    card = tmp / "card"
    make_photo(card / "A1 camera date.jpg", taken="2015-03-14 09:26:53", seed="a1")
    make_photo(card / "1998" / "07" / "C1.jpg", taken=None, camera=None, seed="c1")
    make_photo(card / "H1 no clue.jpg", taken=None, camera=None, seed="h1")
    return card


def _folders() -> dict[str, str]:
    return {r[0]: r[1].rpartition("/")[0] for r in runtime.db().query(
        "SELECT s.original_filename, u.relative_path FROM ImportStaging s JOIN UniquePhotos u "
        "ON u.photo_id = s.photo_id AND s.is_kept = 1 WHERE u.relative_path IS NOT NULL")}


@pytestmark_import
@pytest.mark.parametrize("layout", OFFERED + OWN)
def test_a_real_import_files_by_the_chosen_layout(tmp_path, layout):
    ctx = RequestContext.new("test")
    real_import.start(tmp_path / "lib")
    try:
        settings.update_archive_settings(ctx, {"organization_template": layout})
        real_import.run(ctx, _card(tmp_path))
        got = _folders()
        a1, c1, h1 = EXPECTED[layout]
        assert (got["A1 camera date.jpg"], got["C1.jpg"], got["H1 no clue.jpg"]) == (a1, c1, h1)
        archive_dir = tmp_path / "lib" / "archive"
        assert (archive_dir / a1).is_dir()
        assert storage.preview_move_into_standard_layout(ctx)["files_to_move"] == 0   # all in place
    finally:
        runtime.stop_engine()


@pytestmark_import
def test_the_waiting_list_and_move_into_standard_layout_follow_the_pattern(tmp_path):
    ctx = RequestContext.new("test")
    real_import.start(tmp_path / "lib")
    try:
        settings.set_feature(ctx, "review_before_archive", True)
        settings.update_archive_settings(ctx, {"organization_template": "{YYYY}/{MM}-{month_sname}/{DD}"})
        real_import.run(ctx, _card(tmp_path))
        sid = runtime.db().query_one("SELECT session_id FROM ImportSession")[0]
        items = archive.list_waiting_photos(ctx, sid)["items"]
        waiting = {w["photo"]["file_name"]: w["date_folder"] for w in items}
        assert waiting["A1 camera date.jpg"] == "2015/03-Mar/14" and waiting["C1.jpg"] == "1998/07-Jul/00"
        job = archive.approve_waiting_photos(ctx, [w["photo"]["photo_id"] for w in items])
        assert runtime.jobs().wait(job, timeout=120) == "succeeded"
        assert _folders()["A1 camera date.jpg"] == "2015/03-Mar/14"
        # The owner chooses another pattern: photos filed before stay until Move into standard layout runs.
        settings.update_archive_settings(ctx, {"organization_template": "{YYYY}/{month_name}"})
        preview = storage.preview_move_into_standard_layout(ctx)
        moves = {(m["old_folder"], m["new_folder"]) for m in preview["sample"]}
        assert preview["files_to_move"] == 3
        assert ("2015/03-Mar/14", "2015/March") in moves and ("0000/00-00/00", "0000/00") in moves
        job = storage.start_move_into_standard_layout(ctx)
        assert runtime.jobs().wait(job, timeout=120) == "succeeded"
        got = _folders()
        assert (got["A1 camera date.jpg"], got["C1.jpg"], got["H1 no clue.jpg"]) == ("2015/March", "1998/July", "0000/00")
        assert (tmp_path / "lib" / "archive" / "2015" / "March").is_dir()
    finally:
        runtime.stop_engine()
