"""CC-078: system and hidden folders are refused in plain words, for every folder choice."""
from __future__ import annotations

import pytest

from core.shared.places import system_folder_reason


@pytest.mark.parametrize("path", [
    "/media/me/Windows-SSD/$Windows.~WS",                 # what the GTK picker handed back
    "/media/me/Windows-SSD/$Windows.~WS/PyPhotoOrganizer-Backup",
    "/media/me/Windows-SSD/$Recycle.Bin",
    "/media/me/Passport/.Trash-1000",
    "/home/me/.config/PyPhotoOrganizer",
    "/media/me/Windows-SSD/System Volume Information",
    "/media/me/Windows-SSD/Windows",
    "/media/me/Windows-SSD/Program Files (x86)/x",
    "/media/me/Windows-SSD/ProgramData",
    "/run/media/me/Windows-SSD/Recovery",
    "/mnt/c/Windows/System32",
    "C:\\Windows",
    "C:\\Program Files\\Photos",
    "D:\\$RECYCLE.BIN",
    "/", "/usr", "/usr/share/photos", "/etc", "/proc/1", "/sys", "/boot", "/var/lib", "/home", "/media", "/mnt",
])
def test_refused(path):
    why = system_folder_reason(path)
    assert why and ("system folder" in why) and "Choose a folder of your own" in why


@pytest.mark.parametrize("path", [
    "/media/me/Windows-SSD", "/media/me/Windows-SSD/PyPhotoOrganizer-Backup", "/media/me/Windows-SSD/Users/me/Pictures",
    "/home/me/Pictures", "/home/me/Pictures/Windows", "/home/me/Recovery photos", "/mnt/nas/Photos",
    "D:\\", "D:\\Photos", "\\\\server\\share\\Photos", "/tmp/pytest-of-me/x", "/Volumes/Passport/Backup",
])
def test_allowed(path):
    assert system_folder_reason(path) is None
