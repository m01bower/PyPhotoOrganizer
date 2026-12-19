"""Playing every video (CC-075): what a video's file holds, and a copy the app can play, made while it plays.

What: program() finds the computer's own ffmpeg (nothing is bundled); abilities() says whether it can do the
job (reads HEVC, writes H.264 and AAC), judged by what it lists, not by its version;
probe(path) says what the file holds (container, video and sound codecs, size, length) in the words a
browser's canPlayType understands; stream(path, size) gives an H.264/AAC MP4 converted on the fly,
fragmented so the player starts before the conversion ends.
Why: the app's Chromium cannot play HEVC (newer iPhones), AVI or WMV. The original is never changed.
Outcome: converted clips are kept IN MEMORY ONLY while the engine runs, the most recently used first, up
to CACHE_LIMIT bytes (about 300 MB); nothing is written to disk (ffmpeg reads the file and writes to a
pipe). A long video is converted as it streams and not kept. "small" is at most 720 pixels on its
shorter side (hold-to-play, the grid); "full" keeps the video's own size (the large view).
"""
from __future__ import annotations

import atexit
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_log = logging.getLogger(__name__)

FFMPEG_ENV = "PYPHOTO_FFMPEG"
CACHE_LIMIT = 300 * 1024 * 1024
KEEP_MOST_SECONDS = 180            # longer videos stream without being kept
CHUNK = 64 * 1024
SMALL_SIDE = 720
CONVERTED_TYPE = 'video/mp4; codecs="avc1.42E01F, mp4a.40.2"'
PLAYABLE_VIDEO = {"h264", "vp8", "vp9", "av1"}
PLAYABLE_AUDIO = {None, "aac", "mp3", "opus", "vorbis", "flac"}
_CODECS = {"h264": "avc1.640028", "hevc": "hvc1.1.6.L120.90", "vp9": "vp09.00.10.08", "vp8": "vp8",
           "av1": "av01.0.05M.08", "mpeg4": "mp4v.20.9", "aac": "mp4a.40.2", "mp3": "mp4a.69", "opus": "opus",
           "vorbis": "vorbis", "flac": "flac"}
_EXT_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".3gp": "video/3gpp",
              ".webm": "video/webm", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
              ".wmv": "video/x-ms-wmv", ".mts": "video/mp2t", ".mpg": "video/mpeg", ".mpeg": "video/mpeg"}


def program() -> str | None:
    """The computer's own ffmpeg: PYPHOTO_FFMPEG when it names a program that exists (tests, or a person who
    keeps ffmpeg somewhere odd), else the one on PATH; None when there is none. Nothing is bundled."""
    given = os.environ.get(FFMPEG_ENV, "").strip()
    if given:
        found = shutil.which(given)
        if found:
            return found
    return shutil.which("ffmpeg")


# H.264 encoders tried in this order: software first (they always work when listed), then hardware ones,
# each tried on a tiny made-up clip before it is trusted (a listed hardware encoder may have no hardware).
SOFTWARE_H264 = ("libx264", "libopenh264")
HARDWARE_H264 = ("h264_videotoolbox", "h264_mf", "h264_nvenc", "h264_qsv", "h264_amf")
AAC = ("aac", "libfdk_aac")


@dataclass(frozen=True)
class Abilities:
    """What this computer's ffmpeg can do for playback: read HEVC, write H.264 and AAC."""
    program: str | None
    hevc: bool = False
    h264: str | None = None
    aac: str | None = None

    @property
    def usable(self) -> bool:
        return bool(self.program and self.hevc and self.h264 and self.aac)

    @property
    def problem(self) -> str | None:
        if not self.program:
            return "not_found"
        if not self.hevc:
            return "no_hevc"
        if not self.h264:
            return "no_h264"
        if not self.aac:
            return "no_aac"
        return None


def _names(ffmpeg: str, what: str) -> dict[str, str]:
    """`ffmpeg -decoders` / `-encoders`: name -> its flags (V video, A audio)."""
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", f"-{what}"], capture_output=True, text=True,
                             timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return parse_codec_list(out)


def parse_codec_list(text: str) -> dict[str, str]:
    """The lines of `ffmpeg -encoders` or `-decoders` (" V....D libx264   libx264 H.264 ...") as name -> flags."""
    found: dict[str, str] = {}
    for m in re.finditer(r"^\s*([VAS][A-Z.]{5})\s+(\S+)", text, re.M):
        if m.group(2) != "=":
            found[m.group(2)] = m.group(1)
    return found


def _encodes(ffmpeg: str, encoder: str) -> bool:
    """Whether the encoder really writes a frame here (hardware encoders are listed without hardware)."""
    try:
        return subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                               "color=c=gray:s=256x256:d=0.1", "-frames:v", "1", "-pix_fmt", "yuv420p", "-c:v",
                               encoder, "-f", "null", "-"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def judge(decoders: dict[str, str], encoders: dict[str, str], works=lambda name: True) -> tuple[bool, str | None, str | None]:
    """(reads HEVC, the H.264 encoder to use, the AAC encoder) from the two lists; works(name) tries a hardware one."""
    hevc = any(n == "hevc" or n.startswith("hevc_") for n in decoders)
    h264 = next((n for n in SOFTWARE_H264 if n in encoders), None) \
        or next((n for n in HARDWARE_H264 if n in encoders and works(n)), None)
    aac = next((n for n in AAC if n in encoders), None)
    return hevc, h264, aac


_abilities: dict[tuple[str, float], Abilities] = {}
_abilities_lock = threading.Lock()      # its own: abilities() is asked while _lock is held (_start)


def abilities() -> Abilities:
    """What the computer's ffmpeg can do, checked by what it lists (not its version number). Kept per program
    and its file's time, so an ffmpeg installed or updated while the app runs is noticed when asked again; a
    missing ffmpeg is looked for again on every call (shutil.which is cheap)."""
    ffmpeg = program()
    if not ffmpeg:
        return Abilities(None)
    try:
        key = (ffmpeg, os.stat(ffmpeg).st_mtime)
    except OSError:
        return Abilities(None)
    with _abilities_lock:
        known = _abilities.get(key)
    if known is None:
        hevc, h264, aac = judge(_names(ffmpeg, "decoders"), _names(ffmpeg, "encoders"),
                                lambda name: _encodes(ffmpeg, name))
        known = Abilities(ffmpeg, hevc, h264, aac)
        with _abilities_lock:
            _abilities[key] = known
        _log.info("video converter: %s", "ready (%s, %s)" % (h264, aac) if known.usable else known.problem)
    return known


def check_soon() -> None:
    """At engine start: learn what the computer's ffmpeg can do in the background, so the first video is quick."""
    threading.Thread(target=abilities, name="video-converter-check", daemon=True).start()


@dataclass
class Probe:
    container: str | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    width: int | None = None
    height: int | None = None
    duration: float | None = None

    def media_type(self, path: str) -> str:
        """The file's type with its codecs, for canPlayType / MediaCapabilities in the screens."""
        base = _EXT_TYPES.get(Path(path).suffix.lower(), "video/mp4")
        if self.container and "webm" in self.container and Path(path).suffix.lower() == ".webm":
            base = "video/webm"
        codecs = [_CODECS[c] for c in (self.video_codec, self.audio_codec) if c and c in _CODECS]
        return f'{base}; codecs="{", ".join(codecs)}"' if codecs else base

    def plays_in_chromium(self, path: str) -> bool:
        """What the app's own Chromium plays (Electron has H.264 and AAC): never HEVC, AVI or WMV."""
        if Path(path).suffix.lower() not in (".mp4", ".m4v", ".mov", ".webm", ".mkv"):
            return False
        return self.video_codec in PLAYABLE_VIDEO and self.audio_codec in PLAYABLE_AUDIO


_probes: dict[tuple[str, int, float], Probe] = {}


def probe(path: str) -> Probe:
    """What the video file holds, read by ffmpeg (an empty Probe without it). Read only."""
    try:
        st = os.stat(path)
    except OSError:
        return Probe()
    key = (path, st.st_size, st.st_mtime)
    if key in _probes:
        return _probes[key]
    ffmpeg = program()
    got = Probe()
    if ffmpeg:
        try:
            err = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", path], capture_output=True, text=True,
                                 timeout=30, errors="replace").stderr
        except (OSError, subprocess.SubprocessError):
            err = ""
        got = parse_probe(err)
    if len(_probes) > 2000:
        _probes.clear()
    _probes[key] = got
    return got


def parse_probe(text: str) -> Probe:
    """ffmpeg -i's description of a file, read into a Probe."""
    got = Probe()
    m = re.search(r"^Input #0, ([^ ]+), from", text, re.M)
    if m:
        got.container = m.group(1).rstrip(",")
    m = re.search(r"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)", text)
    if m:
        got.duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r"Stream #0:\d+[^:]*: Video: (\w+)([^\n]*)", text)
    if m:
        got.video_codec = m.group(1)
        size = re.search(r"[ ,](\d{2,5})x(\d{2,5})[ ,\[]", m.group(2) + " ")
        if size:
            got.width, got.height = int(size.group(1)), int(size.group(2))
    m = re.search(r"Stream #0:\d+[^:]*: Audio: (\w+)", text)
    if m:
        got.audio_codec = m.group(1)
    return got


def command(ffmpeg: str, path: str, size: str, encoder: str, aac: str = "aac") -> list[str]:
    """The conversion: H.264 (yuv420p) and AAC in a fragmented MP4 written to the pipe, turned as the
    video says (ffmpeg's autorotate), small at most 720 pixels on the shorter side."""
    args = [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-i", path,
            "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn"]
    scale = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    if size == "small":
        scale = (f"scale=w='if(gte(iw,ih),-2,min({SMALL_SIDE},trunc(iw/2)*2))'"
                 f":h='if(gte(iw,ih),min({SMALL_SIDE},trunc(ih/2)*2),-2)'")
    args += ["-vf", scale, "-pix_fmt", "yuv420p", "-c:v", encoder]
    if encoder == "libx264":
        args += ["-preset", "ultrafast", "-crf", "23" if size == "small" else "20", "-tune", "fastdecode"]
    else:
        args += ["-b:v", "2500k" if size == "small" else "8000k", "-g", "60"]   # a keyframe each 2 s: fragments
    args += ["-c:a", aac, "-b:a", "128k", "-ac", "2",
             "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "pipe:1"]
    return args


class CannotConvert(Exception):
    """No ffmpeg, or one that cannot read HEVC or write H.264 and AAC, or the file cannot be read."""


@dataclass
class _Job:
    key: tuple[Any, ...]
    keep: bool
    buf: bytearray = field(default_factory=bytearray)
    base: int = 0                       # the stream's offset of buf[0]: a clip not kept drops what was sent
    done: bool = False
    failed: str | None = None
    used: float = field(default_factory=time.monotonic)
    cond: threading.Condition = field(default_factory=threading.Condition)
    proc: subprocess.Popen[bytes] | None = None
    readers: int = 0


_lock = threading.Lock()
_jobs: OrderedDict[tuple[Any, ...], _Job] = OrderedDict()


def _cached_bytes() -> int:
    return sum(len(j.buf) for j in _jobs.values())


def _trim() -> None:
    """Drop the converted clips used longest ago until the cache is under its limit (never one being read)."""
    while _cached_bytes() > CACHE_LIMIT:
        old = next((k for k, j in _jobs.items() if j.done and j.readers == 0), None)
        if old is None:
            return
        del _jobs[old]


def _pump(job: _Job) -> None:
    proc = job.proc
    assert proc is not None and proc.stdout is not None
    try:
        while True:
            data = proc.stdout.read1(CHUNK) if hasattr(proc.stdout, "read1") else proc.stdout.read(CHUNK)
            if not data:
                break
            with job.cond:
                job.buf += data
                job.cond.notify_all()
            if job.keep and len(job.buf) > CACHE_LIMIT:
                job.keep = False                  # too big to keep: it streams, then goes
        code = proc.wait()
        err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        with job.cond:
            if code != 0 and not job.buf:
                job.failed = err.strip()[-300:] or f"ffmpeg stopped ({code})"
            job.done = True
            job.cond.notify_all()
    except Exception as exc:  # noqa: BLE001 - told to the readers
        with job.cond:
            job.failed, job.done = str(exc), True
            job.cond.notify_all()
    finally:
        with _lock:
            if not job.keep or job.failed:
                if _jobs.get(job.key) is job:
                    del _jobs[job.key]
            _trim()


def _start(key: tuple[Any, ...], path: str, size: str, keep: bool) -> _Job:
    can = abilities()
    if not can.usable:
        raise CannotConvert(f"the computer's ffmpeg cannot convert videos ({can.problem})")
    job = _Job(key=key, keep=keep)
    job.proc = subprocess.Popen(command(can.program, path, size, can.h264, can.aac), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    threading.Thread(target=_pump, args=(job,), name="video-convert", daemon=True).start()
    return job


def cached(path: str, size: str) -> bytes | None:
    """The whole converted clip when it is in memory, finished."""
    key = _key(path, size)
    with _lock:
        job = _jobs.get(key)
        if job is None or not job.done or job.failed or job.base:
            return None
        _jobs.move_to_end(key)
        job.used = time.monotonic()
        return bytes(job.buf)


def _key(path: str, size: str) -> tuple[Any, ...]:
    try:
        st = os.stat(path)
        return (path, st.st_size, st.st_mtime, size)
    except OSError:
        return (path, 0, 0.0, size)


def stream(path: str, size: str, duration: float | None) -> Iterator[bytes]:
    """The converted clip as it is made (or from memory). CannotConvert before the first byte when it
    cannot be made. Several players asking for the same clip share one conversion."""
    key = _key(path, size)
    keep = duration is not None and duration <= KEEP_MOST_SECONDS
    with _lock:
        job = _jobs.get(key)
        if job is None or job.failed:
            job = _start(key, path, size, keep)
            if keep:
                _jobs[key] = job
        else:
            _jobs.move_to_end(key)
        job.readers += 1
        job.used = time.monotonic()
    with job.cond:                              # an unreadable file fails before anything is sent
        while not job.buf and not job.done:
            job.cond.wait(1.0)
        if job.failed and not job.buf:
            job.readers -= 1
            raise CannotConvert(job.failed)
    return _read(job)


def _read(job: _Job) -> Iterator[bytes]:
    pos = 0
    try:
        while True:
            with job.cond:
                while pos >= job.base + len(job.buf) and not job.done:
                    job.cond.wait(1.0)
                start = pos - job.base
                chunk = bytes(job.buf[start:start + 4 * CHUNK])
                pos += len(chunk)
                finished = job.done and pos >= job.base + len(job.buf)
                if not job.keep and job.readers == 1 and pos > job.base:
                    del job.buf[:pos - job.base]          # a long video: only what is not sent yet is held
                    job.base = pos
            if chunk:
                yield chunk
            if finished:
                return
    finally:
        with job.cond:
            job.readers -= 1
            alone = job.readers == 0 and not job.done and not job.keep
        if alone and job.proc is not None and job.proc.poll() is None:
            job.proc.kill()                     # nobody watches a video that is not kept: stop converting


def stop_all() -> None:
    """Stop every conversion and forget every converted clip (the engine is stopping)."""
    with _lock:
        for job in _jobs.values():
            if job.proc is not None and job.proc.poll() is None:
                job.proc.kill()
        _jobs.clear()


atexit.register(stop_all)               # no conversion outlives the engine


def cache_info() -> dict[str, int]:
    with _lock:
        return {"clips": len(_jobs), "bytes": _cached_bytes()}
