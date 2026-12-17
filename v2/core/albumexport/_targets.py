"""Where copies go: a folder on this machine (folder and Meural card targets) or a Google Photos album.

What: put a copy, replace one, remove one, and the names already in a folder.
Why: Refresh and Rebuild do the same things whatever the target; only these
classes know where the bytes go.
Outcome: archive files are only ever read; a folder copy is written to a
temporary name and moved into place, never over a file the album did not make.
"""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

from core.albumexport import _google


class FolderTarget:
    """A folder on this machine: a USB stick, an SD card, a share, or a Meural card's top folder."""

    def __init__(self, root: Path):
        self.root = root

    def _path(self, rel: str) -> Path:
        return self.root.joinpath(*rel.split("/"))

    def taken_names(self, folder: str) -> set[str]:
        place = self._path(folder) if folder else self.root
        try:
            return {n.lower() for n in os.listdir(place)}
        except FileNotFoundError:
            return set()

    def put(self, source: Path, folder: str, name: str) -> str:
        rel = f"{folder}/{name}" if folder else name
        dest = self._path(rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            raise FileExistsError(f"{name} is already in the folder and was not made by this album")
        self._copy(source, dest)
        return rel

    def replace(self, source: Path, rel: str, name: str) -> str:
        dest = self._path(rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        self._copy(source, dest)
        return rel

    def holds_copy(self, source: Path, folder: str, name: str) -> str | None:
        """The rel of a file already at folder/name with the size of source: a copy made before the album
        recorded it, such as version 1's after a migration (CC-005 item 5). None when there is none."""
        rel = f"{folder}/{name}" if folder else name
        try:
            found = self._path(rel).stat()
        except OSError:
            return None
        return rel if found.st_size == source.stat().st_size else None

    def remove(self, rel: str) -> None:
        path = self._path(rel)
        path.unlink(missing_ok=True)
        folder = path.parent
        while folder != self.root and self.root in folder.parents:   # drop subfolders the export left empty
            try:
                folder.rmdir()
            except OSError:
                break
            folder = folder.parent

    @staticmethod
    def _copy(source: Path, dest: Path) -> None:
        temp = dest.with_name(f".{dest.name}.{uuid.uuid4().hex[:8]}.part")
        try:
            shutil.copyfile(source, temp)                 # bytes only: no read-only flag carried over
            shutil.copystat(source, temp, follow_symlinks=True)
            os.chmod(temp, 0o644)
            os.replace(temp, dest)
        finally:
            temp.unlink(missing_ok=True)


class GoogleTarget:
    """One Google Photos album the app created. A copy's rel is "<album ID>/<media item ID>"."""

    def __init__(self, client: _google.GoogleClient, access: str, title: str):
        self.client, self.access, self.title = client, access, title
        self._album_id: str | None = None

    @property
    def album_id(self) -> str:
        if self._album_id is None:
            self._album_id = self.client.find_or_create_album(self.access, self.title)
        return self._album_id

    def taken_names(self, folder: str) -> set[str]:
        return set()

    def held(self) -> set[str]:
        """The media item IDs the album holds that the app can see (only those the app added)."""
        return self.client.list_album_items(self.access, self.album_id)

    def holds_copy(self, source: Path, folder: str, name: str) -> str | None:
        return None                                       # a Google album is only ever filled by the app

    def put(self, source: Path, folder: str, name: str) -> str:
        return f"{self.album_id}/{self.client.add_photo(self.access, self.album_id, source, name)}"

    def replace(self, source: Path, rel: str, name: str) -> str:
        """Google cannot overwrite a photo: the new one is added, then the old one taken out of the album."""
        new = self.put(source, "", name)
        self.remove(rel)
        return new

    def remove(self, rel: str) -> None:
        album_id, _, media_id = rel.partition("/")
        self.client.remove_photos(self.access, album_id, [media_id])
