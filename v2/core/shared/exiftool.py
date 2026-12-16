"""One long-running ExifTool process per thread (Spec 3: ExifTool reads and writes).

What: read every tag of a batch of files as JSON, and write tags to a file, through
ExifTool's -stay_open mode so it starts once rather than once per file.
Why: C1 (read), C5 and C6 (write) all need ExifTool; one shared wrapper keeps the
options identical (grouped tag names, numbers as numbers, UTF-8 names).
Outcome: read_tags(paths) -> one dict per file; write_tags(path, tags) changes the
file in place (never call it on a source file: sources are read-only).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from core.contracts.errors import ErrorCode, ServiceError

CONFIG = Path(__file__).with_name("exiftool.config")
"""The app's ExifTool config: the private XMP section (photo ID, original folder, edits)."""
_SENTINEL = "{ready}"
_local = threading.local()
READ_ARGS = ("-json", "-G1", "-n", "-a", "-u", "-charset", "filename=utf8", "-api", "LargeFileSupport=1")


def available() -> bool:
    return shutil.which("exiftool") is not None


class _Process:
    def __init__(self) -> None:
        exe = shutil.which("exiftool")
        if exe is None:
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, "ExifTool is not installed")
        # -config must come first: it defines the app's private XMP section (CC-002)
        self.proc = subprocess.Popen([exe, "-config", str(CONFIG), "-stay_open", "True", "-@", "-", "-common_args",
                                      "-charset", "utf8"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self._err: list[str] = []
        threading.Thread(target=self._drain_errors, daemon=True).start()

    def _drain_errors(self) -> None:
        assert self.proc.stderr
        for line in self.proc.stderr:
            self._err.append(line.decode("utf-8", "replace").rstrip())

    def run(self, args: Sequence[str]) -> tuple[str, list[str]]:
        assert self.proc.stdin and self.proc.stdout
        self._err.clear()
        payload = "\n".join([*args, "-execute"]) + "\n"
        self.proc.stdin.write(payload.encode("utf-8"))
        self.proc.stdin.flush()
        out: list[bytes] = []
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise ServiceError(ErrorCode.EXTERNAL_FAILED, "ExifTool stopped unexpectedly")
            if line.strip() == _SENTINEL.encode():
                break
            out.append(line)
        return b"".join(out).decode("utf-8", "replace"), list(self._err)

    def close(self) -> None:
        try:
            assert self.proc.stdin
            self.proc.stdin.write(b"-stay_open\nFalse\n")
            self.proc.stdin.flush()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def _process() -> _Process:
    p = getattr(_local, "proc", None)
    if p is None or p.proc.poll() is not None:
        p = _local.proc = _Process()
    return p


def read_tags(paths: Sequence[Path]) -> list[dict[str, Any]]:
    """Every tag of each file, grouped ("EXIF:DateTimeOriginal", "XMP-dc:Subject", ...).

    One dict per path, in order; a file ExifTool cannot read gets {"SourceFile": path,
    "Error": text}. Raises EXTERNAL_FAILED only if ExifTool itself fails.
    """
    if not paths:
        return []
    text, _ = _process().run([*READ_ARGS, *(str(p) for p in paths)])
    rows = json.loads(text) if text.strip() else []
    by_path = {str(Path(r.get("SourceFile", ""))): r for r in rows}
    return [by_path.get(str(p), {"SourceFile": str(p), "Error": "not read"}) for p in paths]


def write_tags(path: Path, tags: dict[str, Any], *, keep_modified_time: bool = True) -> None:
    """Write tags into a file in place. List values write every item ("XMP-dc:Subject": [..]).
    A None value deletes the tag. Raises EXTERNAL_FAILED with ExifTool's message on failure."""
    args = ["-overwrite_original", "-n"]
    if keep_modified_time:
        args.append("-P")
    for name, value in tags.items():
        if value is None:
            args.append(f"-{name}=")
        elif isinstance(value, (list, tuple)):
            args.append(f"-{name}=")
            args += [f"-{name}+={v}" for v in value]
        else:
            args.append(f"-{name}={value}")
    out, errors = _process().run([*args, str(path)])
    if "1 image files updated" not in out:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"ExifTool could not write {path.name}",
                           {"exiftool": (errors or [out.strip()])[-1]})


def close() -> None:
    p = getattr(_local, "proc", None)
    if p is not None:
        p.close()
        _local.proc = None
