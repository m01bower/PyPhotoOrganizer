"""State for the Setup scene (CC-059): a "Family" folder, the one the folder picker answers with, whose
PhotoVault already holds a few pictures, so Setup asks before using it. Made-up files only."""
from __future__ import annotations

from pathlib import Path


def prepare(db_path: Path, folder: Path) -> None:
    old = folder / "Family" / "PhotoVault" / "Old scans"
    old.mkdir(parents=True, exist_ok=True)
    for i in range(1, 1235):
        (old / f"scan-{i:04d}.jpg").write_bytes(b"made-up")
