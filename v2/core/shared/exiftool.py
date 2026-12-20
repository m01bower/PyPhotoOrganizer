"""One long-running ExifTool process per thread (Spec 3: ExifTool reads and writes).

What: read every tag of a batch of files as JSON, and write tags to a file, through
ExifTool's -stay_open mode so it starts once rather than once per file.
Why: C1 (read), C5 and C6 (write) all need ExifTool; one shared wrapper keeps the
options identical (grouped tag names, numbers as numbers, UTF-8 names).
Outcome: read_tags(paths) -> one dict per file; write_tags(path, tags) changes the
file in place (never call it on a source file: sources are read-only).
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from core.contracts.errors import ErrorCode, ServiceError

CONFIG = Path(__file__).with_name("exiftool.config")
"""The app's ExifTool config: the private XMP section (photo ID, original folder, edits)."""
_SENTINEL = "{ready}"
_local = threading.local()
_open: set[_Process] = set()
_open_lock = threading.Lock()
READ_ARGS = ("-json", "-G1", "-n", "-a", "-u", "-charset", "filename=utf8", "-api", "LargeFileSupport=1")


EXIFTOOL_ENV = "PYPHOTO_EXIFTOOL"
"""The ExifTool to run, tried before PATH (CC-004 item 28): the installer's bundled copy, or a test's."""


def executable() -> str | None:
    """The ExifTool program: PYPHOTO_EXIFTOOL when it names a program that exists, else the one on PATH."""
    override = os.environ.get(EXIFTOOL_ENV, "").strip()
    if override:
        found = shutil.which(override)
        if found:
            return found
    return shutil.which("exiftool")


def available() -> bool:
    return executable() is not None


class _Process:
    def __init__(self) -> None:
        exe = executable()
        if exe is None:
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, "ExifTool is not installed")
        # -config must come first: it defines the app's private XMP section (CC-002)
        # ExifTool in -stay_open mode does not exit when its parent goes away, so every process is
        # closed when its thread ends (watcher below), at interpreter exit (close_all), and on Linux
        # the kernel ends it if the thread that started it dies, even on a hard kill.
        self.proc = subprocess.Popen([exe, "-config", str(CONFIG), "-stay_open", "True", "-@", "-", "-common_args",
                                      "-charset", "utf8"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     preexec_fn=_die_with_parent if sys.platform == "linux" else None)
        self._err: list[str] = []
        with _open_lock:
            _open.add(self)
        threading.Thread(target=self._drain_errors, daemon=True).start()
        owner = threading.current_thread()
        if owner is not threading.main_thread():
            threading.Thread(target=self._close_after, args=(owner,), daemon=True).start()

    def _close_after(self, owner: threading.Thread) -> None:
        owner.join()
        self.close()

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
        with _open_lock:
            if self not in _open:
                return
            _open.discard(self)
        try:
            assert self.proc.stdin
            self.proc.stdin.write(b"-stay_open\nFalse\n")
            self.proc.stdin.flush()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
            self.proc.wait(timeout=5)


def _die_with_parent() -> None:
    """In the child, before exec (Linux): ask the kernel to end it when the starting thread dies."""
    import ctypes
    ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)    # PR_SET_PDEATHSIG


def _process() -> _Process:
    p = getattr(_local, "proc", None)
    if p is None or p.proc.poll() is not None:
        p = _local.proc = _Process()
    return p


def read_tags(paths: Sequence[Path]) -> list[dict[str, Any]]:
    """Every tag of each file, grouped ("EXIF:DateTimeOriginal", "XMP-dc:Subject", ...).

    One dict per path, in order; a file ExifTool cannot read gets {"SourceFile": path,
    "Error": text}. Raises EXTERNAL_FAILED only if ExifTool itself fails.
    ExifTool says something about every file that is there, so no answer at all is a failure: it is asked once more
    with a new process, then EXTERNAL_FAILED. Taken as "no tags", it would file a whole batch of photos as undated.
    """
    if not paths:
        return []
    args = [*READ_ARGS, *(str(p) for p in paths)]
    text, _ = _process().run(args)
    if not text.strip() and any(Path(p).is_file() for p in paths):
        close()
        text, _ = _process().run(args)
        if not text.strip():
            raise ServiceError(ErrorCode.EXTERNAL_FAILED, "ExifTool gave no answer about the files")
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
            # "=" for every item replaces the whole list. "-TAG=" followed by "-TAG+=" does not: ExifTool then adds
            # to what the file holds, so a tag was written twice and a removed one stayed.
            args += [f"-{name}={v}" for v in value] or [f"-{name}="]
        else:
            args.append(f"-{name}={value}")
    out, errors = _process().run([*args, str(path)])
    if "1 image files updated" not in out:
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"ExifTool could not write {path.name}",
                           {"exiftool": (errors or [out.strip()])[-1]})


def close() -> None:
    """Close this thread's ExifTool process."""
    p = getattr(_local, "proc", None)
    if p is not None:
        p.close()
        _local.proc = None


def close_all() -> None:
    """Close every ExifTool process this program started (engine stop, interpreter exit)."""
    with _open_lock:
        procs = list(_open)
    for p in procs:
        p.close()


atexit.register(close_all)
