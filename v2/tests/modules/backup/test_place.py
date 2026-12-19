"""CC-077, CC-078: "Where should your backup go?": a suggestion on another disk, the same-disk warning (allowed after
it), a folder made when chosen, Later remembered with the reminder on, no error words that send the operator
anywhere but Settings › Backup, and the first backup only after the first import."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.backup import _api, _place
from core.backup import jobs as backup_jobs
from core.backup import service as backup
from core.backup._fs import FS
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import backup as shared_backup
from core.shared import runtime
from tests.modules.backup.library import Lib, populate


@pytest.fixture
def ctx():
    return RequestContext.new("test")


@pytest.fixture
def engine(tmp_path):
    lib = Lib(tmp_path / "laptop")
    runtime.start_engine(lib.db, standins=set())
    yield lib
    runtime.stop_engine()
    _api.FS_FACTORY = FS
    for j in list(_api._journals.values()):
        j.close()
    _api._journals.clear()
    lib.close()


def test_the_suggestion_is_on_another_disk(engine, ctx, tmp_path, monkeypatch):
    usb, small, same = tmp_path / "Passport", tmp_path / "Stick", tmp_path / "Same"
    for p in (usb, small, same):
        p.mkdir()
    real = _place.device
    fake = {usb: 9001, small: 9002}
    monkeypatch.setattr(_place, "device", lambda p: next(
        (d for top, d in fake.items() if Path(p) == top or top in Path(p).parents), None) or real(p))
    monkeypatch.setattr(_place, "_free", lambda p: {usb: 900, small: 10}.get(Path(p), 1))
    monkeypatch.setattr(_place, "disk_tops", lambda: [same, small, usb])
    s = backup.get_backup_suggestion(ctx)
    assert (s["folder"], s["disk"]) == (str(usb / "PyPhotoOrganizer-Backup"), str(usb)) and s["other_disk"] and s["free_bytes"] == 900
    assert s["why"] == "Keep a second copy on a different disk, so one broken disk can't lose your photos."
    monkeypatch.setattr(_place, "disk_tops", lambda: [same])               # only the library's own disk
    none = backup.get_backup_suggestion(ctx)
    assert none["folder"] is None and not none["other_disk"] and "No other disk" in none["words"]
    c = backup.check_backup_place(ctx, str(usb / "PyPhotoOrganizer-Backup"))
    assert (c["exists"], c["same_disk"], c["warning"], c["problem"]) == (False, False, None, None)


def test_the_same_disk_is_allowed_after_the_warning_and_the_folder_is_made(engine, ctx, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    place = tmp_path / "elsewhere" / "PyPhotoOrganizer-Backup"
    c = backup.check_backup_place(ctx, str(place))
    assert c["same_disk"] and "same disk as your photos" in c["warning"] and c["problem"] is None
    with pytest.raises(ServiceError) as e:
        backup.set_backup_place(ctx, str(place))
    assert e.value.code is ErrorCode.PRECONDITION_FAILED and e.value.details["needs"] == "confirm_same_disk"
    assert not place.exists()                                           # nothing made before the yes
    status = backup.set_backup_place(ctx, str(place), same_disk_ok=True)
    assert status["folder"] == str(place) and place.is_dir() and status["folder_asked"]
    assert status["state"] == "never_run"
    assert runtime.db().query_one("SELECT COUNT(*) FROM Jobs")[0] == 0     # choosing never starts a backup


def test_a_place_that_cannot_be_used_says_why(engine, ctx):
    archive = next(iter(engine.dirs.values()))
    c = backup.check_backup_place(ctx, str(archive / "inside"))
    assert c["problem"] and "inside the archive" in c["problem"]
    assert backup.check_backup_place(ctx, "relative/folder")["problem"]
    with pytest.raises(ServiceError) as e:
        backup.set_backup_place(ctx, str(archive / "inside"), same_disk_ok=True)
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_later_shows_the_reminder_until_a_folder_is_chosen(engine, ctx, tmp_path):
    first = backup.get_backup_status(ctx)
    assert first["state"] == "not_set_up" and not first["folder_asked"] and not first["remind"]
    assert "Settings › Backup" in first["words"]
    later = backup.set_backup_later(ctx)
    assert later["folder_asked"] and later["remind"] and later["state"] == "not_set_up"
    backup.set_backup_place(ctx, str(tmp_path / "b"), same_disk_ok=True)
    assert not backup.get_backup_status(ctx)["remind"]


def test_no_folder_is_never_sent_to_archive_and_disks(engine, ctx):
    for start in (lambda: shared_backup.start_backup(ctx), lambda: backup.start_backup_now(ctx)):
        with pytest.raises(ServiceError) as e:
            start()
        assert e.value.code is ErrorCode.PRECONDITION_FAILED
        assert e.value.details["reason"] in ("no_backup_root", "no_backup_folder")
        assert "Settings › Backup" in e.value.message and "Archive" not in e.value.message


def test_the_first_backup_waits_for_the_first_import(engine, ctx, tmp_path):
    backup.set_backup_place(ctx, str(tmp_path / "b"), same_disk_ok=True)
    assert backup_jobs.due() is None                       # nothing imported yet
    populate(engine, 2)
    runtime.db().write(lambda c: c.execute("INSERT INTO Jobs (type, state, user_id, source, request_id, "
                                           "created_timestamp) VALUES ('import', 'running', 1, 'test', 'r', "
                                           "'2026-01-01T00:00:00Z')"))
    assert backup_jobs.due() is None                       # the first import is still running
    runtime.db().write(lambda c: c.execute("UPDATE Jobs SET state = 'succeeded' WHERE type = 'import'"))
    assert backup_jobs.due() == "backup"


def test_the_folder_picked_is_the_backup_folder_nothing_inside_it(engine, ctx, tmp_path):
    """CC-078: one question, one level: BACKUP.json goes straight into the folder picked."""
    chosen = tmp_path / "Windows-SSD" / "PyPhotoOrganizer-Backup"
    chosen.mkdir(parents=True)
    c = backup.check_backup_place(ctx, str(chosen))
    assert (c["folder"], c["whole_disk"], c["backup_here"], c["problem"]) == (str(chosen), False, False, None)
    backup.set_backup_place(ctx, str(chosen), True)
    assert (chosen / "BACKUP.json").is_file()
    assert not list(tmp_path.rglob("PyPhotoOrganizer Backup"))                     # no second level, anywhere
    assert backup.get_backup_settings(ctx)["folder"] == str(chosen)
    assert _api._target_root() == chosen                                           # every later run writes there


def test_set_backup_folder_never_nests_either(engine, ctx, tmp_path):
    chosen = tmp_path / "Backups"
    chosen.mkdir()
    backup.set_backup_folder(ctx, str(chosen))
    assert (chosen / "BACKUP.json").is_file() and not (chosen / "PyPhotoOrganizer Backup").exists()


def test_a_whole_disk_gets_exactly_one_folder_and_only_when_asked(engine, ctx, tmp_path, monkeypatch):
    disk = tmp_path / "Windows-SSD"
    (disk / "$Windows.~WS").mkdir(parents=True)
    (disk / "Users").mkdir()
    monkeypatch.setattr(_place, "is_whole_disk", lambda p: Path(p) == disk)
    monkeypatch.setattr(_api, "is_whole_disk", lambda p: Path(p) == disk)
    c = backup.check_backup_place(ctx, str(disk))
    assert c["whole_disk"] and c["folder"] == str(disk / "PyPhotoOrganizer-Backup") and "whole disk" in c["warning"]
    with pytest.raises(ServiceError) as e:
        backup.set_backup_place(ctx, str(disk), True)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED and e.value.details["needs"] == "make_folder"
    assert not (disk / "PyPhotoOrganizer-Backup").exists()                          # nothing made before yes
    with pytest.raises(ServiceError):
        backup.set_backup_folder(ctx, str(disk))                                   # never loose on a disk
    backup.set_backup_place(ctx, str(disk), True, True)
    assert (disk / "PyPhotoOrganizer-Backup" / "BACKUP.json").is_file()
    assert not list(disk.rglob("PyPhotoOrganizer Backup"))


def test_a_typed_folder_is_made_only_one_level_deep(engine, ctx, tmp_path):
    c = backup.check_backup_place(ctx, str(tmp_path / "not there" / "Backup"))
    assert c["problem"] and "isn't there" in c["problem"]
    with pytest.raises(ServiceError):
        backup.set_backup_place(ctx, str(tmp_path / "not there" / "Backup"), True)
    assert not (tmp_path / "not there").exists()
    backup.set_backup_place(ctx, str(tmp_path / "Backup"), True)
    assert (tmp_path / "Backup" / "BACKUP.json").is_file()


def test_a_system_or_hidden_folder_is_refused_in_plain_words(engine, ctx, tmp_path):
    disk = tmp_path / "Windows-SSD"
    (disk / "$Windows.~WS").mkdir(parents=True)
    c = backup.check_backup_place(ctx, str(disk / "$Windows.~WS"))
    assert c["problem"] and "$Windows.~WS" in c["problem"] and "hidden or system folder" in c["problem"]
    with pytest.raises(ServiceError) as e:
        backup.set_backup_place(ctx, str(disk / "$Windows.~WS"), True)
    assert e.value.code is ErrorCode.INVALID_INPUT
    assert list((disk / "$Windows.~WS").iterdir()) == []
    (tmp_path / ".Trash-1000").mkdir()
    with pytest.raises(ServiceError):
        backup.set_backup_folder(ctx, str(tmp_path / ".Trash-1000"))
    assert list((tmp_path / ".Trash-1000").iterdir()) == []


def test_an_old_backup_folder_keeps_working(engine, ctx, tmp_path):
    """A backup made before in "<chosen>/PyPhotoOrganizer Backup" is found and used; nothing new is made."""
    old = tmp_path / "Passport"
    nested = old / "PyPhotoOrganizer Backup"
    nested.mkdir(parents=True)
    backup.set_backup_folder(ctx, str(nested))                         # writes BACKUP.json as the old layout had it
    backup.set_backup_later(ctx)
    for j in list(_api._journals.values()):
        j.put("settings", {**j.get("settings", {}), "folder": str(old)})   # the setting as the old app stored it
    assert _api._target_root() == nested
    c = backup.check_backup_place(ctx, str(old))
    assert c["backup_here"] and c["folder"] == str(old)
    backup.set_backup_place(ctx, str(old), True)
    assert sorted(p.name for p in old.iterdir()) == ["PyPhotoOrganizer Backup"]
    assert _api._target_root() == nested
