"""CC-102 (owner 26 Dec 2026): Backup said the folder could not be reached although it existed on a Windows
partition of the same laptop, which Linux mounts under /media/<user>/<label> only once something opens it.
Every command and folder check here is a fake: no udisksctl, lsblk or real drive is ever touched."""
from __future__ import annotations

import json
import sys

import pytest

from core.shared import automount

LSBLK = json.dumps({"blockdevices": [
    {"path": "/dev/nvme0n1", "label": None, "mountpoint": None, "children": [
        {"path": "/dev/nvme0n1p3", "label": "Windows-SSD", "mountpoint": None},
        {"path": "/dev/nvme0n1p5", "label": None, "mountpoint": "/"}]}]})
FOLDER = "/media/someone/Windows-SSD/Backups/PyPhoto"


class FakeDesk:
    """lsblk and udisksctl as fakes; 'mounting' makes the folder appear."""

    def __init__(self, lsblk: str = LSBLK, mount_code: int = 0, appears: bool = True):
        self.calls: list[list[str]] = []
        self.lsblk, self.mount_code, self.appears = lsblk, mount_code, appears
        self.mounted = False
        self.slept: list[float] = []

    def run(self, argv: list[str]) -> tuple[int, str]:
        self.calls.append(argv)
        if argv[0] == "lsblk":
            return 0, self.lsblk
        if argv[0] == "udisksctl":
            if self.mount_code == 0 and self.appears:
                self.mounted = True
            return self.mount_code, "Mounted /dev/nvme0n1p3 at /media/someone/Windows-SSD" if self.mount_code == 0 else "Not authorized"
        raise AssertionError(f"unexpected command {argv}")

    def is_dir(self, path: str) -> bool:
        return self.mounted and path.startswith("/media/someone/Windows-SSD")


@pytest.fixture
def desk(monkeypatch):
    d = FakeDesk()
    monkeypatch.setattr(automount, "RUN", d.run)
    monkeypatch.setattr(automount, "IS_DIR", d.is_dir)
    monkeypatch.setattr(automount, "SLEEP", d.slept.append)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv(automount.OFF_ENV, raising=False)
    automount.forget()
    yield d
    automount.forget()


def test_a_labelled_drive_not_open_yet_is_opened_by_label_then_looked_at_again(desk):
    assert automount.ensure(FOLDER) is True
    assert desk.calls == [["lsblk", "-J", "-o", "PATH,LABEL,MOUNTPOINT"],
                          ["udisksctl", "mount", "-b", "/dev/nvme0n1p3", "--no-user-interaction"]]
    assert not any("sudo" in c or "pkexec" in c for call in desk.calls for c in call)


def test_a_folder_that_is_there_runs_nothing(desk):
    desk.mounted = True
    assert automount.ensure(FOLDER) is True and desk.calls == []


def test_other_folders_are_never_mounted(desk):
    assert automount.ensure("/home/someone/Backups") is False
    assert automount.ensure("/mnt/server/photos") is False
    assert desk.calls == []
    assert automount.drive_words("/home/someone/Backups") is None


def test_refused_or_missing_drive_says_plain_words_and_tries_once_a_minute(desk, monkeypatch):
    desk.mount_code = 1
    assert automount.ensure(FOLDER) is False
    assert desk.slept == []                                   # refused: no waiting
    assert automount.ensure(FOLDER) is False                  # asked again at once: no second try
    assert sum(c[0] == "udisksctl" for c in desk.calls) == 1
    assert automount.drive_words(FOLDER) == ("The drive 'Windows-SSD' is not open yet. Open it in Files, "
                                             "then click Back up now again.")
    automount.forget()
    desk.lsblk = json.dumps({"blockdevices": []})              # not plugged in
    assert automount.ensure(FOLDER) is False
    assert sum(c[0] == "udisksctl" for c in desk.calls) == 1


def test_run_media_and_the_off_switch(desk, monkeypatch):
    assert automount.drive_of("/run/media/someone/USB Disk/Photos") == ("USB Disk", "/run/media/someone/USB Disk")
    monkeypatch.setenv(automount.OFF_ENV, "1")
    assert automount.ensure(FOLDER) is False and desk.calls == []


def test_backup_status_opens_the_drive_and_names_it_when_it_cannot(desk, impl_backup_status):
    status = impl_backup_status(FOLDER)
    assert status["reachable"] is True and status["state"] != "unreachable"
    automount.forget()
    desk.mounted, desk.mount_code = False, 1
    status = impl_backup_status(FOLDER)
    assert status["state"] == "unreachable"
    assert status["words"].startswith("The drive 'Windows-SSD' is not open yet. Open it in Files, then click Back up now again.")


@pytest.fixture
def impl_backup_status(db, ctx, monkeypatch):
    """The real backup status with its journal's folder set to a /media path (nothing on disk is touched)."""
    from core.backup import _api
    from core.shared import runtime

    runtime.start_engine(db, standins=set())
    try:
        def status(folder: str):
            j = _api.journal()
            monkeypatch.setattr(type(j), "settings", lambda self: {**_api.DEFAULTS, "folder": folder}
                                if hasattr(_api, "DEFAULTS") else {"folder": folder, "full_check_days": 30,
                                                                    "remind_after_days": 14})
            return _api.get_status(ctx)
        yield status
    finally:
        runtime.stop_engine()
